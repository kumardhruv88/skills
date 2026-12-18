#!/usr/bin/env python3
"""Exact parameter count for the Llama-style decoder in assets/model.py (no biases, RMSNorm, SwiGLU, RoPE).

    total = V*d                                   token embedding
          + L * ( d*H*hd + 2*d*Hkv*hd + H*hd*d     attention: wq, wk, wv, wo
                  + 3*d*f                          SwiGLU: w1, w3, w2
                  + 2*d )                          two RMSNorm weights
          + d                                     final RMSNorm
          + (0 if tied else V*d)                  LM head
  with hd = d / H, and f = ffn_hidden (default: 2/3 * 4d rounded up to a multiple of multiple_of).
RoPE has no parameters.

Usage:
  param_count.py --vocab-size 32000 --dim 288 --n-layers 6 --n-heads 6
  param_count.py --config cfg.json        # keys of model.ModelConfig, or a Hugging Face Llama config.json
  param_count.py ... --expect 15191712    # exit 1 if the count differs (compare with model.num_params())
Exit codes: 0 ok, 1 --expect mismatch, 2 usage or input error. --json for machine output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HF_KEYS = {"hidden_size": "dim", "num_hidden_layers": "n_layers", "num_attention_heads": "n_heads",
           "num_key_value_heads": "n_kv_heads", "intermediate_size": "ffn_hidden",
           "tie_word_embeddings": "tie_embeddings"}
FIELDS = ("vocab_size", "dim", "n_layers", "n_heads", "n_kv_heads", "ffn_hidden", "multiple_of", "tie_embeddings")


def default_ffn_hidden(dim: int, multiple_of: int = 32) -> int:
    hidden = int(2 * (4 * dim) / 3)
    return multiple_of * ((hidden + multiple_of - 1) // multiple_of)


def normalise(cfg: dict) -> dict:
    """Validate and fill defaults exactly like model.ModelConfig.__post_init__."""
    if cfg.get("attention_bias") or cfg.get("mlp_bias"):
        raise ValueError("config has attention/MLP biases; model.py's architecture has none")
    if cfg.get("head_dim") is not None and cfg.get("hidden_size") and cfg.get("num_attention_heads"):
        if cfg["head_dim"] != cfg["hidden_size"] // cfg["num_attention_heads"]:
            raise ValueError("head_dim != hidden_size / num_attention_heads is not supported by model.py")
    out = {}
    for key, value in cfg.items():
        name = HF_KEYS.get(key, key)
        if name in FIELDS:
            out[name] = value
    for name in ("vocab_size", "dim", "n_layers", "n_heads"):
        if name not in out:
            raise ValueError(f"missing {name}")
    out.setdefault("n_kv_heads", None)
    out.setdefault("ffn_hidden", None)
    out.setdefault("multiple_of", 32)
    out.setdefault("tie_embeddings", True)
    for name in ("vocab_size", "dim", "n_layers", "n_heads", "n_kv_heads", "ffn_hidden", "multiple_of"):
        v = out[name]
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f"{name} must be a positive integer")
    if not isinstance(out["tie_embeddings"], bool):
        raise ValueError("tie_embeddings must be true or false")
    if out["n_kv_heads"] is None:
        out["n_kv_heads"] = out["n_heads"]
    if out["ffn_hidden"] is None:
        out["ffn_hidden"] = default_ffn_hidden(out["dim"], out["multiple_of"])
    if out["dim"] % out["n_heads"]:
        raise ValueError("dim must be divisible by n_heads")
    if out["n_heads"] % out["n_kv_heads"]:
        raise ValueError("n_heads must be divisible by n_kv_heads")
    if (out["dim"] // out["n_heads"]) % 2:
        raise ValueError("head_dim must be even for RoPE")
    return out


def count(cfg: dict) -> dict:
    c = normalise(cfg)
    d, h, hkv, f, v = c["dim"], c["n_heads"], c["n_kv_heads"], c["ffn_hidden"], c["vocab_size"]
    hd = d // h
    attn = d * h * hd + 2 * d * hkv * hd + h * hd * d
    mlp = 3 * d * f
    norms = 2 * d
    per_layer = attn + mlp + norms
    embed = v * d
    head = 0 if c["tie_embeddings"] else v * d
    total = embed + c["n_layers"] * per_layer + d + head
    return {"config": c, "head_dim": hd, "embedding": embed, "lm_head": head,
            "per_layer": {"attention": attn, "mlp": mlp, "norms": norms, "total": per_layer},
            "layers_total": c["n_layers"] * per_layer, "final_norm": d, "total": total,
            "non_embedding": total - embed - head,
            "weights_mib": {"fp32": total * 4 / 2 ** 20, "bf16": total * 2 / 2 ** 20}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", help="JSON file with ModelConfig keys or a Hugging Face Llama config")
    parser.add_argument("--vocab-size", type=int)
    parser.add_argument("--dim", type=int)
    parser.add_argument("--n-layers", type=int)
    parser.add_argument("--n-heads", type=int)
    parser.add_argument("--n-kv-heads", type=int)
    parser.add_argument("--ffn-hidden", type=int)
    parser.add_argument("--multiple-of", type=int)
    parser.add_argument("--untied", action="store_true", help="separate LM head (tie_embeddings=False)")
    parser.add_argument("--expect", type=int, help="exit 1 unless the total equals this number")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        cfg: dict = {}
        if args.config:
            try:
                cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"cannot read {args.config}: {exc}") from None
            if not isinstance(cfg, dict):
                raise ValueError("config must be a JSON object")
        for name in ("vocab_size", "dim", "n_layers", "n_heads", "n_kv_heads", "ffn_hidden", "multiple_of"):
            value = getattr(args, name)
            if value is not None:
                cfg[name] = value
        if args.untied:
            cfg["tie_embeddings"] = False
        result = count(cfg)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    ok = args.expect is None or args.expect == result["total"]
    if args.expect is not None:
        result["expected"] = args.expect
        result["match"] = ok
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        c, pl = result["config"], result["per_layer"]
        print(f"config: V={c['vocab_size']} d={c['dim']} L={c['n_layers']} H={c['n_heads']} "
              f"Hkv={c['n_kv_heads']} head_dim={result['head_dim']} ffn={c['ffn_hidden']} "
              f"tied={c['tie_embeddings']}")
        print(f"  embedding      {result['embedding']:>15,}")
        print(f"  per layer      {pl['total']:>15,}  (attention {pl['attention']:,}, mlp {pl['mlp']:,}, "
              f"norms {pl['norms']:,})")
        print(f"  all layers     {result['layers_total']:>15,}")
        print(f"  final norm     {result['final_norm']:>15,}")
        print(f"  lm head        {result['lm_head']:>15,}" + ("  (tied: shares the embedding)" if not
                                                                result['lm_head'] else ""))
        print(f"  total          {result['total']:>15,}  ({result['total'] / 1e6:.2f}M; "
              f"non-embedding {result['non_embedding']:,})")
        print(f"  weights        {result['weights_mib']['fp32']:.1f} MiB fp32, "
              f"{result['weights_mib']['bf16']:.1f} MiB bf16")
        if args.expect is not None:
            print(("MATCH" if ok else "MISMATCH") + f": expected {args.expect:,}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
