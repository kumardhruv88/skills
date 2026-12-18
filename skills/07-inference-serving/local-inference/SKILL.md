---
name: local-inference
description: Run open-weight LLMs locally for free with Ollama or llama.cpp's llama-server (OpenAI-compatible API) on CPU, Apple Silicon, NVIDIA or AMD - pick a model and quant that fit, set context length, GPU offload, keep-alive and parallel requests on purpose, keep the server bound to localhost, and benchmark it. Includes a standard-library benchmark that streams requests to a local OpenAI-compatible or Ollama endpoint and reports time to first token, tokens per second and p50/p95 latency, refusing non-loopback hosts by default. Use when setting up Ollama or llama.cpp, when a local model is slow, forgets the conversation, falls back to CPU or reloads every request, or when exposing a local model to other machines.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/local_bench.py, which only talks to a server you run. Ollama (MIT) and llama.cpp (MIT) run on Windows, macOS and Linux; GPU support via CUDA, Metal, ROCm/HIP or Vulkan.
metadata:
  domain: 07-inference-serving
  type: playbook
  tier: bronze
  hardware: cpu
  tags: inference,ollama,llama.cpp,llama-server,gguf,local,benchmark,security,llm
  network: "true"
  verified: "2026-12-18"
  version: "0.1.0"
---

# Local Inference (Ollama and llama.cpp)

Two free tools cover almost all local use. **Ollama** is the easy path: one installer, a model library, a
background service and an API on `127.0.0.1:11434`. **llama.cpp** (`llama-server`) is the engine underneath
many tools: more flags, newest features first, and an OpenAI-compatible server. Both run GGUF models on CPU,
Apple Silicon (Metal), NVIDIA (CUDA), AMD (ROCm/HIP or Vulkan) and split a model between GPU and CPU when it
does not fit.

## When to use
- Running a model on a laptop, desktop or single GPU server, offline or for private data.
- "Ollama is slow / uses the CPU / forgets earlier messages / reloads the model every time."
- Choosing context length, GPU layers or parallel slots; giving other apps an OpenAI-compatible endpoint.
- Measuring tokens per second and time to first token before and after a change.

## When not to use
- Many concurrent users on data-centre GPUs: compare engines with `serving-stack-selection` (vLLM, SGLang).
- Choosing the quantisation level: `quantization-selection`. Training memory: `vram-estimation`.
- One endpoint, keys and budgets in front of several models: `llm-gateway-setup`.

## Procedure

### 1. Pick a model that fits
Weights + KV cache + about 1 GiB must fit in GPU memory (or unified memory on a Mac) for full speed. Rough
guide at Q4_K_M with a modest context: 7-9B ≈ 6-7 GiB, 12-14B ≈ 9-11 GiB, 30-32B ≈ 20-22 GiB, 70B ≈ 42-45
GiB. Run `quantization-selection`'s `quant_size.py --fit-gib` for your exact model. Anything that spills to
the CPU runs several times slower; a smaller model fully on the GPU usually beats a bigger one split.

### 2a. Ollama
```bash
ollama pull qwen3:8b                   # or any library model / tag
ollama run qwen3:8b "hello"           # first run loads the model
ollama ps                             # NAME, SIZE, PROCESSOR (e.g. "100% GPU"), CONTEXT, UNTIL
```
Settings that matter (set as environment variables of the **server**, then restart it: systemd
`systemctl edit ollama.service`, macOS `launchctl setenv`, Windows user environment variables):

