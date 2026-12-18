---
name: serving-stack-selection
description: Choose an LLM serving engine - Ollama, llama.cpp server, vLLM, SGLang, TensorRT-LLM, LMDeploy, MLX, or Hugging Face TGI (now in maintenance mode) - by hardware, concurrency, latency and throughput targets, features (continuous batching, paged attention, prefix caching, speculative decoding, structured output, multi-LoRA, multi-GPU), licence and project status, and record the choice in an ADR. Includes a standard-library capacity planner that estimates KV-cache capacity in tokens, maximum concurrent sequences and a memory-bandwidth upper bound on decode tokens/s from a model config, GPU memory, weight and KV dtypes and traffic shape. Use when picking or replacing an inference server, sizing GPUs for a target number of users, comparing vLLM vs SGLang vs Ollama, or migrating off TGI.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/serving_capacity.py, no GPU needed. The engines compared are free and open source (MIT or Apache-2.0; TensorRT-LLM ships some NVIDIA-licensed kernel binaries).
metadata:
  domain: 07-inference-serving
  type: decision
  tier: bronze
  hardware: cpu
  tags: inference,serving,vllm,sglang,ollama,llama.cpp,tensorrt-llm,capacity-planning,kv-cache,llm
  verified: "2026-12-18"
  version: "0.1.0"
---

# Serving Stack Selection

The engine matters less than people think for one user on one GPU, and a lot for many users. Under
concurrency, throughput comes from **continuous batching** and **efficient KV-cache memory** (paged
attention, prefix caching). Those are what separate data-centre engines (vLLM, SGLang, TensorRT-LLM,
LMDeploy) from local-first tools (Ollama, llama.cpp, MLX). Decide in this order: hardware, scale, features,
then licence and project health. Then size the GPUs and prove it with a load test.

## When to use
- Picking an inference server for a new service, or replacing one (for example, moving off TGI).
- "How many users can one GPU serve?" or "how many GPUs for N concurrent chats?"
- Comparing vLLM, SGLang, TensorRT-LLM, LMDeploy, Ollama or llama.cpp for a workload.
- Writing the architecture decision record for the serving layer.

## When not to use
- Running a model on your own laptop or workstation: `local-inference`.
- Choosing the quantisation format and level: `quantization-selection`.
- Memory for fine-tuning: `vram-estimation`. Keys, budgets and fallbacks in front of engines:
  `llm-gateway-setup`.

## Procedure

### 1. Write down the workload
Model (and licence), context length you must support, peak concurrent requests, prompt and output token
lengths (p50 and p90), and targets: time to first token (TTFT) p95 and output tokens/s per user. Note the
hardware you can actually get and whether the data may leave your network.

### 2. Shortlist by hardware and scale

| Situation | Shortlist |
|---|---|
| Laptop, Mac, CPU-only or mixed CPU+GPU, 1-few users | Ollama, llama.cpp server; MLX (`mlx_lm.server`) on Apple Silicon |
| One or more NVIDIA/AMD data-centre GPUs, many concurrent users | vLLM, SGLang |
| NVIDIA only, team can invest in tuning for the last bit of throughput/latency | TensorRT-LLM (`trtllm-serve`), alongside vLLM/SGLang as a baseline |
| Long shared prefixes (agents, RAG with fixed system prompts, multi-turn) | SGLang (RadixAttention) or vLLM (prefix caching); measure both |
| Many fine-tuned variants of one base model | vLLM or SGLang multi-LoRA serving |
| Huawei Ascend or mixed accelerators | LMDeploy, vLLM/SGLang hardware plugins |
| Existing Hugging Face TGI deployment | Plan a migration: TGI is in maintenance mode and its repository is archived; HF recommends vLLM, SGLang, llama.cpp or MLX |

### 3. Check features and project health (verified 2026-12-18; re-check before deciding)

