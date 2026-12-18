---
name: vram-estimation
description: Estimate GPU memory before you run - LLM inference (weights + KV cache), full fine-tuning (weights, gradients, AdamW state, activations, logits), LoRA and QLoRA - per GPU, with ZeRO/FSDP sharding, and decide what fits on a free Colab/Kaggle T4 or your own GPU. Includes a standard-library estimator that reads a Hugging Face config.json, counts parameters exactly, breaks memory down by component and suggests the next change when it does not fit. Use when asking "will this model fit", choosing batch size, sequence length, precision, LoRA vs QLoRA vs full fine-tuning, or how many GPUs a training run needs.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/vram_estimate.py. No GPU needed to estimate; validate with a short real run on the target GPU.
metadata:
  domain: 06-gpu-distributed
  type: decision
  tier: bronze
  hardware: cpu
  tags: gpu,vram,memory,training,inference,lora,qlora,fsdp,zero,colab
  verified: "2026-12-18"
  version: "0.1.0"
---

# VRAM Estimation

GPU memory is a sum of parts, and each part has a known formula. Estimating before running saves hours of
out-of-memory restarts on free GPUs. It also shows which part to shrink: for full fine-tuning it is almost
always optimizer state, for long-context inference it is the KV cache, and for QLoRA on long sequences it is
activations and logits.

## When to use
- "Will model X fit on a T4 / an RTX 4090 / an A100 for inference or fine-tuning?"
- Choosing between full fine-tuning, LoRA and QLoRA, or how many GPUs and which ZeRO/FSDP stage.
- Picking batch size, sequence length, precision, KV-cache dtype or context length for serving.

## When not to use
- A run already crashed with an out-of-memory error: start with `gpu-oom-triage`, which covers leaks and
  fragmentation too. Then come back here.
- GGUF/llama.cpp file sizes: the quantisation level decides them. See `quantization-selection`.

## Procedure

### 1. Get the model's shape
Download only the model's `config.json` from its Hugging Face page (no weights needed). The estimator reads:
- `hidden_size`, `num_hidden_layers`, `num_attention_heads`, `num_key_value_heads`, `head_dim`;
- `intermediate_size`, `vocab_size`, `tie_word_embeddings`;
- MoE expert counts, and the GPT-2 names (`n_embd`, `n_layer`, ...).

Multimodal configs are read from their `text_config`. With no config, pass `--params-b`. That gives weights
and optimizer state only, which is enough for a first answer.

### 2. Know the formulas (what the script adds up)

| Part | Formula (bytes) | Notes |
|---|---|---|
| Weights | params x 4 (fp32), 2 (bf16/fp16), 1 (int8), ~0.52 (NF4) | NF4 with double quantisation is 4.127 bits per param (QLoRA paper). Quantised modes quantise linear layers only; embeddings and the LM head stay 16-bit |
| Gradients | trainable x 2 (16-bit) or 4 (fp32) | only trainable params |
| Optimizer | trainable x 8 (AdamW, two fp32 states) / 2 (8-bit AdamW) / 4 (SGD momentum) + 4 fp32 master weights in mixed precision | full fine-tune with AdamW in mixed precision = **16 bytes per parameter** (ZeRO paper) |
| LoRA adapters | rank x (d_in + d_out) per target matrix, x 16 bytes (fp32 weight, gradient, AdamW) | tiny next to the base model |
| Activations (training) | per layer s·b·h·(34 + 5·a·s/h) for 16-bit activations; with checkpointing ≈ 2·s·b·h per layer + one full layer | Korthikanti et al. 2022. The `5as/h` term is the attention matrix, which FlashAttention/SDPA does not store |
| Logits (training) | 2 x s x b x vocab x 4 | fp32 logits plus gradient. Large for 128k-256k vocabularies |
| KV cache (inference) | 2 x layers x kv_heads x head_dim x tokens x batch x bytes | Llama-3-8B shape: 128 KiB per token in bf16 |
| Overhead | CUDA context + allocator ≈ 1 GiB, plus a 10% margin | both adjustable |

s = sequence length, b = per-GPU micro-batch, h = hidden size, a = attention heads.

### 3. Run the estimator

