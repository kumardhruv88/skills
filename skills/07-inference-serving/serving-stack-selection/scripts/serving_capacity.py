#!/usr/bin/env python3
"""Back-of-envelope LLM serving capacity: KV-cache tokens, concurrent sequences, decode throughput bound.

Standard library only, Python 3.10+, no network, no GPU needed. Every output is an ESTIMATE for planning;
confirm with a load test on the real engine, model and traffic.

Model size: a Hugging Face config.json (--config; parameters counted exactly for Llama/Mistral/Qwen-style
gated-MLP models and GPT-2-style models, as in the vram-estimation skill) or --params-b with
--kv-kib-per-token.

Per GPU, with tensor parallelism over --num-gpus GPUs:

  usable        gpu_gib x mem_util                                   (engine memory fraction)
  weights       params x bytes per weight / num_gpus                 (quantised dtypes: linear layers only,
                                                                       embeddings/LM head 16-bit)
  kv budget     usable - weights - overhead                          (activations, CUDA graphs, workspace)
  kv per token  2 x layers x kv_heads_per_gpu x head_dim x kv bytes  (kv_heads_per_gpu = ceil(kv_heads / N))
  kv capacity   kv budget / kv per token                             tokens held across all sequences
  max seqs      floor(kv capacity / (prompt + output tokens))         each sequence at its full length

Decode upper bound from memory bandwidth (--bandwidth-gbs, GB/s per GPU, from the datasheet): one decode
step for a batch of B sequences reads every weight once plus each sequence's KV cache, so
    step time >= (weights per GPU + B x avg_context x kv per token) / bandwidth
    tokens/s  <= B / step time,   avg_context = prompt + output / 2.
Assumptions: dense model (MoE reads only active experts per token, so this is pessimistic at small batch),
no compute limit (large batches become compute-bound, so the aggregate bound is optimistic), no
tensor-parallel communication cost, no prefill. Real engines reach a fraction of this bound.

Exit codes: 0 fits (the target concurrency, if given), 1 does not fit, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

GIB = 1024 ** 3
MAX_CONFIG_BYTES = 5 * 1024 * 1024
WEIGHT_BPW = {"bf16": 16.0, "fp16": 16.0, "fp8": 8.0, "int8": 8.0,
              "awq-int4": 4.0 + 16 / 128 + 4 / 128, "gptq-int4": 4.0 + 16 / 128 + 4 / 128,
              "mxfp4": 4.25, "nvfp4": 4.5}
KV_BYTES = {"fp32": 4.0, "bf16": 2.0, "fp16": 2.0, "fp8": 1.0}
GATED_MODEL_TYPES = {"llama", "mistral", "mixtral", "qwen2", "qwen2_moe", "qwen3", "qwen3_moe", "gemma", "gemma2",
                     "gemma3_text", "phi3", "olmo", "olmo2", "granite", "cohere", "stablelm", "smollm3"}
DISCLAIMER = "estimates for planning only: confirm with a load test on the real engine and traffic"


class InputError(ValueError):
    pass


@dataclass
class Arch:
    hidden: int
    layers: int
    heads: int
    kv_heads: int
    head_dim: int
    intermediate: int
    vocab: int
    gated: bool
    tied: bool
    experts: int = 1
    positions: int = 0
    biases: bool = False

    def attn_linear(self) -> int:
        q = self.hidden * self.heads * self.head_dim
        kv = 2 * self.hidden * self.kv_heads * self.head_dim
        o = self.heads * self.head_dim * self.hidden
        b = (self.heads + 2 * self.kv_heads) * self.head_dim + self.hidden if self.biases else 0
        return q + kv + o + b

    def mlp_linear(self) -> int:
        mats = 3 if self.gated else 2
        b = (self.intermediate + self.hidden) if self.biases else 0
        router = self.hidden * self.experts if self.experts > 1 else 0
        return self.experts * (mats * self.hidden * self.intermediate + b) + router

    def linear_params(self) -> int:
        return self.layers * (self.attn_linear() + self.mlp_linear())

    def other_params(self) -> int:
        norm = 2 * self.hidden if self.biases else self.hidden
        emb = self.vocab * self.hidden + self.positions * self.hidden
        head = 0 if self.tied else self.vocab * self.hidden
        return emb + head + self.layers * 2 * norm + norm

    def total_params(self) -> int:
        return self.linear_params() + self.other_params()


def _pos_int(cfg: dict, *keys, default=None) -> int:
    for k in keys:
        if k in cfg and cfg[k] is not None:
            v = cfg[k]
            if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                raise InputError(f"config.{k} must be a positive integer")
            return v
    if default is not None:
        return default
    raise InputError(f"config is missing {' / '.join(keys)}")


def arch_from_config(cfg: dict) -> Arch:
    if not isinstance(cfg, dict):
        raise InputError("config must be a JSON object")
    if isinstance(cfg.get("text_config"), dict):
        cfg = cfg["text_config"]
    if "n_embd" in cfg:  # GPT-2 family
        hidden = _pos_int(cfg, "n_embd")
        heads = _pos_int(cfg, "n_head")
        if hidden % heads:
            raise InputError("n_embd is not divisible by n_head")
        return Arch(hidden=hidden, layers=_pos_int(cfg, "n_layer"), heads=heads, kv_heads=heads,
                    head_dim=hidden // heads, intermediate=_pos_int(cfg, "n_inner", default=4 * hidden),
                    vocab=_pos_int(cfg, "vocab_size"), gated=False,
                    tied=cfg.get("tie_word_embeddings", True) is not False,
                    positions=_pos_int(cfg, "n_positions", "n_ctx", default=1024), biases=True)
    hidden = _pos_int(cfg, "hidden_size")
    heads = _pos_int(cfg, "num_attention_heads")
    if hidden % heads and "head_dim" not in cfg:
        raise InputError("hidden_size is not divisible by num_attention_heads; set head_dim")
    gated = cfg.get("model_type") in GATED_MODEL_TYPES or cfg.get("hidden_act") == "silu"
    experts = _pos_int(cfg, "num_local_experts", "num_experts", default=1)
    if experts > 1:
        intermediate = _pos_int(cfg, "moe_intermediate_size", "intermediate_size")
    else:
        intermediate = _pos_int(cfg, "intermediate_size")
    arch = Arch(hidden=hidden, layers=_pos_int(cfg, "num_hidden_layers"), heads=heads,
                kv_heads=_pos_int(cfg, "num_key_value_heads", default=heads),
                head_dim=_pos_int(cfg, "head_dim", default=hidden // heads),
                intermediate=intermediate, vocab=_pos_int(cfg, "vocab_size"), gated=gated,
                tied=cfg.get("tie_word_embeddings", False) is True, experts=experts)
    if arch.heads % arch.kv_heads:
        raise InputError("num_attention_heads must be a multiple of num_key_value_heads")
    return arch


def _num(name: str, value, *, positive=True, upper=None) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not math.isfinite(value) or (value <= 0 if positive else value < 0):
        raise InputError(f"--{name} must be a finite {'positive' if positive else 'non-negative'} number")
    if upper is not None and value > upper:
        raise InputError(f"--{name} must be at most {upper:g}")


def plan(args, arch: Arch | None) -> dict:
    n = args.num_gpus
    notes = []
    bpw = WEIGHT_BPW[args.weight_dtype]
    if arch:
        params = arch.total_params()
        if args.weight_dtype in ("bf16", "fp16"):
            weight_bytes = params * bpw / 8
        else:
            weight_bytes = arch.linear_params() * bpw / 8 + arch.other_params() * 2.0
        if arch.heads % n:
            raise InputError(f"num_attention_heads ({arch.heads}) must be divisible by --num-gpus ({n})")
        if arch.kv_heads >= n and arch.kv_heads % n:
            raise InputError(f"num_key_value_heads ({arch.kv_heads}) must be divisible by --num-gpus ({n})")
        kv_heads_per_gpu = math.ceil(arch.kv_heads / n)
        if arch.kv_heads < n:
            notes.append(f"{arch.kv_heads} KV heads over {n} GPUs: KV heads are replicated, one per GPU")
        kv_per_token_gpu = 2 * arch.layers * kv_heads_per_gpu * arch.head_dim * KV_BYTES[args.kv_dtype]
        kv_per_token_total = 2 * arch.layers * arch.kv_heads * arch.head_dim * KV_BYTES[args.kv_dtype]
        if arch.experts > 1:
            notes.append("MoE: all experts are counted in memory; the bandwidth bound reads every expert "
                         "each step, which is pessimistic at small batch sizes")
    else:
        params = int(round(args.params_b * 1e9))
        weight_bytes = params * bpw / 8
        if args.weight_dtype not in ("bf16", "fp16"):
            notes.append("no config: every parameter counted as quantised (embeddings usually stay 16-bit)")
        kv_per_token_total = args.kv_kib_per_token * 1024 * KV_BYTES[args.kv_dtype] / 2.0
        kv_per_token_gpu = kv_per_token_total / n
        notes.append("--kv-kib-per-token is taken as the 16-bit size and scaled by --kv-dtype")
    weights_gpu = weight_bytes / n
    usable = args.gpu_gib * GIB * args.mem_util
    overhead = args.overhead_gib * GIB
    kv_budget = usable - weights_gpu - overhead
    seq_tokens = args.prompt_tokens + args.output_tokens
    if kv_budget > 0:
        capacity = int(kv_budget // kv_per_token_gpu)
        max_seqs = capacity // seq_tokens
    else:
        capacity, max_seqs = 0, 0
    fits = kv_budget > 0 and max_seqs >= 1 and (args.concurrency is None or max_seqs >= args.concurrency)
    out = {
        "params": params, "weight_dtype": args.weight_dtype, "kv_dtype": args.kv_dtype, "num_gpus": n,
        "weights_gib_total": weight_bytes / GIB, "weights_gib_per_gpu": weights_gpu / GIB,
        "usable_gib_per_gpu": usable / GIB, "overhead_gib_per_gpu": args.overhead_gib,
        "kv_budget_gib_per_gpu": kv_budget / GIB,
        "kv_bytes_per_token_total": kv_per_token_total, "kv_bytes_per_token_per_gpu": kv_per_token_gpu,
        "kv_capacity_tokens": capacity, "tokens_per_sequence": seq_tokens,
        "max_concurrent_sequences": max_seqs, "target_concurrency": args.concurrency, "fits": fits,
        "decode": None, "notes": notes, "disclaimer": DISCLAIMER,
    }
    if args.bandwidth_gbs is not None:
        bw = args.bandwidth_gbs * 1e9
        avg_ctx = args.prompt_tokens + args.output_tokens / 2.0

        def step_time(batch: int) -> float:
            return (weights_gpu + batch * avg_ctx * kv_per_token_gpu) / bw

        batch = min(args.concurrency or max_seqs, max_seqs)
        decode = {"bandwidth_gbs_per_gpu": args.bandwidth_gbs, "avg_context_tokens": avg_ctx,
                  "single_stream_tps_upper": 1.0 / step_time(1), "batch": batch,
                  "aggregate_tps_upper": batch / step_time(batch) if batch else 0.0,
                  "per_sequence_tps_upper": 1.0 / step_time(batch) if batch else 0.0}
        out["decode"] = decode
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--config", help="Hugging Face config.json")
    src.add_argument("--params-b", type=float, help="parameter count in billions (needs --kv-kib-per-token)")
    p.add_argument("--kv-kib-per-token", type=float, help="16-bit KV cache KiB per token (with --params-b)")
    p.add_argument("--weight-dtype", choices=list(WEIGHT_BPW), default="bf16")
    p.add_argument("--kv-dtype", choices=list(KV_BYTES), default="bf16")
    p.add_argument("--gpu-gib", type=float, required=True, help="memory per GPU in GiB (e.g. 79 for an 80 GB card)")
    p.add_argument("--num-gpus", type=int, default=1, help="tensor-parallel GPUs for one replica")
    p.add_argument("--mem-util", type=float, default=0.90,
                   help="fraction of GPU memory the engine may use (default 0.90; engines differ)")
    p.add_argument("--overhead-gib", type=float, default=2.0, help="per-GPU activations/graphs/workspace (default 2)")
    p.add_argument("--prompt-tokens", type=int, required=True, help="typical prompt length (use p90 for safety)")
    p.add_argument("--output-tokens", type=int, required=True, help="typical output length (use p90 for safety)")
    p.add_argument("--concurrency", type=int, help="target concurrent sequences per replica")
    p.add_argument("--bandwidth-gbs", type=float, help="GPU memory bandwidth in GB/s from the datasheet")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        _num("params-b", args.params_b, upper=100_000)
        _num("kv-kib-per-token", args.kv_kib_per_token, upper=1e7)
        _num("gpu-gib", args.gpu_gib, upper=1e5)
        _num("overhead-gib", args.overhead_gib, positive=False, upper=1e5)
        _num("bandwidth-gbs", args.bandwidth_gbs, upper=1e6)
        _num("mem-util", args.mem_util)
        if args.mem_util > 1:
            raise InputError("--mem-util must be in (0, 1]")
        if not 0 < args.num_gpus <= 1024:
            raise InputError("--num-gpus must be between 1 and 1024")
        for name in ("prompt_tokens", "output_tokens"):
            if not 0 <= getattr(args, name) <= 100_000_000:
                raise InputError(f"--{name.replace('_', '-')} must be between 0 and 100000000")
        if args.prompt_tokens + args.output_tokens == 0:
            raise InputError("--prompt-tokens + --output-tokens must be positive")
        if args.concurrency is not None and not 0 < args.concurrency <= 10_000_000:
            raise InputError("--concurrency must be positive")
        arch = None
        if args.config:
            if args.kv_kib_per_token is not None:
                raise InputError("--kv-kib-per-token is only for --params-b; the config gives the KV shape")
            path = Path(args.config)
            try:
                if path.stat().st_size > MAX_CONFIG_BYTES:
                    raise InputError(f"config {args.config} is larger than {MAX_CONFIG_BYTES} bytes")
                cfg = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise InputError(f"cannot read config {args.config}: {exc}") from None
            arch = arch_from_config(cfg)
        elif args.kv_kib_per_token is None:
            raise InputError("--params-b needs --kv-kib-per-token (or use --config)")
        result = plan(args, arch)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        r = result
        print(f"ESTIMATE  model {r['params'] / 1e9:.2f} B params, weights {r['weight_dtype']}, KV {r['kv_dtype']}, "
              f"{r['num_gpus']} GPU(s) x {args.gpu_gib:g} GiB at {args.mem_util:g}")
        print(f"  weights        {r['weights_gib_per_gpu']:9.2f} GiB per GPU ({r['weights_gib_total']:.2f} total)")
        print(f"  overhead       {r['overhead_gib_per_gpu']:9.2f} GiB per GPU")
        print(f"  KV budget      {r['kv_budget_gib_per_gpu']:9.2f} GiB per GPU")
        print(f"  KV per token   {r['kv_bytes_per_token_total'] / 1024:9.1f} KiB (all GPUs)")
        print(f"  KV capacity    {r['kv_capacity_tokens']:9d} tokens")
        print(f"  max sequences  {r['max_concurrent_sequences']:9d} at {r['tokens_per_sequence']} tokens each")
        if r["target_concurrency"] is not None:
            print(f"  target {r['target_concurrency']} concurrent: {'FITS' if r['fits'] else 'DOES NOT FIT'}")
        elif not r["fits"]:
            print("  DOES NOT FIT: weights + overhead leave no room for one full sequence")
        d = r["decode"]
        if d:
            print(f"  decode bound   single stream <= {d['single_stream_tps_upper']:.1f} tok/s; batch {d['batch']}: "
                  f"<= {d['aggregate_tps_upper']:.0f} tok/s total, <= {d['per_sequence_tps_upper']:.1f} tok/s each")
        for note in r["notes"]:
            print(f"note: {note}")
        print(f"note: {DISCLAIMER}")
    return 0 if result["fits"] else 1


if __name__ == "__main__":
    sys.exit(main())
