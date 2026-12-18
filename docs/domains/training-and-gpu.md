# Domains 03–07 — Deep Learning, LLMs from Scratch, Post-Training, GPU and Serving

> Constraint: **free hardware only.** Laptop CPU, Google Colab (free T4) and Kaggle (free GPU quota).
> Every skill states its hardware tier and degrades gracefully to CPU and tiny models for testing.

## 1. Hardware tiers used in every skill

| Tier | Hardware | Example use |
|---|---|---|
| `cpu` | Any laptop | Unit tests, tiny models (≤ 50M params), tokenizer training, gloo-backend distributed tests |
| `free-gpu` | Colab T4 16 GB / Kaggle GPU | QLoRA on 1–8B models, small-GPT pretraining, vLLM experiments |
| `multi-gpu` | Kaggle dual-GPU / your own | DDP/FSDP demonstrations |
| `optional-cloud` | Paid | Mentioned only as an alternative; never required |

## 2. The "Build Your Own LLM" path (domain 04)

A guided, agent-executable curriculum, inspired by rasbt/LLMs-from-scratch, karpathy/nanoGPT and nanochat
(linked as references, not copied):

```
 1 bpe-tokenizer-training      → train BPE on a small corpus; check fertility per language 🌐
 2 transformer-implementation  → attention, causal mask, RoPE, RMSNorm, GQA, KV cache, with unit tests
 3 pretraining-data-pipeline   → dedup, quality filter, PII scrub 🛡, mixing, packing
 4 small-gpt-pretraining       → TinyStories-scale model on a free GPU; loss curves; checkpoints
 5 base-model-evaluation       → perplexity, small lm-eval-harness tasks
 6 (post-training)             → sft-dataset-curation → lora-qlora-finetuning → preference-tuning-dpo
 7 (serving)                   → adapter-merge-and-export → GGUF → local-inference with Ollama
```

Each step has a **checkpoint test**, e.g. "attention output matches the reference implementation within
1e-5", or "validation loss below X after N steps". The agent then knows objectively whether a step worked.

## 3. Diagnostic skills (the differentiator)

| Skill | Triage order the agent must follow |
|---|---|
| `loss-divergence-triage` | Data (NaN/Inf, label range) → LR too high / no warmup → fp16 overflow (switch to bf16, loss scaling) → gradient explosion (clip, check norms) → bad init / normalisation → optimiser state after resume |
| `gpu-oom-triage` | Measure first (`torch.cuda.max_memory_allocated`) → batch size / sequence length → gradient accumulation → activation checkpointing → mixed precision → 8-bit optimiser → LoRA/QLoRA → offload; uses `vram-estimation` to predict |
| `training-sanity-checks` | Initial loss ≈ −ln(1/vocab); overfit one batch; gradient flow per layer; data/label visual check; eval mode for eval |
| `dataloader-throughput` | GPU util → workers, pin_memory, prefetch → decoding cost → storage |
| `distributed-hang-triage` | Rank-dependent code paths, mismatched collectives, NCCL env flags, timeouts |
| `finetune-regression-check` 🛡 | Base capability evals + safety evals before vs after fine-tuning; catastrophic forgetting |

## 4. Decision skills

| Skill | Decision |
|---|---|
| `vram-estimation` | Params × bytes + optimiser states + gradients + activations (+ KV cache for inference) → which method fits on which tier |
| `finetune-or-not` | Prompting → RAG → fine-tuning, by data volume, latency, knowledge vs behaviour change |
| `parallelism-strategy` | DDP vs FSDP vs ZeRO stage vs tensor/pipeline parallel, by model size and interconnect |
| `quantization-selection` | GGUF Q4_K_M/Q5/Q8, AWQ, GPTQ, FP8: quality vs memory vs hardware support |
| `serving-stack-selection` | Ollama/llama.cpp (laptop, edge) vs vLLM/SGLang (GPU throughput) vs TGI; by concurrency, hardware and features |
| `mixed-precision-selection` | fp16 vs bf16 vs fp8 by GPU generation (a T4 has no bf16 support) |

## 5. Free stack

PyTorch, Hugging Face Transformers/Datasets/PEFT/TRL, Unsloth, Axolotl, Accelerate, DeepSpeed, Optuna,
MLflow, lm-evaluation-harness, Ollama, llama.cpp, vLLM, SGLang, Locust/k6.
