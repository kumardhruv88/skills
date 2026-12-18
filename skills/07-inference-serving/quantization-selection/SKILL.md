---
name: quantization-selection
description: Choose how to quantise an LLM for inference - GGUF types for llama.cpp and Ollama (Q8_0, Q6_K, Q5_K_M, Q4_K_M, Q3_K_M, IQ types, importance matrix), AWQ and GPTQ int4, bitsandbytes int8/NF4, FP8, MXFP4/NVFP4 and KV-cache quantisation - by quality, size, speed and hardware, then measure the quality loss with KL divergence against the 16-bit model and task evals. Includes a standard-library calculator that estimates file and memory size per quantisation type from a parameter count or a Hugging Face config.json and lists which types fit a memory budget with a KV-cache allowance. Use when asking which quant to download, "will Q4_K_M fit in 8 GB", GGUF vs AWQ vs GPTQ vs FP8, whether imatrix helps, or how much quality a quantisation loses.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/quant_size.py, no GPU needed. Quality measurement uses llama.cpp (MIT) llama-perplexity and llama-imatrix on Windows, macOS or Linux.
metadata:
  domain: 07-inference-serving
  type: decision
  tier: bronze
  hardware: cpu
  tags: quantization,gguf,llama.cpp,ollama,awq,gptq,fp8,nvfp4,kv-cache,inference,llm
  verified: "2026-12-18"
  version: "0.1.0"
---

# Quantization Selection

Quantisation stores weights in fewer bits. It decides three things at once: whether the model fits, how fast
it decodes (decode speed is mostly memory bandwidth, so fewer bytes per token means more tokens per second),
and how much quality you lose. Pick the format by your **runtime and hardware first**, then pick the level
by **memory**, then **measure** the loss on your own data. Never trust a "4-bit is fine" rule for your task
without measuring.

## When to use
- "Which GGUF file should I download: Q4_K_M, Q5_K_M, Q8_0, IQ3_XXS?"
- "Will a 70B model fit in 48 GB?" or "what is the biggest model I can run in 8 GB?"
- Choosing between GGUF, AWQ, GPTQ, bitsandbytes, FP8 or FP4 for a given server and GPU.
- Deciding whether to quantise the KV cache, or checking how much quality a quant really lost.

## When not to use
- Full memory budgets for training, LoRA/QLoRA or bf16 serving: `vram-estimation`.
- Choosing the serving engine itself (Ollama vs vLLM vs SGLang ...): `serving-stack-selection`.
- Installing and running Ollama or llama.cpp: `local-inference`.
- Checking a downloaded model file for malicious content: `model-file-scanning`.

## Procedure

### 1. Runtime and hardware decide the format family

| You run | Use | Notes |
|---|---|---|
| llama.cpp, Ollama, LM Studio (CPU, Apple Silicon, any GPU, CPU+GPU split) | **GGUF** | Ollama does not quantise during GGUF import; quantise with `llama-quantize` or download a ready GGUF |
| vLLM / SGLang on NVIDIA Ada (SM 8.9), Hopper or newer | **FP8** (W8A8) | Native FP8 tensor cores. vLLM lists FP8 W8A8 for Ada, Hopper and AMD GPUs |
| vLLM / SGLang on Ampere or Turing, memory-bound | **AWQ or GPTQ int4** (Marlin kernels) | Turing+ for AWQ in vLLM; GPTQ also on Volta |
| NVIDIA Blackwell | **NVFP4** or **MXFP4** | Blackwell is the first NVIDIA generation with native FP4 tensor cores |
| Hugging Face transformers, QLoRA fine-tuning | **bitsandbytes** NF4 / int8 | Convenient, but slower to serve than AWQ/GPTQ/FP8 kernels |
| Apple Silicon with MLX | MLX quantised weights (`mlx_lm.convert -q`) | GGUF via llama.cpp/Ollama also works well |

Engines change support every release: check the engine's quantisation page for your exact GPU before you
download weights. vLLM's hardware table is at docs.vllm.ai (Features > Quantization).

