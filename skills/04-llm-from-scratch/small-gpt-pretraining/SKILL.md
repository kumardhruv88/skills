---
name: small-gpt-pretraining
description: Pretrain a small GPT (about 1M-50M parameters, Llama-style) from scratch on a free GPU such as a Colab or Kaggle T4 - get TinyStories or your own text, tokenise once into memory-mapped uint16/uint32 token files, size the run (tokens per parameter, epochs, time), then train with AdamW and weight-decay groups, warm-up plus cosine schedule, fp16 + GradScaler on a T4 or bf16 on newer GPUs, gradient accumulation and clipping, regular eval loss, checkpoints that resume exactly (model, optimizer, scaler, step, RNG) and text samples with temperature and top-k. Includes a complete train.py, a data preparation script, and a standard-library tool that validates token files and plans the run. Use when someone wants to train their own small language model, reproduce TinyStories, or their from-scratch pretraining run is slow, will not resume, or produces gibberish.
license: MIT
compatibility: Python 3.10+. scripts/token_file.py and assets/prepare_data.py (byte tokenizer) are standard library only; the hf tokenizer option needs the tokenizers package. assets/train.py needs PyTorch 2.3+ and NumPy, and a CUDA GPU for real runs (a free T4 is enough); the CPU works for smoke tests.
metadata:
  domain: 04-llm-from-scratch
  type: playbook
  tier: bronze
  hardware: cpu
  tags: pretraining,gpt,tinystories,pytorch,mixed-precision,checkpointing,llm-from-scratch,free-gpu
  requires: transformer-implementation
  verified: "2026-12-18"
  version: "0.1.0"
---

# Small GPT Pretraining

A small GPT trained on the right data can write coherent short stories after a few hours on one free GPU.
Most failed runs fail for boring reasons: the tokens are wrong, the run is sized badly, fp16 overflows, or a
session ends and the run cannot resume. Fix those before you spend GPU hours.

## When to use
- Training your own small language model from scratch (TinyStories or your own corpus).
- Sizing a run: how many tokens, steps, epochs and hours.
- A from-scratch run that is slow, loses progress when the session ends, or generates gibberish.

## When not to use
- Adapting an existing model to your data: fine-tune it instead (LoRA/SFT); see `sft-dataset-curation`.
- Writing or debugging the model itself (attention, RoPE, KV cache): see `transformer-implementation`.
- Training a tokenizer: see `bpe-tokenizer-training`. The overall path: see `llm-from-scratch-path`.
- Loss becomes NaN or diverges mid-run: see `loss-divergence-triage`. Out of memory: see `gpu-oom-triage`.

## Procedure

### 1. Get the data
**TinyStories** (Eldan and Li, 2023) is short, simple stories written by GPT-3.5 and GPT-4, built so that
models of a few million parameters can learn fluent English. It is on Hugging Face as
`roneneldan/TinyStories`, licensed **CDLA-Sharing-1.0**. Download `TinyStories-train.txt` and
`TinyStories-valid.txt` from the dataset page (Files and versions). `TinyStoriesV2-GPT4-train.txt` is a
larger GPT-4-only version. Read the licence before you redistribute the data.

Your own text works the same way: `.txt` files with a document separator, or `.jsonl` with a `text` field.
Remove duplicates and boilerplate first: a small model memorises repeated text quickly.

### 2. Tokenise once
Train a tokenizer on the same text with `bpe-tokenizer-training` (a small vocabulary, such as 4096, suits
TinyStories-sized models) and save it as a Hugging Face `tokenizers` `tokenizer.json` with an
`<|endoftext|>` special token. `prepare_data.py` reads that format (`pip install tokenizers`), not the JSON
of that skill's educational `bpe.py`. For tests, use the built-in byte tokenizer. Then write token files:

```bash
python assets/prepare_data.py --input TinyStories-train.txt --val-input TinyStories-valid.txt \
    --tokenizer hf --tokenizer-file tokenizer.json --out-dir data/ts
python assets/prepare_data.py --input my_corpus.jsonl --val-fraction 0.01 --tokenizer byte --out-dir data/mine
```

- Documents are split on `--separator` (default `<|endoftext|>`, as in the TinyStories text files; check
  your file) and each document gets the end-of-text id appended.
- Tokens are stored as uint16 when the vocabulary has at most 65,536 entries, else uint32, after a 32-byte
  header that records dtype, vocab size, end-of-text id and token count. `train.py` memory-maps them, so a
  multi-GB file costs no RAM.