```bash
S=scripts/vram_estimate.py
C=assets/llama-8b-style.config.json        # or your model's config.json

# serving: 8B in bf16 with 8k context on a 24 GB card (≈22 GiB usable)
python $S --config $C --mode inference --seq-len 8192 --gpu-gib 22
# QLoRA on a free 16 GB T4 (≈15 GiB usable)
python $S --config $C --mode qlora --gradient-checkpointing --flash-attention --gpu-gib 15
# full fine-tune: how many 80 GB GPUs with ZeRO-3 / FSDP full sharding?
python $S --config $C --mode full --gradient-checkpointing --flash-attention --num-gpus 8 --zero-stage 3 --gpu-gib 79
```

It prints each part in GiB per GPU and FITS / DOES NOT FIT (exit 0 or 1). When it does not fit, it prints
the next changes to try, in order of cost. `--json` gives machine-readable output.

Other options:
- `--optimizer adamw-8bit`
- `--train-precision bf16|fp32`
- `--lora-rank`, `--lora-targets attention|all-linear`
- `--kv-dtype fp8`
- `--tensor-parallel` (inference split over GPUs)

### 4. Decide

| Situation | Usual answer |
|---|---|
| Full fine-tune needs > 16 B/param and you have one GPU | LoRA (16-bit base) if the base fits in bf16 with room for activations, otherwise QLoRA |
| QLoRA does not fit on a T4 | Shorter sequences, batch size 1 with gradient accumulation, gradient checkpointing, SDPA, a smaller model; logits are often the surprise for large vocabularies |
| Serving: KV cache dominates | Shorter max context, fewer concurrent sequences, fp8 KV cache, GQA models, paged attention (vLLM) |
| Serving: weights dominate | int8/4-bit quantisation, or tensor parallelism across GPUs |
| Multi-GPU full fine-tune | ZeRO-1/2 when weights fit on each GPU; ZeRO-3/FSDP full sharding when they do not |

"Usable" memory is less than the label: a "16 GB" T4 reports about 15 GiB, and the desktop and other
processes take more on consumer cards. Leave headroom for allocator fragmentation.

### 5. Confirm with a short real run
Run 20-50 steps (or one generation at max context) and read `torch.cuda.max_memory_allocated()` and
`torch.cuda.max_memory_reserved()`. Use the longest sequence in your data, not the average. If the measured
peak differs from the estimate by more than about 20%, find out why (unexpected fp32 copies, logits, a cache
growing every step) before scaling up.

## Verification
- `vram_estimate.py` reproduces the reference points: GPT-2 small = 124.4M params; an 8B Llama-3-style
  config = 8.03B params; mixed-precision AdamW = 16 bytes/param; 128 KiB of KV cache per token for the 8B
  shape in bf16.
- The short real run's peak is within about 20% of the estimate, or the difference is explained.
- The chosen config leaves at least 1-2 GiB headroom at the longest sequence length.

## Common mistakes
- Counting only the weights: "8B in bf16 = 16 GB, so it fits a 24 GB card for fine-tuning" (it needs about 128
  GB with AdamW).
- Forgetting the KV cache grows with context x concurrent requests.
- Estimating activations with the average sequence length when one long batch decides the peak.
- Assuming QLoRA quantises everything: embeddings and the LM head usually stay 16-bit, and the logits for a
  large vocabulary can exceed the 4-bit weights of a small model.
- Treating the GPU's advertised GB as usable GiB.

## Security notes
- Downloading a `config.json` is safe; downloading and loading weights is not automatically safe. Use
  safetensors and see `model-file-scanning` before loading model files from unknown sources.

## References
- Rajbhandari et al. (2020), *ZeRO: Memory Optimizations Toward Training Trillion Parameter Models*, SC20
  (16 bytes/param for mixed-precision Adam; sharding stages).
- Korthikanti et al. (2022), *Reducing Activation Recomputation in Large Transformer Models*, arXiv:2205.05198
  (activation memory per layer).
- Dettmers et al. (2023), *QLoRA: Efficient Finetuning of Quantized LLMs*, NeurIPS (NF4, double quantisation).
- Hu et al. (2021), *LoRA: Low-Rank Adaptation of Large Language Models*, arXiv:2106.09685.
- Dao et al. (2022), *FlashAttention*, NeurIPS (no stored attention matrix).
- PyTorch CUDA memory docs: `torch.cuda.max_memory_allocated`, the caching allocator.
