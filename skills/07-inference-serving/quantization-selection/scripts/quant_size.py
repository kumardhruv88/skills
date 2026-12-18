#!/usr/bin/env python3
"""Estimate model file / weight memory per quantisation type, and which types fit in a memory budget.

Standard library only, Python 3.10+, no network, no GPU needed.

Model size comes from a Hugging Face config.json (--config; parameters counted exactly for Llama/Mistral/
Qwen-style gated-MLP models and GPT-2-style models, same method as the vram-estimation skill) or from a
parameter count (--params-b).

Bits per weight (bpw) come from two kinds of source, and every row says which:

  exact    llama.cpp block layouts (ggml/src/ggml-common.h): bytes per block / weights per block.
           e.g. Q8_0 = 34 B / 32 = 8.5 bpw, Q4_K = 144 B / 256 = 4.5 bpw, Q6_K = 210 B / 256 = 6.5625 bpw.
           F16/BF16 = 16. These are exact for a tensor stored in that block type.
  approx   llama-quantize presets (Q4_K_M, Q3_K_S, IQ3_M, ...) mix block types per tensor and keep some
           tensors (output, some attention/FFN tensors) at higher precision. Their bpw is derived from the
           file sizes llama.cpp publishes for Llama-3-8B (tools/perplexity/README.md scoreboard, GiB) divided
           by its 8,030,261,248 parameters. Other models differ by a few percent (vocabulary share, recipe).
           Hugging Face formats (AWQ/GPTQ int4 g128, bitsandbytes NF4/int8, FP8, MXFP4, NVFP4) quantise linear
           layers only; embeddings, norms and the LM head are counted at 16 bits when --config is given.

--fit-gib adds a KV-cache allowance (needs --config: 2 x layers x kv_heads x head_dim x ctx x parallel x
bytes) plus fixed overhead, and lists which types fit. The KV formula assumes full attention in every layer:
an upper bound for sliding-window or hybrid models.

Exit codes: 0 ok (with --fit-gib: at least one type fits), 1 nothing fits, 2 usage or input error.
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
MAX_PARAMS_B = 100_000.0           # 100 T parameters: anything larger is a typo
MAX_CTX = 100_000_000
MAX_PARALLEL = 100_000
LLAMA3_8B_PARAMS = 8_030_261_248  # reference model of the llama.cpp scoreboard

# llama.cpp block layouts: (bytes per block, weights per block). Source: ggml/src/ggml-common.h static_asserts.
GGUF_BLOCKS = {
    "F32": (4, 1), "F16": (2, 1), "BF16": (2, 1),
    "Q8_0": (34, 32),            # fp16 scale + 32 x int8
    "Q6_K": (210, 256),          # 128 B low bits + 64 B high bits + 16 B scales + fp16 d
    "Q5_K": (176, 256),          # 2 x fp16 + 12 B scales + 128 B + 32 B high bits
    "Q5_1": (24, 32), "Q5_0": (22, 32),
    "Q4_K": (144, 256),          # 2 x fp16 + 12 B scales + 128 B
    "Q4_1": (20, 32), "Q4_0": (18, 32),
    "IQ4_NL": (18, 32), "IQ4_XS": (136, 256),
    "MXFP4": (17, 32),           # E8M0 scale + 32 x 4-bit
    "NVFP4": (36, 64),           # 4 x FP8 sub-block scales + 64 x 4-bit
    "Q3_K": (110, 256), "IQ3_S": (110, 256), "IQ3_XXS": (98, 256),
    "Q2_K": (84, 256), "IQ2_S": (82, 256), "IQ2_XS": (74, 256), "IQ2_XXS": (66, 256),
    "IQ1_M": (56, 256), "IQ1_S": (50, 256),
    "TQ2_0": (66, 256), "TQ1_0": (54, 256),
}

# llama-quantize presets: (file size in GiB for Llama-3-8B from the llama.cpp perplexity scoreboard,
# dominant block type). Effective bpw = GiB x 2^30 x 8 / LLAMA3_8B_PARAMS.
GGUF_PRESETS = {
    "Q8_0": (7.96, "Q8_0"), "Q6_K": (6.14, "Q6_K"),
    "Q5_K_M": (5.33, "Q5_K"), "Q5_K_S": (5.21, "Q5_K"), "Q5_1": (5.65, "Q5_1"), "Q5_0": (5.21, "Q5_0"),
    "Q4_K_M": (4.58, "Q4_K"), "Q4_K_S": (4.37, "Q4_K"), "Q4_1": (4.78, "Q4_1"), "Q4_0": (4.34, "Q4_0"),
    "IQ4_NL": (4.35, "IQ4_NL"), "IQ4_XS": (4.14, "IQ4_XS"),
    "Q3_K_L": (4.03, "Q3_K"), "Q3_K_M": (3.74, "Q3_K"), "Q3_K_S": (3.41, "Q3_K"),
    "IQ3_M": (3.53, "IQ3_S"), "IQ3_S": (3.42, "IQ3_S"), "IQ3_XS": (3.28, "IQ3_S"), "IQ3_XXS": (3.05, "IQ3_XXS"),
    "Q2_K": (2.96, "Q2_K"), "Q2_K_S": (2.96, "Q2_K"),
    "IQ2_M": (2.74, "IQ2_S"), "IQ2_S": (2.56, "IQ2_S"), "IQ2_XS": (2.43, "IQ2_XS"), "IQ2_XXS": (2.24, "IQ2_XXS"),
    "IQ1_M": (2.01, "IQ1_M"), "IQ1_S": (1.88, "IQ1_S"),
}

# Hugging Face / GPU formats: bpw of quantised linear layers, and how the number is known.
HF_FORMATS = {
    "FP16": (16.0, "exact", "fp16/bf16 safetensors"),
    "FP8": (8.0, "approx", "FP8 E4M3 weights; per-tensor/per-channel scales ignored"),
    "INT8": (8.0, "approx", "bitsandbytes LLM.int8 / W8A16; per-row scales ignored"),
    "AWQ-INT4-G128": (4.0 + 16 / 128 + 4 / 128, "approx", "4-bit weights + fp16 scale + 4-bit zero per 128"),
    "GPTQ-INT4-G128": (4.0 + 16 / 128 + 4 / 128, "approx", "4-bit weights + fp16 scale + 4-bit zero per 128"),
    "NF4": (4.127, "approx", "bitsandbytes NF4 with double quantisation (QLoRA paper)"),
    "MXFP4-HF": (8 * 17 / 32, "exact", "OCP MX: 32 x FP4 + one E8M0 scale = 4.25 bpw"),
    "NVFP4-HF": (4.5, "approx", "16 x FP4 + one FP8 scale = 4.5 bpw; per-tensor fp32 scale ignored"),
}

# KV cache element sizes in bytes (llama.cpp/Ollama -ctk/-ctv and OLLAMA_KV_CACHE_TYPE; fp8 for vLLM/SGLang).
KV_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "fp8": 1.0, "q8_0": 34 / 32, "q5_1": 24 / 32,
            "q5_0": 22 / 32, "q4_1": 20 / 32, "q4_0": 18 / 32}

# llama-quantize accepts these short names as aliases for the _M presets.
PRESET_ALIASES = {"Q3_K": "Q3_K_M", "Q4_K": "Q4_K_M", "Q5_K": "Q5_K_M"}
DEFAULT_TYPES = ["F16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "IQ4_XS", "Q3_K_M", "IQ3_XXS", "Q2_K", "IQ2_XXS",
                 "FP8", "AWQ-INT4-G128", "NF4"]
GATED_MODEL_TYPES = {"llama", "mistral", "mixtral", "qwen2", "qwen2_moe", "qwen3", "qwen3_moe", "gemma", "gemma2",
                     "gemma3_text", "phi3", "olmo", "olmo2", "granite", "cohere", "stablelm", "smollm3"}


class InputError(ValueError):
    pass


def block_bpw(name: str) -> float:
    nbytes, n = GGUF_BLOCKS[name]
    return 8.0 * nbytes / n


def preset_bpw(name: str) -> float:
    gib, _ = GGUF_PRESETS[name]
    return gib * GIB * 8.0 / LLAMA3_8B_PARAMS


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

    def kv_elements_per_token(self) -> int:
        return 2 * self.layers * self.kv_heads * self.head_dim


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
    if isinstance(cfg.get("text_config"), dict):  # multimodal wrappers: language model part only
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


def resolve_type(raw: str) -> tuple[str, str]:
    """Return (canonical name, family) for a user-supplied type name."""
    name = raw.strip().upper().replace("_HF", "-HF")
    name = PRESET_ALIASES.get(name, name)
    if name in ("BF16", "F16"):
        return name, "gguf-exact"
    if name in GGUF_PRESETS:
        return name, "gguf-preset"
    if name in HF_FORMATS:
        return name, "hf"
    if name.startswith("BLOCK:") and name[6:] in GGUF_BLOCKS:
        return name[6:], "gguf-block"
    raise InputError(f"unknown quantisation type {raw!r}; see --list-types")


def weight_row(name: str, family: str, params: int, arch: Arch | None, notes: set) -> dict:
    if family == "gguf-exact":
        bpw, kind, src = 16.0, "exact", "16-bit GGUF (norms are f32: negligible)"
        weight_bytes = params * bpw / 8
    elif family == "gguf-preset":
        bpw, kind = preset_bpw(name), "approx"
        dominant = GGUF_PRESETS[name][1]
        src = (f"llama-quantize preset; Llama-3-8B file size {GGUF_PRESETS[name][0]:.2f} GiB; "
               f"main block {dominant} = {block_bpw(dominant):g} bpw")
        weight_bytes = params * bpw / 8
    elif family == "gguf-block":
        bpw, kind = block_bpw(name), "exact"
        src = f"every weight stored as {name} ({GGUF_BLOCKS[name][0]} B per {GGUF_BLOCKS[name][1]})"
        weight_bytes = params * bpw / 8
    else:
        bpw, kind, src = HF_FORMATS[name]
        if arch is not None and name != "FP16":
            weight_bytes = arch.linear_params() * bpw / 8 + arch.other_params() * 2.0
            bpw = weight_bytes * 8 / params
        else:
            weight_bytes = params * bpw / 8
            if name != "FP16":
                notes.add("without --config, HF formats count every parameter as quantised (a lower bound): "
                          "embeddings and the LM head normally stay 16-bit")
    return {"type": name, "family": family, "bpw": bpw, "bpw_kind": kind, "source": src,
            "weights_gib": weight_bytes / GIB}


def check_finite_positive(name: str, value: float, upper: float | None = None) -> None:
    if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        raise InputError(f"--{name} must be a finite positive number")
    if upper is not None and value > upper:
        raise InputError(f"--{name} must be at most {upper:g}")


def list_types() -> str:
    lines = ["GGUF block types (exact bpw from ggml-common.h block layouts; select with block:NAME):"]
    for name in GGUF_BLOCKS:
        b, n = GGUF_BLOCKS[name]
        lines.append(f"  {name:10} {block_bpw(name):8.4f} bpw  ({b} bytes per {n} weights)")
    lines.append("llama-quantize presets (approximate whole-file bpw, from Llama-3-8B file sizes):")
    for name in GGUF_PRESETS:
        lines.append(f"  {name:10} {preset_bpw(name):8.4f} bpw  (main block {GGUF_PRESETS[name][1]})")
    lines.append("Hugging Face / GPU formats (bpw of quantised linear layers):")
    for name, (bpw, kind, src) in HF_FORMATS.items():
        lines.append(f"  {name:15} {bpw:7.4f} bpw  {kind:6} {src}")
    lines.append("KV cache types: " + ", ".join(KV_BYTES))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = p.add_mutually_exclusive_group()
    src.add_argument("--config", help="Hugging Face config.json (exact parameter count, KV cache shape)")
    src.add_argument("--params-b", type=float, help="parameter count in billions")
    p.add_argument("--types", help=f"comma-separated types (default: {','.join(DEFAULT_TYPES)}); 'all' for every "
                                   "preset and format; block:Q4_K for a pure block type")
    p.add_argument("--fit-gib", type=float, help="memory budget in GiB (VRAM, unified memory or RAM)")
    p.add_argument("--ctx", type=int, default=4096, help="context tokens per sequence for the KV allowance")
    p.add_argument("--parallel", type=int, default=1, help="concurrent sequences (llama.cpp -np / OLLAMA_NUM_PARALLEL)")
    p.add_argument("--kv-type", choices=list(KV_BYTES), default="f16", help="KV cache element type")
    p.add_argument("--kv-gib", type=float, help="KV allowance in GiB when no --config is available")
    p.add_argument("--overhead-gib", type=float, default=1.0, help="compute buffers, runtime (default 1.0)")
    p.add_argument("--list-types", action="store_true", help="print every known type with its bpw and exit")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if args.list_types:
        print(list_types())
        return 0
    try:
        if args.config is None and args.params_b is None:
            raise InputError("give --config or --params-b")
        if args.params_b is not None:
            check_finite_positive("params-b", args.params_b, MAX_PARAMS_B)
        if args.fit_gib is not None:
            check_finite_positive("fit-gib", args.fit_gib, 1e7)
        if args.kv_gib is not None and (not math.isfinite(args.kv_gib) or args.kv_gib < 0):
            raise InputError("--kv-gib must be a finite non-negative number")
        if not math.isfinite(args.overhead_gib) or args.overhead_gib < 0:
            raise InputError("--overhead-gib must be a finite non-negative number")
        if not 0 < args.ctx <= MAX_CTX:
            raise InputError(f"--ctx must be between 1 and {MAX_CTX}")
        if not 0 < args.parallel <= MAX_PARALLEL:
            raise InputError(f"--parallel must be between 1 and {MAX_PARALLEL}")
        arch = None
        if args.config:
            path = Path(args.config)
            try:
                if path.stat().st_size > MAX_CONFIG_BYTES:
                    raise InputError(f"config {args.config} is larger than {MAX_CONFIG_BYTES} bytes")
                cfg = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise InputError(f"cannot read config {args.config}: {exc}") from None
            arch = arch_from_config(cfg)
            params = arch.total_params()
        else:
            params = int(round(args.params_b * 1e9))
        if args.types is None:
            names = DEFAULT_TYPES
        elif args.types.strip().lower() == "all":
            names = ["F16"] + list(GGUF_PRESETS) + [n for n in HF_FORMATS if n != "FP16"]
        else:
            names = [t for t in args.types.split(",") if t.strip()]
            if not names:
                raise InputError("--types is empty")
            if len(names) > 200:
                raise InputError("--types lists too many entries")
        resolved = []
        for raw in names:
            r = resolve_type(raw)
            if r not in resolved:
                resolved.append(r)

        notes: set = set()
        kv_gib = None
        if args.fit_gib is not None:
            if args.kv_gib is not None:
                kv_gib = args.kv_gib
            elif arch is not None:
                kv_gib = (arch.kv_elements_per_token() * args.ctx * args.parallel * KV_BYTES[args.kv_type]) / GIB
                notes.add("KV allowance assumes full attention in every layer; sliding-window and hybrid models "
                          "need less")
            else:
                raise InputError("--fit-gib needs --config (to size the KV cache) or an explicit --kv-gib")
        rows = [weight_row(n, fam, params, arch, notes) for n, fam in resolved]
        for row in rows:
            if kv_gib is not None:
                row["kv_gib"] = kv_gib
                row["total_gib"] = row["weights_gib"] + kv_gib + args.overhead_gib
                row["fits"] = row["total_gib"] <= args.fit_gib
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    any_fit = None if args.fit_gib is None else any(r["fits"] for r in rows)
    result = {"params": params, "source": "config" if arch else "params-b", "fit_gib": args.fit_gib,
              "ctx": args.ctx, "parallel": args.parallel, "kv_type": args.kv_type, "kv_gib": kv_gib,
              "overhead_gib": args.overhead_gib if args.fit_gib is not None else None,
              "rows": rows, "any_fits": any_fit, "notes": sorted(notes),
              "disclaimer": "estimates: confirm with the real file size and a load at full context"}
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"model: {params / 1e9:.3f} B params ({result['source']})")
        head = f"  {'type':15} {'bpw':>7} {'kind':6} {'weights GiB':>11}"
        if kv_gib is not None:
            head += f" {'total GiB':>10}  fit"
        print(head)
        for r in rows:
            line = f"  {r['type']:15} {r['bpw']:7.3f} {r['bpw_kind']:6} {r['weights_gib']:11.2f}"
            if kv_gib is not None:
                line += f" {r['total_gib']:10.2f}  {'yes' if r['fits'] else 'no'}"
            print(line)
        if kv_gib is not None:
            print(f"allowance: KV {kv_gib:.2f} GiB ({args.kv_type}, ctx {args.ctx} x {args.parallel}) + overhead "
                  f"{args.overhead_gib:g} GiB; budget {args.fit_gib:g} GiB")
            print("fits: " + (", ".join(r["type"] for r in rows if r["fits"]) or "none"))
        for note in sorted(notes):
            print(f"note: {note}")
        print("note: approx rows are estimates; check the real file size and measure quality (KL divergence)")
    return 1 if any_fit is False else 0


if __name__ == "__main__":
    sys.exit(main())
