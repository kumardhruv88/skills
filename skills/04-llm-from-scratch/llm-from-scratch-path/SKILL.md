---
name: llm-from-scratch-path
description: The guided path to build a small GPT-style language model yourself on free hardware (laptop CPU, Colab or Kaggle T4) - budget the compute first, then tokenizer, transformer, pretraining and base-model evaluation (perplexity, bits per byte), with a "done when" check for every stage so mistakes are caught before they cost GPU hours. Includes a standard-library compute budget calculator - exact GPT-2-style parameter count, training FLOPs (6ND and with attention), Chinchilla-optimal tokens (about 20 per parameter) and wall-clock hours from GPU peak TFLOPS and MFU - and links proven curricula (rasbt/LLMs-from-scratch, karpathy/nanoGPT, nanochat) instead of copying them. Use when someone wants to build or pretrain their own LLM from scratch, asks what model size they can train in N hours on a T4, how many tokens to train on, or which order to learn the pieces in.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/compute_budget.py. The training stages use PyTorch on CPU or a free 16 GB T4 (Colab, Kaggle).
metadata:
  domain: 04-llm-from-scratch
  type: workflow
  tier: bronze
  hardware: cpu
  tags: llm-from-scratch,pretraining,gpt,transformer,tokenizer,scaling-laws,chinchilla,compute-budget,perplexity,learning-path
  verified: "2026-12-18"
  version: "0.1.0"
---

# Build Your Own LLM: the Path

Building a small GPT end to end is the fastest way to understand every later topic: fine-tuning,
serving, evaluation and safety. On free hardware you can train a model of a few million to about a hundred
million parameters that writes fluent simple English. This skill orders the work, budgets the compute
before you start, and gives a test for "done" at each stage. Each stage has its own skill with the details.

## When to use
- "I want to build / pretrain my own LLM from scratch."
- "What size model can I train in 10 hours on a Colab T4?", "How many tokens should I train on?"
- Planning a course, workshop or portfolio project around a from-scratch GPT.

## When not to use
- You need a useful assistant for a task: fine-tune an existing open model instead (see
  `sft-dataset-curation`). A from-scratch model on free hardware is for learning, not production.
- Memory questions ("will it fit?"): see `vram-estimation`.

## Procedure

The stages run in order. Do not move on until the "done when" check passes: a bug in stage 2 looks like
"training is slow" in stage 3 and costs hours to find there.

| Stage | Skill | Hardware | Rough effort |
|---|---|---|---|
| 0. Budget | this skill, `scripts/compute_budget.py` | any | 15 min |
| 1. Tokenizer | `bpe-tokenizer-training` | CPU | 1-3 h |
| 2. Transformer | `transformer-implementation` | CPU | 1-2 days of study |
| 3. Pretraining | `small-gpt-pretraining` | T4 (or CPU for tiny runs) | hours, from the budget |
| 4. Base-model evaluation | this skill, step 4 | T4 or CPU | 1 h |

### 0. Budget the compute first
Training compute is about **6 FLOPs per parameter per token** (forward + backward; Kaplan et al. 2020):
`C ≈ 6·N·D`. Compute-optimal training uses about **20 tokens per parameter** (Hoffmann et al. 2022,
"Chinchilla": scale parameters and tokens equally). Time = `C / (GPUs x peak FLOPS x MFU)`, where MFU
(model FLOPs utilisation) is the share of the GPU's peak you really get.

```bash
S=scripts/compute_budget.py
# GPT-2 small shape: exact params, Chinchilla tokens, hours on one T4 (65 TFLOPS FP16 peak) at 30% MFU
python $S --layers 12 --d-model 768 --vocab 50257 --context 1024 --gpu-tflops 65
# a small model with your own tokenizer, a fixed token budget and a 10-hour limit
python $S --layers 6 --d-model 384 --vocab 8192 --context 512 --tokens 500M --gpu-tflops 65 --budget-hours 10
# after a short real run: real throughput gives the real MFU and hours
python $S --layers 6 --d-model 384 --vocab 8192 --context 512 --tokens 500M --gpu-tflops 65 \
  --measured-tokens-per-sec 40000
```