| Setting | What it does | Notes |
|---|---|---|
| `num_ctx` (Modelfile/API) or `OLLAMA_CONTEXT_LENGTH` | Context window | The default differs by version and docs (the FAQ says 4096; the context-length page says it scales with VRAM: 4k under 24 GiB, 32k at 24-48 GiB, 256k at 48 GiB+). **Set it explicitly** and check the CONTEXT column of `ollama ps`. Too small = the model "forgets" earlier text |
| `keep_alive` (API) / `OLLAMA_KEEP_ALIVE` | How long a model stays loaded | Default 5 minutes; `-1` keeps it loaded, `0` unloads now; the request value overrides the variable |
| `OLLAMA_NUM_PARALLEL` | Parallel requests per model | Default 1 except MLX on Metal (auto). Each slot needs its own KV cache: memory grows with it |
| `OLLAMA_MAX_LOADED_MODELS` | Models in memory at once | Default 3 x GPUs (3 on CPU) if they fit |
| `OLLAMA_MAX_QUEUE` | Queued requests before HTTP 503 | Default 512 |
| `OLLAMA_FLASH_ATTENTION` / `OLLAMA_KV_CACHE_TYPE` | Flash attention; KV cache type `f16`, `q8_0`, `q4_0` | Used automatically where supported; q8_0 KV halves cache memory |
| `num_gpu` (API option) | Layers offloaded to the GPU | Leave automatic unless you need to free VRAM |
| `OLLAMA_HOST` | Bind address | Default `127.0.0.1:11434`. Keep it |
| `OLLAMA_NO_CLOUD=1` | Disables Ollama's cloud models | For machines that must stay local-only |

For a custom model or a GGUF you downloaded, write a Modelfile (start from
[assets/Modelfile.example](assets/Modelfile.example)) and `ollama create my-model -f Modelfile`. Ollama does
not quantise a GGUF on import: pick the quant first.

APIs: native `http://127.0.0.1:11434/api/chat` and `/api/generate`, and OpenAI-compatible
`http://127.0.0.1:11434/v1/` (`base_url` for OpenAI SDKs; any non-empty API key string).

### 2b. llama.cpp (`llama-server`)
Install from the GitHub releases page, `winget install llama.cpp`, `brew install llama.cpp`, conda-forge or
Docker, then:
```bash
llama-server -hf ggml-org/gemma-3-1b-it-GGUF --host 127.0.0.1 --port 8080 \
  -c 16384 -np 2 -ngl all --metrics
# or a local file: llama-server -m ./model-Q4_K_M.gguf ...
```

| Flag | Meaning |
|---|---|
| `-c N` | Total context. With `-np` slots the KV pool is shared between them, so give each slot enough |
| `-np N` | Parallel slots (continuous batching is on by default) |
| `-ngl N\|auto\|all` | Layers on the GPU (default `auto`); `--fit on` (default) adjusts unset options to fit device memory |
| `-ctk q8_0 -ctv q8_0`, `-fa on\|off\|auto` | KV cache type; flash attention (default `auto`) |
| `--host`, `--port` | Default host is `127.0.0.1`. The default port changed between versions (current builds: 9931; older: 8080): **always pass `--port`** |
| `--api-key` / `--api-key-file` | Require a bearer key on the API (`/health` stays public) |
| `--metrics` | Prometheus `/metrics` |

The OpenAI-compatible API is at `http://127.0.0.1:PORT/v1/chat/completions`, with a built-in web UI on the
same port. Responses include a `timings` object (`predicted_per_second` etc.). Recent builds also ship a
`llama` command (`llama serve -hf ...`) that runs a background router for several models.

### 3. Hardware notes
- **Apple Silicon**: Metal is used automatically. Only part of unified memory is available to the GPU; close
  big apps. MLX-based runtimes are an alternative.
- **NVIDIA**: needs a current driver. `CUDA_VISIBLE_DEVICES` picks GPUs.
- **AMD**: ROCm on supported Radeon/Instinct cards (`ROCR_VISIBLE_DEVICES`, or `HIP_VISIBLE_DEVICES` for
  llama.cpp HIP builds); Vulkan builds cover more GPUs, including integrated ones.
- **CPU only**: works; expect a few tokens/s for 7-8B at Q4 on a laptop. Speed is set by memory bandwidth.
  Use a smaller model or a lower quant.

### 4. Benchmark
```bash
B=scripts/local_bench.py
python $B --api ollama --model qwen3:8b --requests 5                        # native API, server timings
python $B --api openai --base-url http://127.0.0.1:8080/v1 --model any --requests 8 --concurrency 2
python $B --api openai --model qwen3:8b --json > before.json                # Ollama /v1, save for comparison
```
It sends one unmeasured warm-up request (model load), then N streamed requests, and prints TTFT, client
decode tokens/s, server decode tokens/s (Ollama `eval_count / eval_duration`; llama.cpp
`timings.predicted_per_second`), end-to-end latency (p50/p95) and aggregate tokens/s. Exit 1 if any request
failed. Compare runs with the same prompt, `--max-tokens` and concurrency. Use your real prompt length:
long prompts mostly change TTFT.