- The split is by **document**, never by position inside a document. Without `--val-input`, a seeded random
  `--val-fraction` of documents goes to val.

Validate before training:

```bash
python scripts/token_file.py inspect data/ts/train.bin --vocab-size 4096   # max id < vocab, size matches
python scripts/token_file.py inspect data/ts/val.bin
```

### 3. Size the run
Count parameters with `param_count.py` from `transformer-implementation`, then plan:

```bash
python scripts/token_file.py plan --train data/ts/train.bin --val data/ts/val.bin \
    --params 15191712 --batch-size 32 --seq-len 256 --grad-accum 4 --steps 5000 --tokens-per-sec 60000
```

It reports tokens per step (`batch × seq_len × grad_accum`), total tokens, epochs over the train split,
tokens per parameter and training FLOPs (≈ 6 · N · D). Exit 1 means the plan will not work (more than
`--max-epochs` repeats, or a split shorter than one window).

| Signal | Meaning |
|---|---|
| ~20 tokens/parameter | Chinchilla compute-optimal point. Small models keep improving well past it. |
| < 1 epoch | Good: every token is new. |
| 1-few epochs | Acceptable; watch val loss. |
| > 10 epochs | The model will memorise. Get more data or train less. |

**Time on a T4.** The T4 peaks at 65 TFLOPS in fp16 mixed precision (NVIDIA datasheet); small models reach
only a fraction of that. Do not guess: run 50 steps, read `tok_per_s` from the log, and pass it as
`--tokens-per-sec`. Free sessions end without warning, so plan for several sessions and resume.

### 4. Smoke test before the real run
- Initial loss should be ≈ ln(vocab) (ln 4096 = 8.32, ln 32000 = 10.37). Far lower means label leakage.
- Run `training-sanity-checks` on one batch (overfit test), or train 50 steps on the CPU with a tiny model:
  the loss must fall.

```bash
python assets/train.py --data-dir data/ts --out-dir runs/smoke --device cpu \
    --dim 64 --n-layers 2 --n-heads 4 --seq-len 64 --batch-size 8 --grad-accum 1 \
    --max-steps 50 --eval-every 25 --eval-batches 4
```

### 5. Train
`assets/model.py` is an exact copy of `transformer-implementation`'s model, so this folder runs on its own.
Keep `model.py`, `train.py` and `prepare_data.py` together.

```bash
python assets/train.py --data-dir data/ts --out-dir runs/ts15m \
    --dim 288 --n-layers 6 --n-heads 6 --seq-len 256 --batch-size 32 --grad-accum 4 \
    --max-steps 20000 --lr 5e-4 --warmup-steps 1000 --eval-every 500
```

| Setting | Default | Notes |
|---|---|---|
| Optimizer | AdamW, betas (0.9, 0.95), weight decay 0.1 | Decay on weight matrices only; norms, biases and embeddings (and the tied head) get 0. |
| Schedule | linear warm-up, cosine to `lr / 10` | A pure function of the step, so resuming needs no scheduler state. |
| Precision | `--dtype auto` | bf16 on compute capability ≥ 8.0 (A100, L4, RTX 30xx+); **fp16 + GradScaler on a T4** (no bf16); fp32 on CPU. Weights stay fp32. |
| Clipping | `--grad-clip 1.0` | Applied after `scaler.unscale_`, so it clips true gradients. The pre-clip norm is logged. |
| Batch | `batch × seq_len × grad_accum` tokens/step | Out of memory: lower `--batch-size`, raise `--grad-accum` (same tokens/step). |
| Eval | `--eval-every`, `--eval-batches` | The same val batches each time, so numbers are comparable. |

Starting points, not tuned results: lr 5e-4 to 1e-3 for 10-50M parameters, warm-up ≈ 2-5% of steps. If the
loss spikes after warm-up, lower the lr.

### 6. Checkpoint, resume and monitor
- Every eval writes `ckpt.pt` atomically (temp file + rename) with model, optimizer, GradScaler, step,
  best val loss, model config and RNG states (batch sampler, torch, CUDA). `best_model.pt` holds the weights
  with the best val loss.
- Write `--out-dir` to storage that survives the session (Google Drive on Colab, `/kaggle/working` output on
  Kaggle) and resume with the same flags plus `--resume`. You may raise `--max-steps`; keep
  `--lr-decay-steps` fixed if you want the schedule unchanged. On a CPU, a resumed run reproduces the
  uninterrupted run exactly; on a GPU, expect tiny numeric differences.
