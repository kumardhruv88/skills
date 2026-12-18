---
name: gpu-oom-triage
description: Diagnose and fix out-of-memory failures in PyTorch training and inference - GPU (CUDA), host RAM (OOMKilled / exit 137), DataLoader shared memory and Apple MPS - by reading the error, telling "does not fit" from fragmentation, another process, one giant allocation, a leak or long-batch spikes, and applying the matching fix in order of cost. Includes a standard-library triage tool that parses PyTorch OOM messages and per-step memory logs. Use when you see "CUDA out of memory", OutOfMemoryError, OOMKilled, "DataLoader worker is killed", or memory that grows during training.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/oom_triage.py. Fixes apply to PyTorch 2.x on Windows, macOS and Linux, including Colab and Kaggle.
metadata:
  domain: 03-deep-learning
  type: diagnostic
  tier: bronze
  hardware: cpu
  tags: pytorch,gpu,oom,memory,debugging,training,inference,cuda
  verified: "2026-12-18"
  version: "0.1.0"
---

# GPU OOM Triage

"Out of memory" has at least six different causes, and the usual reflex of halving the batch size fixes only
one of them. Read the error first: PyTorch's message says how much was requested, how much the GPU has, how
much PyTorch holds and how much is reserved but unused. Those numbers point to the cause.

## When to use
- `torch.OutOfMemoryError: CUDA out of memory`, `CUBLAS_STATUS_ALLOC_FAILED`, `MPS backend out of memory`.
- A pod or process killed with `OOMKilled` / exit code 137, or `DataLoader worker ... is killed by signal`.
- Training runs for a while, then dies; memory climbs step by step.

## When not to use
- Planning whether a model will fit before running: see `vram-estimation`.
- NaN/Inf losses or divergence: see `loss-divergence-triage`.

## Procedure

### 1. Which memory, and when?
| Signal | Memory |
|---|---|
| `CUDA out of memory`, `OutOfMemoryError` | GPU |
| `OOMKilled`, exit code 137, `Killed`, `DefaultCPUAllocator: can't allocate memory` | host RAM (process or container limit) |
| `DataLoader worker (pid ...) is killed`, errors mentioning `/dev/shm` | host / shared memory used by DataLoader workers |
| `MPS backend out of memory` | Apple unified memory |

Then check *when*. Failing at step 0 means the configuration does not fit. Failing after hundreds of steps
means a leak, fragmentation or one unusually long batch. Failing only in evaluation usually means a
missing `torch.inference_mode()`, or logits kept for the whole set.

### 2. Classify the error message
Save the error text (the whole traceback is fine) and run:

```bash
python scripts/oom_triage.py error train.log        # or:  ... | python scripts/oom_triage.py error -
```

It reads the numbers in PyTorch's message and returns the memory type, the cause and fixes in order:

| Cause | Evidence in the message | First fixes |
|---|---|---|
| **Another process** | `Process <pid> has ...` lines for other processes take a large share | `nvidia-smi`; kill stale notebook kernels/old runs; one job per GPU via `CUDA_VISIBLE_DEVICES` |
| **Fragmentation** | "reserved by PyTorch but unallocated" ≥ the failed request | `PYTORCH_ALLOC_CONF=expandable_segments:True` (older PyTorch: `PYTORCH_CUDA_ALLOC_CONF`), set before Python starts; steadier tensor shapes |
| **One huge allocation** | "Tried to allocate" > 25% of the GPU | logits over a large vocabulary, an s x s attention matrix, eval without `no_grad`: chunked loss, SDPA/FlashAttention, `inference_mode()` |
| **Does not fit** | PyTorch holds nearly all memory, little unallocated | shrink the largest part (step 4) |
| **Host RAM** | OOMKilled / 137 / DefaultCPUAllocator | fewer DataLoader workers, stream data, `mmap`/safetensors loading |
| **Shared memory** | DataLoader worker killed, `/dev/shm` | fewer workers; Docker `--shm-size`; arrays instead of Python object lists |

### 3. If it fails late, record a memory trend
Log memory every N steps, then let the tool tell a leak from spikes:

