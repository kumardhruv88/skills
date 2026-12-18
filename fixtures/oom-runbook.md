# Runbook: training job killed by out-of-memory (OOM)

Owner: ML platform team. Applies to PyTorch training jobs on our Kubernetes GPU nodes.

## Symptoms
- Pod status `OOMKilled` (exit code 137) - host/container RAM.
- Log line `torch.OutOfMemoryError: CUDA out of memory` - GPU memory.
- Job slows down then dies after N steps - usually a leak (tensors kept in a list, growing caches).

## Triage (in this order)
1. Which memory? `kubectl describe pod <pod>`: Last State `OOMKilled` = CPU RAM. CUDA error in logs = GPU.
2. When? Fails at step 0 = the config doesn't fit. Fails after many steps = leak or variable-length batches.
3. GPU, fails at start: halve per-device batch size and use gradient accumulation to keep the effective batch;
   enable bf16 mixed precision; enable activation checkpointing for large models.
4. GPU, fails later: check for `loss` (not `loss.item()`) appended to a Python list; long sequences in
   rare batches - cap max sequence length or bucket by length; call `torch.cuda.memory_summary()` at intervals.
5. CPU RAM: DataLoader workers x prefetch factor x batch size; dataset loaded fully into memory; pinned memory.
   Reduce `num_workers`, stream the dataset, raise the pod memory limit only with a reason.
6. Still failing: shard optimizer state (FSDP / ZeRO-2) or move to a larger GPU class; file a capacity ticket.

## Verify
- Job passes 2x the step count where it previously died, with peak memory (nvidia-smi / container metrics)
  below 90% of the limit.
- Note the change and its memory impact in the job's README.

## Don'ts
- Don't set `PYTORCH_CUDA_ALLOC_CONF` flags at random; record what you changed and why.
- Don't raise pod memory limits cluster-wide to fix one job.