Producing AWQ/GPTQ yourself: AutoAWQ and AutoGPTQ are archived. Use
[llm-compressor](https://github.com/vllm-project/llm-compressor) (Apache-2.0, adopted AutoAWQ) or
[GPTQModel](https://github.com/ModelCloud/GPTQModel) (Apache-2.0).

### 2. Pick the level by memory, then by quality

Estimate size first (step 3). Then, within what fits, prefer the **larger model at a lower quant** over a
smaller model at a higher quant down to about 4 bits; below about 3 bits quality falls quickly.

GGUF quality ladder, measured by llama.cpp on Llama-3-8B (KL divergence vs FP16; lower is better; from the
scoreboard in llama.cpp `tools/perplexity/README.md`, revision f364eb6f). Use it to rank types, not as a
promise for your model:

| Preset | File (8B) | Mean KLD | Typical use |
|---|---|---|---|
| Q8_0 | 7.96 GiB | 0.0014 | Reference-quality; when memory is plentiful |
| Q6_K | 6.14 GiB | 0.0055 | Near-lossless |
| Q5_K_M | 5.33 GiB | 0.011 | Safe default when it fits |
| Q4_K_M | 4.58 GiB | 0.031 (0.028 with imatrix) | The common default for laptops and 8-16 GB GPUs |
| IQ4_XS (imatrix) | 4.14 GiB | 0.036 | A little smaller than Q4_K_M |
| Q3_K_M | 3.74 GiB | 0.10 (0.084 with imatrix) | Only to fit a bigger model |
| IQ3_XXS (imatrix) | 3.05 GiB | 0.18 | Noticeable loss |
| IQ2 / IQ1 types | 1.9-2.7 GiB | much higher | Last resort, very large models only |

- **imatrix** (importance matrix): calibrates which weights matter most. It lowers loss for all K-quants and
  is effectively required for IQ2/IQ1 types. Build one with `llama-imatrix`, then
  `llama-quantize --imatrix imatrix.gguf model-f16.gguf model-Q4_K_M.gguf Q4_K_M`. Use calibration text
  like your real inputs (language, code vs prose).
- **K-quants vs legacy** (Q4_0, Q5_0): at the same size K-quants and IQ types score better. Legacy types still
  appear for specific fast paths; do not pick them by default.
- **Speed**: on GPUs all of these decode fast; on CPU, IQ types can be slower than K-quants of similar size.
  Measure tokens/s with `local-inference`'s benchmark if speed matters.

### 3. Estimate size and fit

```bash
S=scripts/quant_size.py
C=assets/llama-8b-style.config.json            # or your model's config.json (no weights needed)
python $S --config $C                           # common types with weights in GiB
python $S --config $C --types all --fit-gib 7.5 --ctx 8192            # what fits an 8 GB GPU at 8k
python $S --config $C --fit-gib 7.5 --ctx 8192 --kv-type q8_0         # with a q8_0 KV cache
python $S --params-b 70 --types Q4_K_M,IQ3_XXS,AWQ-INT4-G128 --fit-gib 46 --kv-gib 4
python $S --list-types                          # every type with its bits per weight and source
```

Where the numbers come from (each output row says `exact` or `approx`):
- **Exact** block sizes from ggml's block layouts (`ggml/src/ggml-common.h`): Q8_0 = 34 bytes per 32 weights
  = 8.5 bpw; Q6_K = 210/256 = 6.5625; Q5_K = 176/256 = 5.5; Q4_K = 144/256 = 4.5; Q4_0 = 18/32 = 4.5;
  Q3_K = 110/256 = 3.4375; Q2_K = 84/256 = 2.625; IQ4_XS = 4.25; MXFP4 = 4.25; NVFP4 = 4.5. Use
  `--types block:Q4_K` for a file stored entirely in one block type.
- **Approximate** presets (`_S`, `_M`, `_L`, IQ mixes): llama-quantize keeps some tensors (the output layer,
  parts of attention and FFN) at higher precision, so a Q4_K_M file averages about 4.9 bpw, not 4.5. The
  script derives each preset's bpw from llama.cpp's published Llama-3-8B file sizes. Models with a smaller
  vocabulary share come out a few percent smaller.
- **HF formats** (AWQ/GPTQ int4 group 128 ≈ 4.16 bpw, NF4 ≈ 4.127, FP8/int8 ≈ 8) quantise linear layers only.
  With `--config` the script keeps embeddings and the LM head at 16-bit; with `--params-b` it cannot, and says so.

`--fit-gib` adds the KV cache (`2 x layers x kv_heads x head_dim x ctx x parallel x bytes`) and 1 GiB
overhead (`--overhead-gib`), and exits 1 if nothing fits. Use usable memory, not the label: leave 1-2 GiB for
the OS/desktop on a shared GPU, and on Apple Silicon only part of unified memory is available to the GPU.

### 4. KV cache quantisation (long context, many users)
The KV cache grows with context x concurrent sequences and can exceed the weights. Options:
- llama.cpp: `-ctk q8_0 -ctv q8_0` (types include f16, bf16, q8_0, q5_1, q5_0, q4_1, q4_0). Keep flash
  attention on (`-fa on` or the default `auto` where supported) when quantising the V cache.
- Ollama: `OLLAMA_KV_CACHE_TYPE=q8_0` (global for all models; f16, q8_0, q4_0). Ollama quantises the cache
  only when flash attention is in use.
- vLLM: `--kv-cache-dtype fp8`. SGLang: `--kv-cache-dtype fp8_e4m3` (or `fp8_e5m2`).
- q8_0 KV halves the cache with very small loss; q4_0 is riskier, worse at long context, and models with
  many query heads per KV head can be more sensitive. Measure it like a weight quant.

### 5. Measure the quality loss (do not skip)
1. **KL divergence vs the 16-bit model** (llama.cpp). It compares full token distributions, so it catches
   damage that perplexity averages away:
   ```bash
   # once: record the 16-bit model's logits (large file: tens of GiB for Wikitext-2 on a 128k-vocab model)
   llama-perplexity -m model-f16.gguf -f wiki.test.raw --kl-divergence-base base.kld
   # per candidate quant
   llama-perplexity -m model-Q4_K_M.gguf --kl-divergence-base base.kld --kl-divergence
   ```
   Compare mean KLD, "Same top p" and the Δp percentiles across candidates. Use a text sample from your own
   domain as well as Wikitext; add `-ngl 99` to offload to the GPU.
2. **Task evals**: run your own eval set (or a standard one such as `lm-evaluation-harness`) on the 16-bit
   model and on the candidate, same prompts and settings, greedy decoding. Look at per-item regressions,
   not only the mean: quantisation tends to hurt long reasoning chains, maths, code and non-English text
   first.
3. Decide with a threshold written down before you measure (for example: no more than 1 point drop on the
   task eval, and a KLD no worse than Q4_K_M's on your domain text).

## Verification
- `quant_size.py` reproduces llama.cpp's published Llama-3-8B sizes for the presets (Q8_0 7.96 GiB, Q4_K_M
  4.58 GiB) and the exact block bpw (Q8_0 8.5, Q6_K 6.5625, Q4_K 4.5, Q3_K 3.4375, Q2_K 2.625).
- The downloaded file size is within a few percent of the estimate; if not, check you have the right type.
- The model loads at the full context you need with headroom (`ollama ps` shows 100% GPU, or llama.cpp
  logs show all layers offloaded) and KLD/task-eval results meet the threshold you set in step 5.

## Common mistakes
- Comparing quant names across formats: "4-bit" AWQ, NF4, Q4_0 and Q4_K_M differ in size and quality.
- Treating Q4_K_M as exactly 4.5 bits per weight; with its higher-precision tensors it is about 4.9 on Llama-3-8B.
- Budgeting the weights only, then running out of memory at long context or with several parallel users.
- Choosing a smaller model at Q8 when a larger model at Q4_K_M fits and scores better.
- Using IQ2/IQ1 types without an importance matrix, or with calibration text unlike the real inputs.
- Judging a quant by perplexity on Wikitext only, or by a few chat prompts.
- Quantising the KV cache to q4_0 for long-context retrieval without measuring.

## Security notes
- Prefer quantised files from the original model publisher or a well-known quantiser, check the repository
  and file hash, and prefer GGUF or safetensors over pickle-based formats. See `model-file-scanning`.
- A quant can change behaviour, including safety behaviour: rerun your safety and refusal evals on the
  quantised model, not only on the original.
- `quant_size.py` reads only the JSON config you pass (size-capped) and makes no network calls.

## References
- llama.cpp (MIT): `ggml/src/ggml-common.h` block layouts; `tools/quantize/quantize.cpp` preset list;
  `tools/perplexity/README.md` (KL divergence procedure and Llama-3-8B scoreboard); `tools/imatrix/README.md`.
  https://github.com/ggml-org/llama.cpp
- Ollama docs: import (no quantisation of GGUF on import) and FAQ (`OLLAMA_KV_CACHE_TYPE`).
  https://github.com/ollama/ollama/tree/main/docs
- vLLM quantisation docs and hardware table: https://docs.vllm.ai/en/latest/features/quantization/
- NVIDIA, *Introducing NVFP4 for Efficient and Accurate Low-Precision Inference* (NVIDIA Technical Blog).
- Lin et al. (2024), *AWQ*, MLSys; Frantar et al. (2023), *GPTQ*, ICLR; Dettmers et al. (2022), *LLM.int8()*;
  Dettmers et al. (2023), *QLoRA* (NF4, double quantisation).
- OCP Microscaling Formats (MX) specification v1.0 (MXFP4: 32 elements with an E8M0 shared scale).
