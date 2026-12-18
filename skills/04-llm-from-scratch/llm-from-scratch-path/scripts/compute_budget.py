#!/usr/bin/env python3
"""Training compute budget for a small GPT: parameters, FLOPs, Chinchilla-optimal tokens and wall-clock hours.

Standard library only, Python 3.10+, no network, no GPU needed.

Model size: --params (e.g. 124M, 1.3B) or a GPT-2-style shape (--layers, --d-model, --vocab, --context),
which is counted exactly: token + learned position embeddings, per block LayerNorm (weight+bias) x2,
attention qkv and output projection with biases, MLP (d_model -> d_ff -> d_model) with biases, final
LayerNorm, LM head tied to the token embedding unless --untied. --rope drops learned positions.
GPT-2 small (12 layers, 768, vocab 50257, context 1024) = 124,439,808 parameters.

Compute:
  simple      C = 6 * N * D                               (Kaplan et al. 2020: ~6 FLOPs per param per token,
                                                            forward + backward)
  detailed    C = (6 * N_matmul + 12 * L * d_model * T) * D   (attention scores included; the formula
              nanoGPT's estimate_mfu uses, after PaLM Appendix B; N_matmul leaves out embedding lookups
              that are not matrix multiplies)
  Chinchilla  D_opt ~= 20 * N tokens (Hoffmann et al. 2022: scale parameters and tokens equally)
  time        hours = C / (num_gpus * peak_TFLOPS * 1e12 * MFU) / 3600

MFU (model FLOPs utilisation) is the share of the GPU's peak you actually get. Measure it with a short run
(--measured-tokens-per-sec) instead of trusting the default.

Exit codes: 0 ok (or within --budget-hours), 1 over --budget-hours, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys

CHINCHILLA_TOKENS_PER_PARAM = 20.0
SUFFIX = {"": 1.0, "k": 1e3, "m": 1e6, "b": 1e9, "g": 1e9, "t": 1e12}
NUM_RE = re.compile(r"\s*([0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]{1,2})?)\s*([kmbgt]?)\s*", re.I)
MAX_PARAMS = 1e13
MAX_TOKENS = 1e16


class InputError(ValueError):
    pass


def parse_count(s: str, what: str) -> float:
    m = NUM_RE.fullmatch(s or "")
    if not m:
        raise InputError(f"{what} must be a number like 124M, 2.5B, 3e9 (got {s!r})")
    v = float(m.group(1)) * SUFFIX[m.group(2).lower()]
    if not math.isfinite(v) or v <= 0:
        raise InputError(f"{what} must be positive")
    return v


def gpt_params(layers: int, d_model: int, vocab: int, context: int, d_ff: int | None = None,
               tied: bool = True, learned_pos: bool = True) -> dict:
    """Exact parameter count of a GPT-2-style decoder."""
    d, ff = d_model, d_ff or 4 * d_model
    token_emb = vocab * d
    pos_emb = context * d if learned_pos else 0
    attn = 3 * d * d + 3 * d + d * d + d          # qkv + output projection, with biases
    mlp = d * ff + ff + ff * d + d                # up + down, with biases
    norms = 2 * 2 * d                             # two LayerNorms (weight + bias)
    per_layer = attn + mlp + norms
    final_norm = 2 * d
    head = 0 if tied else vocab * d
    total = token_emb + pos_emb + layers * per_layer + final_norm + head
    # parameters that take part in matrix multiplies per token: everything except embedding lookups;
    # the tied token embedding is the LM head, so it stays in
    matmul = total - pos_emb - (0 if tied else token_emb)
    return {"total": total, "token_embedding": token_emb, "position_embedding": pos_emb,
            "per_layer": per_layer, "blocks": layers * per_layer, "lm_head_untied": head,
            "non_embedding": total - token_emb - pos_emb - head, "matmul": matmul}


def budget(n_params: float, tokens: float | None, gpu_tflops: float | None, mfu: float, num_gpus: int,
           shape: dict | None = None, measured_tps: float | None = None) -> dict:
    chin = CHINCHILLA_TOKENS_PER_PARAM * n_params
    d_tokens = tokens if tokens is not None else chin
    flops_simple = 6.0 * n_params * d_tokens
    out = {"params": n_params, "tokens": d_tokens, "tokens_source": "given" if tokens is not None else "chinchilla",
           "chinchilla_tokens": chin, "tokens_per_param": d_tokens / n_params,
           "flops_simple_6ND": flops_simple, "mfu": mfu, "num_gpus": num_gpus, "gpu_peak_tflops": gpu_tflops}
    if shape:
        per_token = 6.0 * shape["params"]["matmul"] + 12.0 * shape["layers"] * shape["d_model"] * shape["context"]
        out["flops_per_token"] = per_token
        out["flops_detailed"] = per_token * d_tokens
    else:
        per_token = 6.0 * n_params
        out["flops_per_token"] = per_token
    flops = out.get("flops_detailed", flops_simple)
    out["flops_used_for_time"] = "detailed" if shape else "simple_6ND"
    if gpu_tflops is not None:
        sustained = num_gpus * gpu_tflops * 1e12 * mfu
        out["expected_tokens_per_sec"] = sustained / per_token
        out["hours"] = flops / sustained / 3600.0
    if measured_tps is not None:
        out["measured_tokens_per_sec"] = measured_tps
        out["hours_at_measured"] = d_tokens / measured_tps / 3600.0
        if gpu_tflops is not None:
            out["measured_mfu"] = measured_tps * per_token / (num_gpus * gpu_tflops * 1e12)
    return out


def _fmt(n: float) -> str:
    for unit, v in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(n) >= v:
            return f"{n / v:.3g}{unit}"
    return f"{n:.3g}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--params", help="parameter count, e.g. 124M or 1.3B (or give the model shape)")
    p.add_argument("--layers", type=int)
    p.add_argument("--d-model", type=int)
    p.add_argument("--vocab", type=int)
    p.add_argument("--context", type=int, help="training sequence length (and learned positions)")
    p.add_argument("--d-ff", type=int, help="MLP hidden size (default 4 x d-model)")
    p.add_argument("--untied", action="store_true", help="separate LM head (default: tied to token embedding)")
    p.add_argument("--rope", action="store_true", help="no learned position embeddings (RoPE)")
    p.add_argument("--tokens", help="training tokens, e.g. 2.5B (default: Chinchilla-optimal 20 x params)")
    p.add_argument("--gpu-tflops", type=float, help="peak dense TFLOPS per GPU at your precision "
                   "(datasheet; e.g. T4 FP16 tensor = 65)")
    p.add_argument("--mfu", type=float, default=0.3, help="assumed model FLOPs utilisation, 0-1 (default 0.3)")
    p.add_argument("--num-gpus", type=int, default=1)
    p.add_argument("--measured-tokens-per-sec", type=float, help="from a short real run: gives real MFU/hours")
    p.add_argument("--budget-hours", type=float, help="exit 1 if the estimate is longer than this")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        shape_args = [args.layers, args.d_model, args.vocab, args.context]
        shape = None
        if any(v is not None for v in shape_args):
            if args.params is not None:
                raise InputError("give --params or the model shape, not both")
            if any(v is None for v in shape_args):
                raise InputError("a model shape needs --layers, --d-model, --vocab and --context")
            for name in ("layers", "d_model", "vocab", "context", "d_ff"):
                v = getattr(args, name)
                if v is not None and not 0 < v <= 10_000_000:
                    raise InputError(f"--{name.replace('_', '-')} must be a positive integer (max 10,000,000)")
            counts = gpt_params(args.layers, args.d_model, args.vocab, args.context, args.d_ff,
                                tied=not args.untied, learned_pos=not args.rope)
            shape = {"layers": args.layers, "d_model": args.d_model, "vocab": args.vocab,
                     "context": args.context, "params": counts}
            n_params = float(counts["total"])
        elif args.params is not None:
            if args.untied or args.rope or args.d_ff is not None:
                raise InputError("--untied, --rope and --d-ff need the model shape")
            n_params = parse_count(args.params, "--params")
        else:
            raise InputError("give --params or the model shape (--layers --d-model --vocab --context)")
        if n_params > MAX_PARAMS:
            raise InputError("parameter count above 1e13; check the units")
        tokens = parse_count(args.tokens, "--tokens") if args.tokens is not None else None
        if tokens is not None and tokens > MAX_TOKENS:
            raise InputError("token count above 1e16; check the units")
        if args.gpu_tflops is not None and not (math.isfinite(args.gpu_tflops) and 0 < args.gpu_tflops <= 1e5):
            raise InputError("--gpu-tflops must be a positive number of TFLOPS")
        if not (math.isfinite(args.mfu) and 0 < args.mfu <= 1):
            raise InputError("--mfu must be in (0, 1]; 0.3 means 30%")
        if args.num_gpus <= 0 or args.num_gpus > 100_000:
            raise InputError("--num-gpus must be positive")
        for name in ("measured_tokens_per_sec", "budget_hours"):
            v = getattr(args, name)
            if v is not None and not (math.isfinite(v) and v > 0):
                raise InputError(f"--{name.replace('_', '-')} must be positive")
        res = budget(n_params, tokens, args.gpu_tflops, args.mfu, args.num_gpus, shape,
                     args.measured_tokens_per_sec)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if shape:
        res["param_breakdown"] = shape["params"]
    hours = res.get("hours_at_measured", res.get("hours"))
    over = args.budget_hours is not None and hours is not None and hours > args.budget_hours
    if args.budget_hours is not None:
        res["budget_hours"] = args.budget_hours
        res["within_budget"] = None if hours is None else not over
        if hours is not None and over:
            res["tokens_within_budget"] = res["tokens"] * args.budget_hours / hours
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"params: {res['params']:,.0f} ({_fmt(res['params'])})")
        if shape:
            b = shape["params"]
            print(f"  embeddings {b['token_embedding'] + b['position_embedding']:,}  blocks {b['blocks']:,}  "
                  f"untied head {b['lm_head_untied']:,}  non-embedding {b['non_embedding']:,}")
        print(f"tokens: {_fmt(res['tokens'])} ({res['tokens_source']}; {res['tokens_per_param']:.1f} per param; "
              f"Chinchilla-optimal {_fmt(res['chinchilla_tokens'])})")
        print(f"training FLOPs: 6ND = {res['flops_simple_6ND']:.3e}"
              + (f", with attention = {res['flops_detailed']:.3e}" if shape else ""))
        if "hours" in res:
            print(f"at {args.num_gpus} x {args.gpu_tflops:g} TFLOPS x MFU {args.mfu:g}: "
                  f"{res['expected_tokens_per_sec']:,.0f} tokens/s -> {res['hours']:.1f} h "
                  f"({res['hours'] / 24:.1f} days)")
        else:
            print("add --gpu-tflops (peak at your precision) to get hours")
        if "hours_at_measured" in res:
            line = f"at measured {res['measured_tokens_per_sec']:,.0f} tokens/s: {res['hours_at_measured']:.1f} h"
            if "measured_mfu" in res:
                line += f" (measured MFU {res['measured_mfu']:.2f})"
            print(line)
        if args.budget_hours is not None and hours is not None:
            if over:
                print(f"OVER BUDGET: {hours:.1f} h > {args.budget_hours:g} h; fits about "
                      f"{_fmt(res['tokens_within_budget'])} tokens, or use a smaller model")
            else:
                print(f"within budget: {hours:.1f} h <= {args.budget_hours:g} h")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