- `train_log.jsonl` has `step`, `loss`, `grad_norm`, `lr`, `tok_per_s` and `eval_loss`. Analyse it with
  `loss-divergence-triage`:

  ```bash
  python path/to/loss-divergence-triage/scripts/loss_triage.py runs/ts15m/train_log.jsonl --vocab-size 4096
  ```

### 7. Sample

```bash
python assets/train.py --data-dir data/ts --out-dir runs/ts15m --sample-only \
    --prompt "Once upon a time" --temperature 0.8 --top-k 50
```

Temperature 0 = greedy (repetitive); 0.7-1.0 with top-k 40-200 is a common range. Samples are also printed
at each eval, which shows progress better than the loss alone.

### 8. What loss to expect
Loss depends on the tokenizer, so compare runs only with the same tokenizer. As a published reference,
Karpathy's llama2.c reports TinyStories **val loss** with the Llama 2 tokenizer (32,000 tokens), trained on
4× A100 40GB:

| Model | dim / layers / heads | Params | Val loss |
|---|---|---|---|
| stories15M | 288 / 6 / 6 | 15M | 1.072 |
| stories42M | 512 / 8 / 8 | 42M | 0.847 |
| stories110M | 768 / 12 / 12 | 110M | 0.760 |

Relative expectations: bigger models and more tokens reach lower loss; a smaller vocabulary gives a lower
per-token loss for the same text quality (each token carries less); train loss well below val loss means
memorisation.

## Verification
- `token_file.py inspect` exits 0 for both splits, with `--vocab-size` set to the model's vocab.
- `token_file.py plan` exits 0 for the planned run.
- Initial eval loss ≈ ln(vocab); the loss falls in the first few hundred steps.
- Stop and `--resume` once early in the run: the step counter, loss and lr continue smoothly.
- `loss_triage.py` on `train_log.jsonl` finds no divergence or NaN; val loss keeps falling or flattens.
- Samples at the end are fluent for the domain.

## Common mistakes
- Tokenising inside the training loop. Tokenise once; training should only read memory-mapped ids.
- Splitting train/val by position in one long stream, so the same document is on both sides.
- uint16 token files with a vocabulary above 65,536: ids wrap silently. `prepare_data.py` picks uint32 and
  `token_file.py inspect` catches the mismatch.
- fp16 without a GradScaler, or clipping before `scaler.unscale_`. bf16 requested on a T4.
- Weight decay on RMSNorm weights and embeddings because all parameters went into one group.
- A schedule whose total steps ignores gradient accumulation, so the lr decays too early or never.
- Checkpointing only the model: the optimizer state is lost, and the resumed run spikes.
- Saving checkpoints to the session's temporary disk on Colab/Kaggle.
- Comparing losses across different tokenizers.
- Changing `--seq-len` or the model flags on `--resume` (the checkpoint's config wins; `train.py` ignores
  the model flags).

## Security notes
- Load checkpoints with `torch.load(..., weights_only=True)` (what `train.py` does) or use safetensors.
  Never load pickled checkpoints from untrusted sources; see `model-file-scanning`.
- Scraped or third-party text can contain personal data and poisoned content. Review samples of the corpus,
  and do not publish a model trained on data you are not allowed to use.
- The scripts make no network calls. Download datasets yourself, from the official page.

## References
- Eldan and Li (2023), *TinyStories: How Small Can Language Models Be and Still Speak Coherent English?*,
  arXiv:2305.07759. Dataset: huggingface.co/datasets/roneneldan/TinyStories (CDLA-Sharing-1.0).
- Karpathy, llama2.c (MIT): TinyStories models, val losses and the pre-tokenised data approach.
- Karpathy, nanoGPT (MIT): memory-mapped token files, AdamW decay groups, warm-up + cosine schedule.
- Hoffmann et al. (2022), *Training Compute-Optimal Large Language Models* (Chinchilla), arXiv:2203.15556.
- Kaplan et al. (2020), *Scaling Laws for Neural Language Models*, arXiv:2001.08361 (≈ 6ND training FLOPs).
- Loshchilov and Hutter (2019), *Decoupled Weight Decay Regularization* (AdamW), arXiv:1711.05101.
- PyTorch docs: Automatic Mixed Precision (`torch.autocast`, `torch.amp.GradScaler`, unscaling before
  clipping), `torch.load(weights_only=True)`.
- NVIDIA T4 datasheet: 16 GB, 65 TFLOPS mixed-precision FP16/FP32.