| Engine | Licence | Hardware | Notable features | Status |
|---|---|---|---|---|
| **vLLM** | Apache-2.0 | NVIDIA, AMD, Intel GPUs; x86/ARM/PowerPC CPUs; TPU and others via plugins | PagedAttention, continuous batching, chunked prefill, prefix caching, speculative decoding (n-gram, EAGLE and more), structured output (xgrammar/guidance), multi-LoRA, tensor/pipeline/data/expert/context parallel, FP8/MXFP4/NVFP4/INT4/GPTQ/AWQ/GGUF | Very active |
| **SGLang** | Apache-2.0 | NVIDIA, AMD Instinct, Intel Xeon/Arc, Google TPU, Ascend, Apple Silicon (Metal/MLX) | RadixAttention prefix caching, speculative decoding, structured output (XGrammar), multi-LoRA batching, multi-GPU parallelism | Very active (v1.0 in Dec 2026) |
| **TensorRT-LLM** | Apache-2.0, some kernel binaries under NVIDIA licences | NVIDIA only | Highly tuned NVIDIA kernels, in-flight batching, `trtllm-serve` OpenAI-compatible server | Active |
| **LMDeploy** | Apache-2.0 | NVIDIA (TurboMind), Ascend and others (PyTorch engine) | Paged attention, int8/int4 KV cache, 4-bit weights, MXFP4 on NVIDIA V100+ | Active |
| **llama.cpp server** | MIT | CPU, Metal, CUDA, ROCm/HIP, Vulkan and more | GGUF, continuous batching with `-np` slots, GBNF grammar / JSON schema output, draft-model speculative decoding, LoRA adapters, layer/row split across GPUs, `--api-key` | Very active |
| **Ollama** | MIT | CPU, Metal, CUDA, ROCm, Vulkan | Easiest setup, model library, keep-alive, `OLLAMA_NUM_PARALLEL`; no built-in API auth | Very active |
| **MLX-LM** | MIT | Apple Silicon | Native MLX quantised models; its server is documented as not for production | Active |
| **TGI** | Apache-2.0 | See its docs | Was Hugging Face's production server | Maintenance mode; repository archived (2026) |

"Supported" in a feature list is not "fast for your model": quantisation kernels, speculative decoding and
LoRA support vary by model architecture and GPU generation. Check the engine's docs for your exact model.

### 4. Size it

```bash
S=scripts/serving_capacity.py
C=assets/llama-8b-style.config.json        # your model's config.json
# one 80 GB GPU, bf16, 2k prompt + 500 output, 64 concurrent users, bandwidth from the GPU datasheet (GB/s)
python $S --config $C --gpu-gib 79 --prompt-tokens 2000 --output-tokens 500 --concurrency 64 --bandwidth-gbs <GB/s>
# AWQ int4 weights + fp8 KV on a 24 GB card
python $S --config $C --gpu-gib 23 --weight-dtype awq-int4 --kv-dtype fp8 --prompt-tokens 4000 --output-tokens 1000 --concurrency 32
# no config: give the 16-bit KV size per token
python $S --params-b 70 --kv-kib-per-token 320 --gpu-gib 79 --num-gpus 4 --prompt-tokens 1000 --output-tokens 300
```

It prints, per GPU: weights, overhead, KV budget, KV capacity in tokens, maximum concurrent sequences at full
length, and (with `--bandwidth-gbs`) an upper bound on decode tokens/s for one stream and for the batch.
Exit 1 when the target concurrency does not fit. How it works and what it ignores:
- KV per token = 2 x layers x KV heads x head dim x bytes (Llama-3-8B shape in bf16: 128 KiB). Tensor
  parallelism splits KV heads; with fewer KV heads than GPUs they are replicated.
- Engine memory fraction `--mem-util` (default 0.90). Engines differ and change defaults (current vLLM uses
  0.92, or sizes an extensible KV cache from measured memory); use your engine's value.
- Decode is memory-bound: each step reads the weights once plus each sequence's KV cache, so
  tokens/s <= batch / ((weights + batch x avg context x KV per token) / bandwidth). It ignores compute limits
  (large batches), tensor-parallel communication and prefill, and treats MoE models as dense. Real engines
  reach only part of this bound.