It prints the exact parameter count (GPT-2 small = 124,439,808 with tied embeddings), FLOPs both as `6ND`
and with the attention term (`6·N + 12·L·d·T` per token, the formula nanoGPT uses for MFU), the
Chinchilla-optimal tokens, tokens/s and hours. `--budget-hours` exits 1 when the plan does not fit and says
how many tokens would. `--json` gives machine-readable output.

How to read it:
- GPT-2 small at 20 tokens per parameter (2.49B tokens) is about 1.9e18 FLOPs, roughly 30 hours on one T4
  even at an optimistic 30% MFU. Too long for one free session: start smaller.
- A 10-20M parameter model on a few hundred million tokens needs under an hour at 30% MFU, a few hours
  if your MFU is lower. This is the right first target.
- Training past 20 tokens per parameter is fine and common when the model will be used a lot (it is
  cheaper to run a smaller model); 20 is the compute-optimal point, not a maximum.
- The T4 peak is 65 TFLOPS in FP16 on tensor cores (NVIDIA datasheet). It has no bf16 support: use fp16
  autocast with a gradient scaler. MFU varies a lot with model size, sequence length and code: measure it.
- Free tiers have limits: Kaggle shows a weekly GPU quota and a per-session time cap, and Colab's free
  limits are not guaranteed. Check your account (see `free-gpu-platforms`), and plan for checkpoints and
  resume from stage 3 on.

**Done when:** you have a model shape, token count and hours that fit your hardware and session limits,
written down.

### 1. Tokenizer
Follow `bpe-tokenizer-training`. For a first model, a small vocabulary (4k-16k) trained on your
pretraining data keeps the embedding table small. Reusing the GPT-2 tokenizer (50,257 tokens) is fine
too, but on a 10M model the embeddings then dominate the parameter count (the budget script shows it).

**Done when:** round trip `decode(encode(x)) == x` passes on held-out text, vocab size is fixed and recorded,
special tokens are reserved, and fertility is checked for every language you will train on.

### 2. Transformer
Follow `transformer-implementation`: embeddings, causal self-attention, MLP, normalisation, residuals,
the LM head, and generation.

**Done when** (cheap CPU tests, before any GPU time):
- Your model's parameter count equals `compute_budget.py`'s for the same shape (or you can explain each
  difference, e.g. RMSNorm without biases).
- Causality: changing token `t+1` does not change the logits at positions `<= t`.
- Initial loss on random data is close to `ln(vocab)` (8192 -> 9.01, 50257 -> 10.82). Much higher means
  bad initialisation.
- The model can overfit one small batch to near-zero loss. If it cannot, there is a bug. See
  `training-sanity-checks` for the full checklist.

### 3. Pretraining
Follow `small-gpt-pretraining`: data (e.g. TinyStories, a small synthetic dataset of simple stories,
licensed CDLA-Sharing-1.0; Eldan & Li 2023), data loader, AdamW, learning-rate warmup and decay,
mixed precision, gradient accumulation, checkpoints and resume.

**Done when:**
- Training and validation loss both fall and stay close (a widening gap means overfitting or repeated
  data). Spikes or NaN: see `loss-divergence-triage`.
- Measured tokens/s is close to the budget. Re-run `compute_budget.py --measured-tokens-per-sec` and
  re-plan if it is far off.
- Checkpoints save and resume to the same loss (test this in the first 10 minutes, not after a lost
  session).
- Samples at a few checkpoints get visibly better.

### 4. Evaluate the base model
- **Perplexity** = `exp(mean cross-entropy per token, in nats)` on held-out text never used for training.
  Lower is better. Report it with the tokenizer and dataset, because perplexity per token depends on the
  tokenizer: two models with different tokenizers cannot be compared this way.
- **Bits per byte** = `total cross-entropy in nats / (ln 2 x total UTF-8 bytes)`. It does not depend on the
  tokenizer, so use it to compare models with different vocabularies (nanochat reports it as `val_bpb`).
- Check that the validation text does not overlap the training text (exact and near duplicates), or the
  numbers are too good to be true.