### 5. Read the numbers

| Symptom | Likely cause | Fix |
|---|---|---|
| Decode tok/s far below expectations, `ollama ps` shows CPU/GPU split | Model + context do not fit | Smaller quant or model, smaller `num_ctx`, q8_0 KV cache, fewer parallel slots |
| First request slow, later ones fast | Model load | Normal; raise `keep_alive` if it unloads between uses |
| Every request slow to start | Model reloads (different `num_ctx`/options per request, or `keep_alive` 0) | Use one set of options; check `ollama ps` UNTIL |
| TTFT grows with conversation length | Prompt processing of long history | Prompt caching (on by default), shorter history, GPU offload |
| p95 >> p50 under concurrency | Queueing: more requests than slots | Raise parallel slots if memory allows, or use a batching server (`serving-stack-selection`) |
| Model "forgets" early messages | Context window too small, silent truncation | Raise `num_ctx` / `-c` |

## Verification
- `ollama ps` shows `100% GPU` (when a GPU is intended) and the CONTEXT you set; llama-server's log shows all
  layers offloaded.
- `local_bench.py` exits 0 and reports stable p50 numbers across two runs (within about 10%).
- From another machine, the port is not reachable (`curl http://<lan-ip>:11434/api/version` fails) unless
  you exposed it on purpose behind authentication.

## Common mistakes
- Leaving the context at a small default and losing the start of long documents or chats.
- Setting `OLLAMA_NUM_PARALLEL` high without the memory for one KV cache per slot, so the model spills to CPU.
- Setting variables in your shell instead of the server's environment (service, app or container).
- Comparing benchmarks with different prompts, output lengths or a cold model.
- Running `docker run -p 11434:11434 ...`: Docker publishes on all interfaces by default. Use
  `-p 127.0.0.1:11434:11434`.

## Security notes
- **Do not expose Ollama to the internet.** Its local API has no authentication of its own: anyone who can
  reach port 11434 can run, pull and delete models. Internet scans keep finding thousands of open Ollama
  servers (Cisco Talos, Sept 2025: 1,139 found in a short Shodan scan, 214 answering prompts without
  credentials; later scans by Censys and others report about 10,000). If other machines need it, keep it on
  `127.0.0.1` and put an authenticating reverse proxy or a gateway (`llm-gateway-setup`) in front, or use a
  private VPN. For llama-server use `--api-key` plus TLS at a proxy.
- Keep Ollama and llama.cpp updated: Ollama before 0.1.34 had a path-traversal bug exploitable for remote
  code execution through the API (CVE-2024-37032, "Probllama").
- `OLLAMA_ORIGINS` widens which browser origins may call the API: do not set it to `*`.
- Model provenance: pull from the official library or the original publisher's Hugging Face repository, check
  file hashes, prefer GGUF/safetensors, and scan unknown files (`model-file-scanning`). A GGUF's embedded chat
  template is code-like input: review templates from unknown sources.
- `local_bench.py` refuses non-loopback hosts unless `--allow-remote`, ignores proxy settings, does not follow
  redirects, reads an API key only from the variable named by `--api-key-env`, and never prints it. Only
  benchmark servers you own.

## References
- Ollama docs: FAQ (environment variables, bind address, keep-alive, KV cache type, concurrency),
  context-length, Modelfile, import, API (`eval_count`, `eval_duration`), OpenAI compatibility.
  https://github.com/ollama/ollama/tree/main/docs
- llama.cpp server README (flags, defaults, `timings`, `/health`, `/metrics`) and install docs.
  https://github.com/ggml-org/llama.cpp/tree/master/tools/server
- Cisco Talos / Cisco Blogs (2025), *Detecting Exposed LLM Servers: A Shodan Case Study on Ollama*.
- Wiz Research (2024), *Probllama: Ollama Remote Code Execution Vulnerability (CVE-2024-37032)*; NVD entry.
