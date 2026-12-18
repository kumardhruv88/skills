#!/usr/bin/env python3
"""Triage out-of-memory failures in PyTorch training and inference.

Standard library only, Python 3.10+, no network. Never loads pickles (memory snapshots are pickles: open
them in PyTorch's own viewer, not with this tool).

  error FILE|-     classify an OOM error message / log: which memory (GPU, host RAM, Apple MPS), whose memory
                   (this process, other processes), and the likely cause (doesn't fit, fragmentation, one huge
                   allocation)
  trend FILE       read per-step memory samples (JSON Lines) and tell a leak (steady growth) from spikes
                   (driven by long batches) from a stable footprint

trend input, one object per line (bytes or GiB; seq_len optional):
  {"step": 10, "allocated_gib": 9.8, "reserved_gib": 11.0, "seq_len": 1024}
  {"step": 20, "allocated_bytes": 10522669875, "reserved_bytes": 11811160064}
  record with torch.cuda.memory_allocated() / memory_reserved() / max_memory_allocated() every N steps.

Exit codes: 0 analysed, 1 a leak was detected (trend) or no OOM signature found (error), 2 input error.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

GIB = 1024 ** 3
UNITS = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": GIB, "TiB": 1024 ** 4,
         "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "TB": 1000 ** 4}
SIZE = r"(\d+(?:\.\d+)?)\s*(B|KiB|MiB|GiB|TiB|KB|MB|GB|TB)"
MAX_BYTES = 50_000_000

RX = {
    "cuda_oom": re.compile(r"CUDA out of memory|OutOfMemoryError|CUBLAS_STATUS_ALLOC_FAILED|"
                           r"CUDA error: out of memory", re.I),
    "mps_oom": re.compile(r"MPS backend out of memory", re.I),
    "host_oom": re.compile(r"\bOOMKilled\b|exit code 137|\bKilled\b\s*$|DefaultCPUAllocator: (?:can't|not enough)|"
                           r"Cannot allocate memory|std::bad_alloc|MemoryError", re.I | re.M),
    "dataloader_killed": re.compile(r"DataLoader worker \(pid[^)]{0,40}\) is killed by signal: Killed", re.I),
    "shm": re.compile(r"(?:unable to (?:write to|open) (?:file )?</?torch_|insufficient shared memory|/dev/shm)", re.I),
    "tried": re.compile(r"Tried to allocate " + SIZE),
    "capacity": re.compile(r"total capacity of " + SIZE),
    "free": re.compile(r"of which " + SIZE + r" is free"),
    "process": re.compile(r"Process (\d+) has " + SIZE + r" memory in use"),
    "this_process": re.compile(r"this process has " + SIZE + r" memory in use"),
    "allocated": re.compile(SIZE + r" is allocated by PyTorch"),
    "reserved_unalloc": re.compile(SIZE + r" is reserved by PyTorch but unallocated"),
    "legacy_reserved": re.compile(SIZE + r" reserved in total by PyTorch"),
    "legacy_allocated": re.compile(SIZE + r" already allocated"),
}


def _bytes(num: str, unit: str) -> int:
    return int(float(num) * UNITS[unit])


def _first(name: str, text: str) -> int | None:
    m = RX[name].search(text)
    return _bytes(*m.groups()) if m else None


@dataclass
class Diagnosis:
    memory: str                     # gpu | host | mps | unknown
    cause: str
    numbers_gib: dict = field(default_factory=dict)
    actions: list = field(default_factory=list)


def diagnose_error(text: str) -> Diagnosis | None:
    if RX["mps_oom"].search(text):
        return Diagnosis("mps", "Apple MPS memory exhausted", actions=[
            "reduce batch size / sequence length; MPS shares unified memory with the OS and other apps",
            "PYTORCH_MPS_HIGH_WATERMARK_RATIO raises the limit but can make the whole machine swap: use with care"])
    if RX["dataloader_killed"].search(text) or RX["shm"].search(text):
        return Diagnosis("host", "DataLoader workers ran out of host or shared memory", actions=[
            "lower num_workers and prefetch_factor; avoid holding the whole dataset in each worker",
            "in Docker, raise --shm-size (default 64 MB) or use --ipc=host on a trusted machine",
            "store samples as numpy arrays / memory-mapped files instead of Python lists of objects"])
    cuda = RX["cuda_oom"].search(text)
    if not cuda:
        if RX["host_oom"].search(text):
            return Diagnosis("host", "host RAM exhausted (process killed by the OS / container limit)", actions=[
                "check the container or VM memory limit (OOMKilled / exit code 137)",
                "lower DataLoader num_workers x prefetch_factor; stream the dataset instead of loading it",
                "load checkpoints with mmap=True / safetensors and low_cpu_mem_usage to avoid full copies",
                "raise the memory limit only after the above, with a measured reason"])
        return None
    n = {k: _first(k, text) for k in ("tried", "capacity", "free", "allocated", "reserved_unalloc",
                                       "this_process", "legacy_reserved", "legacy_allocated")}
    others = [(int(pid), _bytes(num, unit)) for pid, num, unit in RX["process"].findall(text)]
    gib = {k: round(v / GIB, 3) for k, v in n.items() if v is not None}
    cap, tried = n["capacity"], n["tried"]
    allocated = n["allocated"] or n["legacy_allocated"]
    unalloc = n["reserved_unalloc"]
    if unalloc is None and n["legacy_reserved"] is not None and allocated is not None:
        unalloc = max(n["legacy_reserved"] - allocated, 0)
    this_proc = n["this_process"]
    other_use = 0
    if others:
        gib["processes_gib"] = {str(pid): round(b / GIB, 3) for pid, b in others}
        # With several processes listed, everything except the largest PyTorch user is "someone else".
        if this_proc is not None:
            other_use = sum(b for _, b in others) - this_proc
        elif len(others) > 1:
            other_use = sum(b for _, b in others) - max(b for _, b in others)
    actions: list[str] = []
    if cap and other_use > 0.15 * cap:
        cause = "other processes hold a large share of this GPU"
        actions += ["run nvidia-smi: stop stale notebook kernels, old runs or a second job on the same GPU",
                    "set CUDA_VISIBLE_DEVICES so each job gets its own GPU"]
    elif unalloc is not None and tried is not None and unalloc >= tried and (not cap or unalloc > 0.05 * cap):
        cause = "fragmentation: enough memory is reserved but not in one contiguous block"
        actions += ["set PYTORCH_ALLOC_CONF=expandable_segments:True before starting Python "
                    "(older PyTorch: PYTORCH_CUDA_ALLOC_CONF)",
                    "keep tensor shapes steady: pad/bucket sequence lengths instead of fully dynamic shapes",
                    "avoid torch.cuda.empty_cache() in the loop; it rarely helps and slows training"]
    elif cap and tried and tried > 0.25 * cap:
        cause = "one very large allocation"
        actions += ["usually logits (batch x seq x vocab, fp32), an s x s attention matrix, or evaluation "
                    "without torch.no_grad()/inference_mode()",
                    "compute the loss in chunks, use SDPA/FlashAttention, wrap eval in torch.inference_mode()",
                    "for generation, keep only last-token logits"]
    else:
        cause = "the workload does not fit: PyTorch itself holds nearly all memory"
        actions += ["estimate the footprint (see vram-estimation) and shrink the largest part",
                    "halve the micro-batch and add gradient accumulation; enable gradient checkpointing",
                    "bf16 autocast, 8-bit optimizer, LoRA/QLoRA, or shard with FSDP/ZeRO",
                    "if it failed only after many steps, record a memory trend: it may be a leak"]
    return Diagnosis("gpu", cause, gib, actions)


def _fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Least-squares slope and R^2."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0:
        return 0.0, 0.0
    slope = sxy / sxx
    r2 = (sxy * sxy) / (sxx * syy) if syy else 0.0
    return slope, r2


def _num(rec: dict, key_gib: str, key_bytes: str, where: str) -> float | None:
    for key, scale in ((key_gib, 1.0), (key_bytes, 1 / GIB)):
        if key in rec:
            v = rec[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError(f"{where}: {key} must be a finite non-negative number")
            return v * scale
    return None


def analyse_trend(text: str, min_points: int = 8) -> dict:
    rows = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        where = f"line {lineno}"
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{where}: invalid JSON ({exc.msg})") from None
        if not isinstance(rec, dict):
            raise ValueError(f"{where}: expected an object")
        step = rec.get("step")
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            raise ValueError(f"{where}: step must be a non-negative integer")
        alloc = _num(rec, "allocated_gib", "allocated_bytes", where)
        if alloc is None:
            raise ValueError(f"{where}: need allocated_gib or allocated_bytes")
        reserved = _num(rec, "reserved_gib", "reserved_bytes", where)
        seq = rec.get("seq_len")
        if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0):
            raise ValueError(f"{where}: seq_len must be a positive integer")
        rows.append((step, alloc, reserved, seq))
    if len(rows) < min_points:
        raise ValueError(f"need at least {min_points} samples, got {len(rows)}")
    rows.sort()
    steps = [float(r[0]) for r in rows]
    alloc = [r[1] for r in rows]
    # Ignore the warm-up (first 10% of samples): optimizer state and caches are created there.
    k = max(1, len(rows) // 10)
    slope, r2 = _fit(steps[k:], alloc[k:])
    span = steps[-1] - steps[k]
    growth = slope * span
    base = sorted(alloc[k:])[len(alloc[k:]) // 2]
    result = {"samples": len(rows), "steps": [int(steps[0]), int(steps[-1])],
              "allocated_gib": {"min": round(min(alloc), 3), "median": round(base, 3), "max": round(max(alloc), 3)},
              "slope_gib_per_1k_steps": round(slope * 1000, 4), "r2": round(r2, 3),
              "growth_after_warmup_gib": round(growth, 3)}
    seqs = [r[3] for r in rows[k:]]
    if all(s is not None for s in seqs) and len(set(seqs)) > 1:
        s_slope, s_r2 = _fit([float(s) for s in seqs], alloc[k:])
        result["seq_len_r2"] = round(s_r2, 3)
    else:
        s_r2 = 0.0
    reserved = [r[2] for r in rows if r[2] is not None]
    if reserved and len(reserved) == len(rows):
        gap = max(rv - a for rv, a in zip(reserved, alloc))
        result["max_reserved_minus_allocated_gib"] = round(gap, 3)
    leak = r2 >= 0.8 and growth > max(0.05 * base, 0.1)
    spiky = (max(alloc) - base) > max(0.15 * base, 0.25)
    if leak:
        verdict = "leak"
        actions = ["something keeps references every step: loss/outputs appended without .item()/.detach(), "
                   "growing caches or lists, hooks, retain_graph=True",
                   "in eval, use torch.inference_mode(); clear accumulated metrics tensors",
                   "take a memory snapshot (torch.cuda.memory._record_memory_history + _dump_snapshot) and open "
                   "it in pytorch.org/memory_viz to see which stack trace keeps growing"]
    elif spiky:
        verdict = "spikes"
        actions = ["peaks come from particular batches"
                   + (" and track sequence length" if s_r2 >= 0.5 else "") +
                   ": cap max sequence length, bucket/sort by length, or use token-based batching",
                   "size the job for the largest batch, not the average"]
    else:
        verdict = "stable"
        actions = ["memory is steady: if it still runs out, the configuration does not fit (see vram-estimation) "
                   "or another process takes memory"]
    result["verdict"], result["actions"] = verdict, actions
    return result


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read(MAX_BYTES)
    p = Path(path)
    if p.stat().st_size > MAX_BYTES:
        raise ValueError(f"{p} is larger than {MAX_BYTES} bytes; pass the relevant part of the log")
    return p.read_text(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("error", help="classify an OOM error message or log")
    pe.add_argument("log", help="file with the error text, or - for stdin")
    pe.add_argument("--json", action="store_true")
    pt = sub.add_parser("trend", help="analyse per-step memory samples (JSON Lines)")
    pt.add_argument("samples")
    pt.add_argument("--min-points", type=int, default=8)
    pt.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        text = _read(args.log if args.cmd == "error" else args.samples)
        if args.cmd == "trend":
            if args.min_points < 3:
                raise ValueError("--min-points must be at least 3")
            result = analyse_trend(text, args.min_points)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.cmd == "error":
        d = diagnose_error(text)
        if d is None:
            print(json.dumps({"found": False}) if args.json else "no out-of-memory signature found in the input")
            return 1
        if args.json:
            print(json.dumps({"found": True, **asdict(d)}, indent=2))
        else:
            print(f"memory: {d.memory}\ncause:  {d.cause}")
            for k, v in d.numbers_gib.items():
                print(f"  {k}: {v}" + (" GiB" if not isinstance(v, dict) else ""))
            for a in d.actions:
                print(f"  - {a}")
        return 0
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        a = result["allocated_gib"]
        print(f"{result['samples']} samples, steps {result['steps'][0]}-{result['steps'][1]}: allocated "
              f"min {a['min']} / median {a['median']} / max {a['max']} GiB")
        print(f"trend after warm-up: {result['slope_gib_per_1k_steps']:+} GiB per 1k steps (R^2 {result['r2']}), "
              f"growth {result['growth_after_warmup_gib']:+} GiB")
        if "seq_len_r2" in result:
            print(f"memory vs sequence length R^2: {result['seq_len_r2']}")
        print(f"verdict: {result['verdict']}")
        for act in result["actions"]:
            print(f"  - {act}")
    return 1 if result["verdict"] == "leak" else 0


if __name__ == "__main__":
    sys.exit(main())
