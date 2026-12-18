#!/usr/bin/env python3
"""Estimate GPU memory for LLM inference, full fine-tuning, LoRA and QLoRA, per GPU.

Standard library only, Python 3.10+, no network, no GPU needed.

Model size comes from a Hugging Face config.json (--config; Llama/Mistral/Qwen-style gated-MLP models and
GPT-2-style models) or from a parameter count (--params-b, less precise). The estimate is a sum of parts:

  weights       params x bytes per param (quantised modes: linear layers quantised, embeddings/norms in 16-bit)
  gradients     trainable params x gradient bytes
  optimizer     trainable params x optimizer bytes (AdamW fp32 states = 8 B; 8-bit AdamW = 2 B; SGD = 4 B)
                plus fp32 master weights in mixed precision (4 B)          -> the ZeRO paper's 16 B/param
  activations   training: Korthikanti et al. (2022) per-layer estimate, or layer inputs only with
                gradient checkpointing; inference: one layer's working set
  logits        training: fp32 logits and their gradient for every position
  kv cache      inference: 2 x layers x kv_heads x head_dim x tokens x batch x bytes
  overhead      CUDA context and allocator (default 1 GiB) + a fragmentation margin (default 10%)

ZeRO/FSDP sharding over N GPUs divides optimizer state (stage 1), + gradients (stage 2), + weights (stage 3).
It is an estimate: real usage varies with kernels, framework and allocator. Validate with a short real run.

Exit codes: 0 fits (or no --gpu-gib given), 1 does not fit, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

GIB = 1024 ** 3
WEIGHT_BYTES = {"fp32": 4.0, "bf16": 2.0, "fp16": 2.0, "int8": 1.0, "nf4": 4.127 / 8}  # nf4 incl. double quant
KV_BYTES = {"fp32": 4.0, "bf16": 2.0, "fp16": 2.0, "fp8": 1.0, "int8": 1.0}
OPTIMIZER_BYTES = {"adamw": 8.0, "adamw-8bit": 2.0, "sgd": 4.0}
GATED_MODEL_TYPES = {"llama", "mistral", "mixtral", "qwen2", "qwen2_moe", "qwen3", "qwen3_moe", "gemma", "gemma2",
                     "gemma3_text", "phi3", "olmo", "olmo2", "granite", "cohere", "stablelm", "smollm3"}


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
    positions: int = 0      # learned position embeddings (GPT-2)
    biases: bool = False

    # parameter counts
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
        norm = 2 * self.hidden if self.biases else self.hidden   # LayerNorm has a bias, RMSNorm does not
        emb = self.vocab * self.hidden + self.positions * self.hidden
        head = 0 if self.tied else self.vocab * self.hidden
        return emb + head + self.layers * 2 * norm + norm

    def total_params(self) -> int:
        return self.linear_params() + self.other_params()

    def lora_params(self, rank: int, targets: str) -> int:
        h, qd, kvd = self.hidden, self.heads * self.head_dim, self.kv_heads * self.head_dim
        per_layer = rank * ((h + qd) + 2 * (h + kvd) + (qd + h))
        if targets == "all-linear":
            mats = 3 if self.gated else 2
            per_layer += self.experts * mats * rank * (h + self.intermediate)
        return self.layers * per_layer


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


def arch_from_config(cfg: dict, mlp: str | None) -> Arch:
    if not isinstance(cfg, dict):
        raise InputError("config must be a JSON object")
    if isinstance(cfg.get("text_config"), dict):  # multimodal wrappers: use the language model part
        cfg = cfg["text_config"]
    if "n_embd" in cfg:  # GPT-2 family
        hidden = _pos_int(cfg, "n_embd")
        heads = _pos_int(cfg, "n_head")
        return Arch(hidden=hidden, layers=_pos_int(cfg, "n_layer"), heads=heads, kv_heads=heads,
                    head_dim=hidden // heads, intermediate=_pos_int(cfg, "n_inner", default=4 * hidden),
                    vocab=_pos_int(cfg, "vocab_size"), gated=(mlp == "gated"),
                    tied=cfg.get("tie_word_embeddings", True) is not False,
                    positions=_pos_int(cfg, "n_positions", "n_ctx", default=1024), biases=True)
    hidden = _pos_int(cfg, "hidden_size")
    heads = _pos_int(cfg, "num_attention_heads")
    if hidden % heads and "head_dim" not in cfg:
        raise InputError("hidden_size is not divisible by num_attention_heads; set head_dim")
    if mlp:
        gated = mlp == "gated"
    else:  # Llama-family models use a gated (SwiGLU) MLP with SiLU
        gated = cfg.get("model_type") in GATED_MODEL_TYPES or cfg.get("hidden_act") == "silu"
    experts = _pos_int(cfg, "num_local_experts", "num_experts", default=1)
    if experts > 1:  # MoE: every expert is held in memory; shared experts are not counted
        intermediate = _pos_int(cfg, "moe_intermediate_size", "intermediate_size")
    else:
        intermediate = _pos_int(cfg, "intermediate_size")
    # Small attention biases (e.g. Qwen2 q/k/v) are ignored: well under 1% of parameters.
    return Arch(hidden=hidden, layers=_pos_int(cfg, "num_hidden_layers"), heads=heads,
                kv_heads=_pos_int(cfg, "num_key_value_heads", default=heads),
                head_dim=_pos_int(cfg, "head_dim", default=hidden // heads),
                intermediate=intermediate, vocab=_pos_int(cfg, "vocab_size"), gated=gated,
                tied=cfg.get("tie_word_embeddings", False) is True, experts=experts)


def estimate(args, arch: Arch | None) -> dict:
    mode = args.mode
    parts: dict[str, float] = {}
    notes: list[str] = []
    if arch:
        total = arch.total_params()
        linear, other = arch.linear_params(), arch.other_params()
    else:
        total = int(args.params_b * 1e9)
        linear, other = total, 0
        notes.append("no config: all parameters treated alike; activations and KV cache need --config")

    # weights
    if mode == "qlora":
        wq = "nf4"
    elif mode == "lora":
        wq = args.weights
    elif mode == "full":
        wq = {"mixed": "bf16", "bf16": "bf16", "fp32": "fp32"}[args.train_precision]
    else:
        wq = args.weights
    if wq in ("nf4", "int8"):
        weight_bytes = linear * WEIGHT_BYTES[wq] + other * 2.0
        if not arch:
            notes.append(f"{wq}: embeddings/head normally stay 16-bit; without --config they are counted as {wq}")
    else:
        weight_bytes = total * WEIGHT_BYTES[wq]
    parts["weights"] = weight_bytes

    # trainable state
    if mode == "full":
        trainable = total
        grad_b = {"mixed": 2.0, "bf16": 2.0, "fp32": 4.0}[args.train_precision]
        master_b = 4.0 if args.train_precision == "mixed" else 0.0
        parts["gradients"] = trainable * grad_b
        parts["optimizer"] = trainable * (OPTIMIZER_BYTES[args.optimizer] + master_b)
    elif mode in ("lora", "qlora"):
        if arch:
            trainable = arch.lora_params(args.lora_rank, args.lora_targets)
        elif args.trainable_params is not None:
            trainable = args.trainable_params
        else:
            raise InputError("LoRA without --config needs --trainable-params")
        parts["adapters"] = trainable * 4.0                      # adapters kept in fp32
        parts["gradients"] = trainable * 4.0
        parts["optimizer"] = trainable * OPTIMIZER_BYTES[args.optimizer]
    else:
        trainable = 0

    # sharding (per GPU)
    n, stage = args.num_gpus, args.zero_stage
    if stage and n > 1 and mode != "inference":
        parts["optimizer"] /= n
        if stage >= 2:
            parts["gradients"] /= n
        if stage >= 3:
            parts["weights"] /= n
            if "adapters" in parts:
                parts["adapters"] /= n
    elif mode == "inference" and n > 1 and args.tensor_parallel:
        parts["weights"] /= n

    s, b = args.seq_len, args.batch_size
    if arch:
        h, L, a = arch.hidden, arch.layers, arch.heads
        act_b = 2.0  # 16-bit activations
        if mode == "inference":
            kv = 2 * L * arch.kv_heads * arch.head_dim * s * b * KV_BYTES[args.kv_dtype]
            if n > 1 and args.tensor_parallel:
                kv /= n
            parts["kv_cache"] = kv
            parts["activations"] = s * b * (4 * h + 2 * arch.intermediate) * act_b
            parts["logits"] = b * arch.vocab * 4.0
        else:
            attn_term = 0.0 if args.flash_attention else 5.0 * a * s / h
            full_layer = s * b * h * (34.0 + attn_term)            # bytes, 16-bit activations
            if args.gradient_checkpointing:
                parts["activations"] = L * s * b * h * act_b + full_layer
            else:
                parts["activations"] = L * full_layer
            parts["logits"] = 2 * s * b * arch.vocab * 4.0
            notes.append("activations use the Korthikanti et al. (2022) GPT-layer estimate: an upper bound "
                         "for models without dropout; measure to refine")
    parts["overhead"] = args.overhead_gib * GIB
    subtotal = sum(parts.values())
    parts["margin"] = subtotal * args.margin
    total_bytes = sum(parts.values())
    return {"mode": mode, "params": total, "trainable_params": trainable,
            "weights_dtype": wq, "per_gpu_gib": {k: v / GIB for k, v in parts.items()},
            "total_gib": total_bytes / GIB, "notes": notes}


SUGGESTIONS = {
    "full": ["halve batch size and add gradient accumulation (same effective batch)",
             "turn on gradient checkpointing", "use SDPA/FlashAttention (--flash-attention)",
             "use 8-bit AdamW (--optimizer adamw-8bit)", "shard with ZeRO/FSDP across GPUs (--zero-stage)",
             "switch to LoRA or QLoRA"],
    "lora": ["halve batch size or sequence length, add gradient accumulation", "turn on gradient checkpointing",
             "use SDPA/FlashAttention", "load the base model in 4-bit (QLoRA)", "target fewer modules / lower rank"],
    "qlora": ["halve batch size or sequence length, add gradient accumulation", "turn on gradient checkpointing",
              "use SDPA/FlashAttention", "use a smaller base model"],
    "inference": ["quantise weights (int8 / 4-bit, or GGUF with llama.cpp)", "shorten max context or batch",
                  "quantise the KV cache (--kv-dtype fp8)", "split across GPUs with tensor parallelism"],
}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--config", help="Hugging Face config.json")
    src.add_argument("--params-b", type=float, help="parameter count in billions (no config)")
    p.add_argument("--mode", choices=["inference", "full", "lora", "qlora"], required=True)
    p.add_argument("--weights", choices=list(WEIGHT_BYTES), default="bf16",
                   help="inference / LoRA base weight dtype (QLoRA is always nf4)")
    p.add_argument("--train-precision", choices=["mixed", "bf16", "fp32"], default="mixed",
                   help="full fine-tune: mixed = 16-bit weights+grads with fp32 master weights")
    p.add_argument("--optimizer", choices=list(OPTIMIZER_BYTES), default="adamw")
    p.add_argument("--lora-rank", type=int, default=16)
    p.add_argument("--lora-targets", choices=["attention", "all-linear"], default="all-linear")
    p.add_argument("--trainable-params", type=int, help="LoRA trainable parameters when no --config")
    p.add_argument("--mlp", choices=["gated", "plain"], help="override MLP type detection")
    p.add_argument("--seq-len", type=int, default=2048)
    p.add_argument("--batch-size", type=int, default=1, help="per-GPU micro-batch")
    p.add_argument("--gradient-checkpointing", action="store_true")
    p.add_argument("--flash-attention", action="store_true", help="SDPA/FlashAttention: no s^2 score memory")
    p.add_argument("--kv-dtype", choices=list(KV_BYTES), default="bf16")
    p.add_argument("--num-gpus", type=int, default=1)
    p.add_argument("--zero-stage", type=int, choices=[0, 1, 2, 3], default=0, help="ZeRO/FSDP sharding stage")
    p.add_argument("--tensor-parallel", action="store_true", help="inference: split weights and KV over GPUs")
    p.add_argument("--overhead-gib", type=float, default=1.0)
    p.add_argument("--margin", type=float, default=0.10)
    p.add_argument("--gpu-gib", type=float, help="usable memory per GPU, e.g. 15 for a 16 GB T4")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        for name in ("seq_len", "batch_size", "num_gpus", "lora_rank"):
            if getattr(args, name) <= 0:
                raise InputError(f"--{name.replace('_', '-')} must be positive")
        for name in ("overhead_gib", "margin"):
            v = getattr(args, name)
            if not math.isfinite(v) or v < 0:
                raise InputError(f"--{name.replace('_', '-')} must be a finite non-negative number")
        if args.gpu_gib is not None and (not math.isfinite(args.gpu_gib) or args.gpu_gib <= 0):
            raise InputError("--gpu-gib must be positive")
        if args.params_b is not None and (not math.isfinite(args.params_b) or args.params_b <= 0):
            raise InputError("--params-b must be positive")
        if args.trainable_params is not None and args.trainable_params <= 0:
            raise InputError("--trainable-params must be positive")
        if args.zero_stage and args.num_gpus == 1:
            raise InputError("--zero-stage needs --num-gpus > 1")
        arch = None
        if args.config:
            try:
                cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise InputError(f"cannot read config {args.config}: {exc}") from None
            arch = arch_from_config(cfg, args.mlp)
            if arch.heads % arch.kv_heads:
                raise InputError("num_attention_heads must be a multiple of num_key_value_heads")
        result = estimate(args, arch)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    fits = None if args.gpu_gib is None else result["total_gib"] <= args.gpu_gib
    result["gpu_gib"], result["fits"] = args.gpu_gib, fits
    if fits is False:
        result["suggestions"] = SUGGESTIONS[args.mode]
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"model: {result['params'] / 1e9:.2f} B params, mode {args.mode}, weights {result['weights_dtype']}"
              + (f", trainable {result['trainable_params'] / 1e6:.1f} M" if result["trainable_params"] else ""))
        for k, v in result["per_gpu_gib"].items():
            print(f"  {k:12} {v:9.2f} GiB")
        print(f"  {'total':12} {result['total_gib']:9.2f} GiB per GPU")
        if fits is not None:
            print(f"{'FITS' if fits else 'DOES NOT FIT'} in {args.gpu_gib:g} GiB "
                  f"({'headroom' if fits else 'short by'} {abs(args.gpu_gib - result['total_gib']):.2f} GiB)")
        for s in result.get("suggestions", []):
            print(f"  try: {s}")
        for note in result["notes"]:
            print(f"note: {note}")
    return 1 if fits is False else 0


if __name__ == "__main__":
    sys.exit(main())