- Read samples: fluent, on-topic text for the training domain. Track the same prompts at every checkpoint.
- Optional: a small multiple-choice benchmark with a known random-guess baseline, for a sanity check, not
  a leaderboard.

**Done when:** you have held-out perplexity and bits per byte for the final checkpoint, a validation set you
checked for leakage, and samples from fixed prompts, all saved with the run's config.

### 5. Next steps
- Teach it to follow instructions: supervised fine-tuning, starting with data (`sft-dataset-curation`).
- Larger or longer runs: memory planning with `vram-estimation`.
- Go deeper with the full curricula below. Link to them; do not copy their code into this repository.

### Proven curricula (linked, not copied)
| Curriculum | Licence | What it covers |
|---|---|---|
| [rasbt/LLMs-from-scratch](https://github.com/rasbt/LLMs-from-scratch) | Apache-2.0 (code) | The book's code: text data and BPE, attention, GPT model, pretraining, classification and instruction fine-tuning; runs on laptops |
| [karpathy/nanoGPT](https://github.com/karpathy/nanoGPT) | MIT | Minimal GPT training; the Shakespeare character model trains in minutes. Its README now marks it deprecated in favour of nanochat |
| [karpathy/nanochat](https://github.com/karpathy/nanochat) | MIT | The full pipeline (tokenizer, pretraining, SFT, RL, evaluation, chat interface); its speedrun targets an 8xH100 node, not free hardware |

## Verification
- `compute_budget.py` reproduces the reference points: GPT-2 small = 124,439,808 parameters; Chinchilla
  tokens = 20 x params; `6ND` = 1.86e18 FLOPs for GPT-2 small at 2.49B tokens.
- Every stage's "done when" check passed and is written down with the run config.
- Measured tokens/s and MFU from stage 3 are recorded, and the budget was re-run with them.
- Final report: parameter count, tokens trained, tokens per parameter, hours, held-out perplexity and bits
  per byte, and sample outputs.

## Common mistakes
- Starting with GPT-2 small on a free T4: about 30 hours at 20 tokens per parameter, more than a session.
- Debugging the model during pretraining instead of with CPU tests (causality, initial loss, overfit one
  batch) in stage 2.
- Using bf16 on a T4: it is not supported. Use fp16 with a gradient scaler.
- Comparing perplexity across different tokenizers. Use bits per byte.
- Evaluating on text that is also in the training data.
- Trusting a default MFU. Measure throughput in the first minutes and re-plan.
- No checkpoints or no tested resume, then losing a session at hour 11.

## Security notes
- Pretraining data from the web can contain PII, secrets and copyrighted text, and a model can repeat it.
  Use datasets with clear licences, and redact (see `pii-and-secret-redaction`).
- Load checkpoints only from trusted sources, and prefer safetensors: `torch.load` on untrusted pickle files
  can run code. See `model-file-scanning`.
- A from-scratch base model has no safety training. Do not deploy it to users as an assistant.

## References
- Kaplan et al. (2020), *Scaling Laws for Neural Language Models*, arXiv:2001.08361 (C ≈ 6ND).
- Hoffmann et al. (2022), *Training Compute-Optimal Large Language Models* ("Chinchilla"),
  arXiv:2203.15556 (parameters and tokens scaled equally; Chinchilla: 70B parameters, 1.4T tokens).
- Chowdhery et al. (2022), *PaLM: Scaling Language Modeling with Pathways*, arXiv:2204.02311 (model FLOPs
  utilisation, Appendix B).
- Radford et al. (2019), *Language Models are Unsupervised Multitask Learners* (GPT-2 architecture).
- Eldan & Li (2023), *TinyStories: How Small Can Language Models Be and Still Speak Coherent English?*,
  arXiv:2305.07759; dataset `roneneldan/TinyStories` on Hugging Face (CDLA-Sharing-1.0).
- NVIDIA T4 datasheet: 65 TFLOPS FP16 (tensor cores), 8.1 TFLOPS FP32.
- nanoGPT `model.py` (`estimate_mfu`, vocab padded to a multiple of 64).