```python
import json, torch
if step % 50 == 0:
    print(json.dumps({"step": step, "allocated_bytes": torch.cuda.memory_allocated(),
                      "reserved_bytes": torch.cuda.memory_reserved(), "seq_len": int(batch["input_ids"].shape[1])}),
          file=mem_log, flush=True)
```

```bash
python scripts/oom_triage.py trend memory.jsonl
```

- **Leak** (steady growth after warm-up, exit 1): a reference is kept every step. Classic causes:
  - `losses.append(loss)` instead of `loss.item()`;
  - storing `outputs` for metrics without `.detach().cpu()`;
  - lists or caches on the module that keep growing;
  - `retain_graph=True`;
  - hooks that save tensors.

  To find the line, record history with `torch.cuda.memory._record_memory_history()`, dump a snapshot
  with `torch.cuda.memory._dump_snapshot("snap.pickle")`, and open it at pytorch.org/memory_viz.
  The snapshot is a pickle: open it only in that viewer, and only files you produced yourself.
- **Spikes** (peaks on certain batches, often correlated with `seq_len`): cap the maximum length, bucket by
  length, or batch by token count. Size the job for the worst batch.
- **Stable**: the configuration does not fit (go to step 4), or another process is the cause.

### 4. Shrink the footprint, cheapest first
1. Halve the micro-batch and double gradient accumulation (same effective batch, same results).
2. bf16 autocast (`torch.autocast("cuda", dtype=torch.bfloat16)`; fp16 + GradScaler on GPUs without bf16 such as the T4).
3. Gradient checkpointing (about 20-30% slower, much less activation memory).
4. SDPA / FlashAttention (`attn_implementation="sdpa"` in Transformers) and shorter maximum sequence length.
5. 8-bit optimizer (bitsandbytes `AdamW8bit`), or LoRA / QLoRA instead of full fine-tuning.
6. Shard across GPUs: FSDP / DeepSpeed ZeRO. Or use a bigger GPU.

Re-run `vram-estimation` with the new settings, then confirm with a short run reading
`torch.cuda.max_memory_allocated()`.

### 5. Things that do not work
- `torch.cuda.empty_cache()` in the training loop: it returns cached blocks to the driver, which does not
  give your process more memory and slows every step. It helps only when another process needs the memory.
- `del` plus `gc.collect()` while a reference still exists elsewhere (a list, a closure, an exception
  traceback in a notebook: `sys.last_traceback` keeps the frames, and their tensors, alive).
- Retrying with the same settings on Colab/Kaggle after an OOM in a notebook: restart the runtime. The
  failed cell's tensors may still be referenced.

## Verification
- The fix matches the classified cause, and the same step/batch that failed now passes.
- For leaks: the trend after the fix is `stable` (`oom_triage.py trend` exits 0) over at least as many steps
  as the original failure.
- Peak `torch.cuda.max_memory_allocated()` at the longest sequence leaves at least 1-2 GiB of headroom.

## Common mistakes
- Halving the batch size to "fix" a leak: it only delays the crash.
- Setting the allocator environment variable inside the script after CUDA is initialised: it has no effect.
- Measuring memory at the average sequence length.
- Ignoring host RAM: a GPU job killed with exit code 137 never shows a CUDA error.
- Keeping evaluation outputs on the GPU for the whole validation set.

## Security notes
- Memory snapshots (`_dump_snapshot`) are pickle files. Loading a pickle can run code, so never open
  snapshots from others outside the memory_viz web viewer. This tool deliberately does not read them.
- Logs pasted into issues can contain paths, usernames and data samples. Trim them first.

## References
- PyTorch docs: CUDA semantics, memory management and the caching allocator; `PYTORCH_ALLOC_CONF`
  (alias `PYTORCH_CUDA_ALLOC_CONF`), `expandable_segments`.
- PyTorch docs: *Understanding CUDA Memory Usage* (memory snapshots, pytorch.org/memory_viz).
- Chen et al. (2016), *Training Deep Nets with Sublinear Memory Cost*, arXiv:1604.06174 (gradient checkpointing).
- Dettmers et al. (2022), *8-bit Optimizers via Block-wise Quantization*, ICLR.