- Sequences are counted at their full length; paged attention lets real engines fit more when many requests
  finish early, and prefix caching shares common prefixes. So max sequences is conservative, the bandwidth
  bound is optimistic. **Both are estimates: the load test decides.**

### 5. Load test the shortlist
Same model, quantisation, GPU and traffic shape for each engine. Step concurrency up (1, 4, 16, 64 ...) with
your real prompt/output length distribution. Record TTFT p50/p95, output tokens/s per user and in total, and
error rate at each step; stop where the SLO breaks. Use a load tool that streams (for example the engines'
own benchmark scripts, or `local_bench.py` from `local-inference` for small concurrency). Watch the engine's
metrics (KV-cache usage, queue length, preemptions).

### 6. Decide and record
Fill in [assets/adr-serving-stack.md](assets/adr-serving-stack.md): workload, options, capacity estimate,
load-test evidence, decision with exact version or image digest, consequences and a review date.

## Verification
- `serving_capacity.py` gives 128 KiB per token for the Llama-3-8B shape in bf16 (64 KiB in fp8) and about
  15 GiB of bf16 weights for 8.03 B parameters.
- The load test at target concurrency meets the TTFT and tokens/s SLOs, and measured KV usage is below the
  engine's limit with headroom (no preemption or queue growth at steady load).
- The ADR records versions (or digests), evidence and a review date.

## Common mistakes
- Choosing from single-request benchmarks: a server that is fastest for one user can be slowest at 64.
- Sizing GPUs from weights only and forgetting KV cache x concurrency x context length.
- Setting max context to the model maximum "just in case", which reserves KV memory nobody uses.
- Comparing engines with different quantisation, context limits or sampling settings.
- Starting a new deployment on a project in maintenance mode or archived (TGI), or pinning `latest` images.
- Using local-first tools (Ollama, MLX server) as the multi-tenant production endpoint without auth.

## Security notes
- Bind engines to a private interface and pass `--host` explicitly (vLLM does not document a default
  host; Ollama and llama.cpp default to 127.0.0.1, SGLang to 127.0.0.1). Put authentication, rate limits and
  quotas in front: `llm-gateway-setup` or `unbounded-consumption-controls`.
- vLLM's `--api-key` protects only the `/v1`, `/v2`, `/inference` and `/cohere` path prefixes; keep other
  endpoints (metrics, admin, profiling) off untrusted networks. SGLang also has an `--admin-api-key`.
- Several engines can load custom model code (`--trust-remote-code` and similar): only enable it for model
  repositories you have reviewed. Prefer safetensors/GGUF and scan model files (`model-file-scanning`).
- Pin engine images by digest and subscribe to security advisories; inference servers have had remote code
  execution bugs (for example Ollama CVE-2024-37032).

## References
- vLLM README and docs (features, quantisation hardware table, `vllm serve` options):
  https://github.com/vllm-project/vllm, https://docs.vllm.ai/
- SGLang README and docs (hardware, RadixAttention, structured outputs, LoRA, speculative decoding, server
  arguments): https://github.com/sgl-project/sglang, https://docs.sglang.io/
- TensorRT-LLM (licence file, `trtllm-serve` docs): https://github.com/NVIDIA/TensorRT-LLM
- LMDeploy: https://github.com/InternLM/lmdeploy. MLX-LM (server note): https://github.com/ml-explore/mlx-lm
- llama.cpp server README: https://github.com/ggml-org/llama.cpp/tree/master/tools/server. Ollama docs:
  https://github.com/ollama/ollama/tree/main/docs
- Hugging Face TGI README (maintenance-mode notice): https://github.com/huggingface/text-generation-inference
- Kwon et al. (2023), *Efficient Memory Management for Large Language Model Serving with PagedAttention*,
  SOSP. Zheng et al. (2024), *SGLang: Efficient Execution of Structured Language Model Programs*, NeurIPS.
