---
name: training-sanity-checks
description: Prove a PyTorch training setup works before spending GPU hours - initial loss close to ln(number of classes), overfitting a single batch to near-zero loss, gradients reaching every trainable parameter, labels and inputs valid - and read what each failure means (frozen parameters, detached graphs, label leakage, bad initialisation, wrong loss inputs). Includes a checker that runs on any model and batch when PyTorch is installed, and a CLI that judges numbers you already collected. Use when you are about to start a long training or fine-tuning run, after changing a model, data pipeline or loss, or when training "does nothing".
license: MIT
compatibility: Python 3.10+. The CLI checks are standard library only; run_torch_checks needs PyTorch 2.x (CPU is enough for small batches). Works on Windows, macOS and Linux, including Colab and Kaggle.
metadata:
  domain: 03-deep-learning
  type: playbook
  tier: bronze
  hardware: cpu
  tags: pytorch,training,debugging,sanity-checks,overfit,gradients,deep-learning
  verified: "2026-12-18"
  version: "0.1.0"
---

# Training Sanity Checks

Most training bugs do not crash. The model trains, the loss goes down a little, and the result is bad. Four
cheap checks catch most of these bugs in minutes, on a CPU, before a long run.

## When to use
- Before the first long run of a new model, dataset, loss or training loop.
- After refactoring the data pipeline, the model head, the loss or the freezing logic (LoRA, partial
  fine-tuning).
- When training "does nothing": loss flat, accuracy at chance level.

## When not to use
- Loss was fine and then went NaN or diverged: see `loss-divergence-triage`.
- Out-of-memory errors: see `gpu-oom-triage`.

## Procedure

### 1. Initial loss ≈ ln(C)
At initialisation, a classifier over C classes should predict roughly uniformly, so the cross-entropy is
about ln(C). For example, ln(10) = 2.30, ln(1000) = 6.91, and ln(50257) = 10.8 for a GPT-2 vocabulary.
- **Much higher**: logits are too large (output layer init, missing scaling), or the loss receives
  probabilities or log-probabilities instead of raw logits (softmax applied twice).
- **Much lower**: the answer leaks into the input. For language models, the labels are often not shifted,
  so the model sees the token it must predict. Or most labels are ignored.

```bash
python scripts/sanity_checks.py init-loss --loss 10.93 --classes 50257
```

Pretrained models fine-tuned on a new task start below ln(C), as they should. This check is for models
trained from scratch, and for newly initialised heads.

### 2. Overfit one batch
Take one small batch (e.g. 2-8 examples) and train on it alone for 100-300 steps, with dropout,
augmentation and weight decay off. The loss must approach zero. If it cannot memorise 8 examples, it will
not learn from millions.

```bash
python scripts/sanity_checks.py overfit --losses losses.json     # JSON list of per-step losses
```

| Pattern | Likely cause |
|---|---|
| Barely moves | parameters frozen or not in the optimizer; lr is 0; graph cut by `.detach()`, `.item()`, `.numpy()`, `.data`, or `torch.no_grad()` left on; `optimizer.step()` or `zero_grad()` missing |
| Falls, then rises | learning rate too high |
| Falls but stalls well above zero | inputs and labels mismatched within the batch, model too small, regularisation still on |
| Becomes NaN | numerical bug or lr far too high (see `loss-divergence-triage`) |

### 3. Gradient flow
After one forward and backward pass, every trainable parameter should have a finite, non-zero gradient.

```bash
python scripts/sanity_checks.py grads --grads grads.json   # {"layer.weight": 0.012, "head.bias": null, ...}
```

- `null` (no gradient): the parameter is not used in the forward pass (an unused head, a branch that never
  runs), or the graph is cut before it.
- Exactly zero: dead ReLUs, a mask that removes everything, or a multiplication by zero.
- NaN/Inf, or > 1000x the median: numerical problems or bad initialisation in those layers.

For LoRA, the trainable set should be the adapters only. A non-empty "no gradient" list there usually means
the adapters are not attached to the modules you think (check `target_modules`).

### 4. Inputs and labels
Labels must be in `[0, C)` with the ignore index (usually `-100`) used only for padding or prompt tokens.
Batches where *every* label is ignored contribute nothing. Inputs must not contain NaN/Inf. Also look at a
decoded batch with your own eyes: tokenisation, truncation and the chat template.

### 5. Run everything on a real model (PyTorch)

```python
import torch, torch.nn.functional as F
from sanity_checks import run_torch_checks   # scripts/ on sys.path

def loss_fn(model, inputs, labels):
    logits = model(inputs)                   # for causal LMs: shift so position t predicts token t+1
    return F.cross_entropy(logits.view(-1, logits.size(-1)), labels.view(-1), ignore_index=-100)

checks = run_torch_checks(model, (x, y), loss_fn, lambda p: torch.optim.AdamW(p, lr=1e-3),
                          num_classes=vocab_size, overfit_steps=200)
for c in checks:
    print("PASS" if c.ok else "FAIL", c.name, c.detail, *c.hints, sep="\n  ")
```

It works on deep copies of the model, so your model is left unchanged. Run it on a CPU with a tiny batch,
or on the GPU you will train on.

## Verification
- All four checks pass on the exact model, loss and data pipeline used for the real run.
- The same checks run again after any change to the model head, loss, freezing logic or data collator.
- For fine-tunes: the trainable-parameter count matches expectations (e.g. LoRA adapters only).

## Common mistakes
- Skipping the overfit test because "the model is pretrained".
- Overfit test with dropout and augmentation on, then concluding the model is broken.
- Checking gradients after `optimizer.zero_grad(set_to_none=True)`: every gradient is `None` by design.
- Using the mean loss across a batch that is almost all padding.
- Testing on a random batch, not one from the real data pipeline.

## Security notes
- Inspect a few decoded training examples before training on data from outside sources. Sanity checks catch
  pipeline bugs, not poisoned or mislabelled data.
- Loading pretrained weights for the check is still loading model files: prefer safetensors (see
  `model-file-scanning`).

## References
- Karpathy (2019), *A Recipe for Training Neural Networks* (blog): verify loss at init, overfit one batch.
- PyTorch docs: autograd mechanics (`requires_grad`, `.grad`, `zero_grad(set_to_none=True)`),
  `torch.nn.functional.cross_entropy` (`ignore_index`, expects raw logits).
- Hugging Face Transformers docs: causal language modeling labels (shifting happens inside the model when
  `labels` are passed).
