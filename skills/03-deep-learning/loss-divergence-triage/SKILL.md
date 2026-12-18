---
name: loss-divergence-triage
description: Diagnose a training run whose loss goes wrong - NaN/Inf, sudden spikes, divergence after warm-up, plateaus, a language model stuck at ln(vocab), or overfitting - by reading the loss, gradient-norm and learning-rate curves together, finding the first bad step and applying the matching fix (gradient clipping, learning rate and warm-up, bf16 vs fp16 scaling, data checks, resume from checkpoint). Includes a standard-library analyser for JSON Lines logs and Hugging Face Trainer trainer_state.json. Use when loss becomes NaN, explodes, spikes, stops improving or eval loss rises during PyTorch / Transformers training or fine-tuning.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/loss_triage.py. Fixes apply to PyTorch 2.x and Hugging Face Transformers/TRL; works with logs from any framework once exported to JSON Lines.
metadata:
  domain: 03-deep-learning
  type: diagnostic
  tier: bronze
  hardware: cpu
  tags: pytorch,training,loss,nan,divergence,debugging,learning-rate,fine-tuning
  verified: "2026-12-18"
  version: "0.1.0"
---

# Loss Divergence Triage

A bad loss curve is a symptom. The cause is usually visible a few steps earlier, in the gradient norm or
the learning rate. Look at loss, grad norm and learning rate together, find the *first* bad step, and fix
that, not the last thing that broke.

## When to use
- Loss becomes `nan` / `inf`, or the run crashes with a non-finite loss.
- Loss jumps suddenly, or climbs after going down (often right after warm-up).
- Loss stops improving early, or a language model's loss sits at about ln(vocab size).
- Train loss falls while eval loss rises.

## When not to use
- Out-of-memory errors: see `gpu-oom-triage`.
- A new training loop you have not verified yet: first run `training-sanity-checks` (overfit one batch,
  initial loss), which catches most bugs before a long run.

## Procedure

### 1. Log the right things
Every N steps, log `step`, `loss`, the **gradient norm before clipping** and the **learning rate**, and the
eval loss at intervals. Hugging Face `Trainer` writes all of these to `trainer_state.json`
(`log_history`). For your own loop, `torch.nn.utils.clip_grad_norm_` returns the total norm before clipping:

```python
gn = torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
print(json.dumps({"step": step, "loss": loss.item(), "grad_norm": gn.item(),
                  "lr": scheduler.get_last_lr()[0]}), file=log, flush=True)
```

### 2. Run the analyser

```bash
python scripts/loss_triage.py train_log.jsonl
python scripts/loss_triage.py output/checkpoint-800/trainer_state.json --vocab-size 32000
```

It reports, each with the step where it starts:

| Finding | Meaning | Blocks (exit 1) |
|---|---|---|
| `nonfinite` | first NaN/Inf loss or grad norm, and whether the grad norm exploded first | yes |
| `divergence` | loss climbs from its best value; flags when that coincides with the learning-rate peak | yes |
| `uniform-guess` | LM loss stuck near ln(vocab): it is not learning at all | yes |
| `spike` | a point far above the recent level, measured in units of step-to-step noise | no |
| `plateau` | < 1% improvement over the last third | no |
| `overfitting` | eval loss rising for a while as train loss keeps falling | no |

`--window` (default 20 points) and `--spike-z` (default 6) tune sensitivity. `--json` gives machine output.

### 3. Fix by cause

**NaN/Inf**
- Grad norm exploded first: clip gradients (`max_norm=1.0`), lower the peak learning rate, lengthen warm-up.
- fp16 without loss scaling overflows: use `torch.amp.GradScaler` with fp16, or bf16 on GPUs that support
  it. The T4 supports fp16 but not bf16.
- NaN with a normal grad norm: a numerical bug in the forward pass, such as `log(0)`, division by zero,
  `sqrt` of a negative number, or masked softmax over a row where everything is masked. Run a few steps with
  `torch.autograd.set_detect_anomaly(True)` (slow) to get the operation.
- Check the batch at that step for broken data: empty sequences, all labels `-100`, extreme values.

**Divergence after warm-up** (the most common pattern in fine-tuning)
- The peak learning rate is too high. Lower it 2-3x, or warm up for longer. Resume from the checkpoint
  before the rise; don't continue from the diverged weights.
- Confirm the schedule really decays. Misconfigured schedulers, a total-steps value that is wrong for
  gradient accumulation, or restarts all look like divergence.

**Spikes**
- One spike that recovers is normal at scale.
- Repeated or growing spikes: inspect the batches at those steps (outliers, very long sequences), clip
  gradients, or lower the LR. Lowering AdamW `beta2` (e.g. 0.95) and raising `eps` are known stabilisers for
  large models.

**Plateau or uniform guess**
- Check that parameters have `requires_grad` and are in the optimizer, that LR > 0 after warm-up, and that
  labels are shifted and masked correctly.
- Then overfit one batch (see `training-sanity-checks`). If that fails, it is a bug, not a tuning problem.

**Overfitting**
- Keep the checkpoint with the best eval loss (`load_best_model_at_end`), train fewer epochs, lower the LR,
  add data or regularisation.
- For fine-tunes, use fewer epochs and a smaller LoRA rank.

### 4. Re-run and compare
Re-run from the last good checkpoint with **one** change. Log the same fields and run the analyser on the new
log. Keep the old log, so you can compare the two curves around the step that failed.

## Verification
- `loss_triage.py` exits 0 on the new run (no non-finite values, no divergence) past the step that failed
  before.
- The grad norm stays within a small multiple of its median after warm-up.
- Eval loss improves or holds, and the checkpoint you keep is the best-eval one.

## Common mistakes
- Skipping NaN batches (`if torch.isnan(loss): continue`) without finding out why. The weights may already
  be damaged.
- Lowering the learning rate for a bug that overfit-one-batch would have exposed.
- Logging the grad norm *after* clipping, which always looks fine.
- fp16 training without a GradScaler.
- Continuing training from the diverged checkpoint.

## Security notes
- Sudden loss changes in fine-tuning on outside data can also mean poisoned or corrupted samples. Inspect the
  batches at the step, and check where that data came from, before training on more of it.

## References
- PyTorch docs: Automatic Mixed Precision (`torch.amp`, GradScaler), `clip_grad_norm_`, anomaly detection.
- Hugging Face Transformers docs: `Trainer`, `TrainingArguments` (`max_grad_norm`, `warmup_ratio`,
  `logging_steps`), `trainer_state.json`.
- Wortsman et al. (2023), *Small-scale proxies for large-scale Transformer training instabilities*,
  arXiv:2309.14322.
- Karpathy (2019), *A Recipe for Training Neural Networks* (blog), for overfitting one batch and checking
  the loss at initialisation.
