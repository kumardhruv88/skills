#!/usr/bin/env python3
"""Plan a LoRA/QLoRA fine-tune: trainable parameters per module, step count, time budget, common mistakes.

Standard library only, Python 3.10+, no network, no GPU needed.

Reads a Hugging Face config.json (Llama/Mistral/Qwen/Gemma-style gated-MLP models, Phi-3's fused
projections, or GPT-2) and counts LoRA parameters exactly: each adapted matrix of shape d_out x d_in adds
A (r x d_in) and B (d_out x r) = r x (d_in + d_out) parameters (no bias). "all-linear" means every linear
layer in the decoder blocks, not the LM head (PEFT's meaning). Mixture-of-experts configs are rejected:
how adapters reach fused expert weights depends on the PEFT and Transformers versions.

With --examples it also computes optimizer steps the way the Hugging Face Trainer does
(ceil(ceil(examples / (batch x GPUs)) / grad_accum) per epoch, x epochs, rounded up) and, with a measured
--seconds-per-step, the training time and free-GPU sessions it needs.

Exit codes: 0 no warnings, 1 warnings (likely mistakes, listed), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

GATED_MODEL_TYPES = {"llama", "mistral", "qwen2", "qwen3", "gemma", "gemma2", "gemma3_text", "olmo", "olmo2",
                     "granite", "cohere", "stablelm", "smollm3", "phi3"}
ATTENTION = {"llama": ["q_proj", "k_proj", "v_proj", "o_proj"], "phi3": ["qkv_proj", "o_proj"],
             "gpt2": ["c_attn", "attn.c_proj"]}
MLP = {"llama": ["gate_proj", "up_proj", "down_proj"], "phi3": ["gate_up_proj", "down_proj"],
       "gpt2": ["c_fc", "mlp.c_proj"]}


class InputError(ValueError):
    pass


@dataclass
class Model:
    family: str           # "llama" (standard names), "phi3" (fused qkv / gate_up) or "gpt2"
    model_type: str
    hidden: int
    layers: int
    heads: int
    kv_heads: int
    head_dim: int
    intermediate: int
    vocab: int
    gated: bool
    tied: bool
    positions: int = 0
    biases: bool = False

    def shapes(self) -> dict[str, tuple[int, int]]:
        """(d_in, d_out) of every adaptable linear layer in one decoder block."""
        h, q, kv, i = self.hidden, self.heads * self.head_dim, self.kv_heads * self.head_dim, self.intermediate
        if self.family == "gpt2":
            return {"c_attn": (h, 3 * h), "attn.c_proj": (h, h), "c_fc": (h, i), "mlp.c_proj": (i, h)}
        if self.family == "phi3":
            return {"qkv_proj": (h, q + 2 * kv), "o_proj": (q, h), "gate_up_proj": (h, 2 * i), "down_proj": (i, h)}
        out = {"q_proj": (h, q), "k_proj": (h, kv), "v_proj": (h, kv), "o_proj": (q, h)}
        if self.gated:
            out["gate_proj"] = (h, i)
        out.update({"up_proj": (h, i), "down_proj": (i, h)})
        return out

    def total_params(self) -> int:
        """Base model parameters (same formula as vram-estimation's vram_estimate.py)."""
        linear = sum(a * b for a, b in self.shapes().values())
        if self.biases:
            linear += sum(b for _, b in self.shapes().values())
        norm = 2 * self.hidden if self.biases else self.hidden
        emb = self.vocab * self.hidden + self.positions * self.hidden
        head = 0 if self.tied else self.vocab * self.hidden
        return self.layers * linear + emb + head + self.layers * 2 * norm + norm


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


def model_from_config(cfg: dict) -> tuple[Model, list[str]]:
    notes: list[str] = []
    if not isinstance(cfg, dict):
        raise InputError("config must be a JSON object")
    if isinstance(cfg.get("text_config"), dict):
        cfg = cfg["text_config"]
        notes.append("multimodal config: counted the language model only; 'all-linear' in PEFT also adapts the "
                     "vision tower's linear layers unless you exclude them")
    for k in ("num_local_experts", "num_experts", "n_routed_experts"):
        v = cfg.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v > 1:
            raise InputError("mixture-of-experts configs are not supported: adapter placement on expert weights "
                             "depends on your PEFT/Transformers versions; count with model.named_modules()")
    model_type = str(cfg.get("model_type", ""))
    if "n_embd" in cfg:
        h = _pos_int(cfg, "n_embd")
        heads = _pos_int(cfg, "n_head")
        if h % heads:
            raise InputError("n_embd is not divisible by n_head")
        return Model("gpt2", model_type or "gpt2", h, _pos_int(cfg, "n_layer"), heads, heads, h // heads,
                     _pos_int(cfg, "n_inner", default=4 * h), _pos_int(cfg, "vocab_size"), gated=False,
                     tied=cfg.get("tie_word_embeddings", True) is not False,
                     positions=_pos_int(cfg, "n_positions", "n_ctx", default=1024), biases=True), notes
    h = _pos_int(cfg, "hidden_size")
    heads = _pos_int(cfg, "num_attention_heads")
    if h % heads and "head_dim" not in cfg:
        raise InputError("hidden_size is not divisible by num_attention_heads; set head_dim")
    kv = _pos_int(cfg, "num_key_value_heads", default=heads)
    if heads % kv:
        raise InputError("num_attention_heads must be a multiple of num_key_value_heads")
    gated = model_type in GATED_MODEL_TYPES or cfg.get("hidden_act") in ("silu", "swiglu")
    if model_type not in GATED_MODEL_TYPES:
        notes.append(f"model_type {model_type or '?'!r} not recognised: assumed Llama-style module names "
                     "(q_proj, k_proj, ...); check with model.named_modules()")
    family = "phi3" if model_type == "phi3" else "llama"
    return Model(family, model_type, h, _pos_int(cfg, "num_hidden_layers"), heads, kv,
                 _pos_int(cfg, "head_dim", default=h // heads), _pos_int(cfg, "intermediate_size"),
                 _pos_int(cfg, "vocab_size"), gated=gated,
                 tied=cfg.get("tie_word_embeddings", False) is True), notes


def resolve_targets(model: Model, spec: str) -> list[str]:
    shapes = model.shapes()
    if spec == "all-linear":
        return list(shapes)
    if spec == "attention":
        return [m for m in ATTENTION[model.family] if m in shapes]
    if spec == "mlp":
        return [m for m in MLP[model.family] if m in shapes]
    names = [s.strip() for s in spec.split(",") if s.strip()]
    if not names:
        raise InputError("--targets is empty")
    out: list[str] = []
    for name in names:
        # PEFT matches a target name against the end of each module path, so GPT-2's "c_proj" hits both the
        # attention and the MLP output projections.
        hits = [m for m in shapes if m == name or m.endswith("." + name)]
        if not hits:
            raise InputError(f"unknown target module {name!r} for this architecture; choose from "
                             f"{', '.join(sorted({m.rsplit('.', 1)[-1] for m in shapes}))}")
        out.extend(h for h in hits if h not in out)
    return out


def lora_counts(model: Model, targets: list[str], rank: int) -> dict[str, int]:
    shapes = model.shapes()
    return {m: model.layers * rank * (shapes[m][0] + shapes[m][1]) for m in targets}


def plan(args, model: Model, notes: list[str]) -> dict:
    targets = resolve_targets(model, args.targets)
    per_module = lora_counts(model, targets, args.rank)
    trainable = sum(per_module.values())
    base = model.total_params()
    alpha = args.alpha if args.alpha is not None else 2 * args.rank
    scale = alpha / math.sqrt(args.rank) if args.rslora else alpha / args.rank
    warnings: list[str] = []
    result: dict = {
        "model_type": model.model_type, "layers": model.layers, "base_params": base, "rank": args.rank,
        "alpha": alpha, "scaling": round(scale, 4), "rslora": args.rslora, "targets": targets,
        "trainable_by_module": per_module, "trainable_params": trainable,
        "percent_of_base": round(100.0 * trainable / base, 4),
        "percent_of_total": round(100.0 * trainable / (base + trainable), 4),
        "adapter_mib_fp32": round(trainable * 4 / 2 ** 20, 1), "adapter_mib_16bit": round(trainable * 2 / 2 ** 20, 1),
    }
    if not args.rslora and not 0.5 <= scale <= 4:
        warnings.append(f"alpha/r = {scale:g} is unusual; common choices are alpha = r or alpha = 2r "
                        "(scaling 1-2). A large scaling acts like a much higher learning rate")
    if args.rank > 256:
        warnings.append(f"rank {args.rank} is very high for LoRA; 8-64 covers most SFT tasks. Consider full "
                        "fine-tuning if you really need this capacity")
    if args.targets == "attention":
        notes.append("attention-only adapters: the QLoRA paper found adapting all linear layers was needed to "
                     "match full fine-tuning; try --targets all-linear")
    if args.lr is not None:
        result["learning_rate"] = args.lr
        if args.lr > 5e-4:
            warnings.append(f"learning rate {args.lr:g} is high for LoRA (typical 1e-4 to 2e-4); expect spikes "
                            "or divergence")
        elif args.lr < 1e-5:
            warnings.append(f"learning rate {args.lr:g} is very low for LoRA (typical 1e-4 to 2e-4); the "
                            "adapter may barely move")

    if args.examples is not None:
        sequences = args.examples
        if args.packing:
            sequences = math.ceil(args.examples * args.avg_tokens / args.max_length)
            result["packed_sequences"] = sequences
        micro_per_device = args.batch_size * args.num_gpus
        effective = micro_per_device * args.grad_accum
        batches = math.ceil(sequences / micro_per_device)
        steps_per_epoch = max(1, math.ceil(batches / args.grad_accum))
        total_steps = math.ceil(args.epochs * steps_per_epoch)
        result.update({"effective_batch": effective, "steps_per_epoch": steps_per_epoch,
                       "total_steps": total_steps, "epochs": args.epochs})
        if effective < 8:
            warnings.append(f"effective batch {effective} is small: noisy updates. Raise gradient accumulation "
                            "(effective 16-64 is common for LoRA SFT)")
        if total_steps < 50:
            warnings.append(f"only {total_steps} optimizer steps: warmup, eval and checkpoint schedules barely run "
                            "and results vary a lot between seeds. Use a smaller effective batch or more data")
        if args.epochs > 3:
            warnings.append(f"{args.epochs:g} epochs: more than 3 usually overfits SFT data; watch eval loss")
        if args.rank >= 64 and args.examples < 1000:
            warnings.append(f"rank {args.rank} with only {args.examples} examples: too much capacity for the data, "
                            "it will memorise. Start with r=8-16")
        if args.avg_tokens is not None and trainable > 10 * args.examples * args.avg_tokens:
            warnings.append("adapter has over 10x more parameters than training tokens: lower the rank or target "
                            "fewer modules")
        if args.seconds_per_step is not None:
            seconds = total_steps * args.seconds_per_step
            result["train_hours"] = round(seconds / 3600.0, 2)
            if args.session_hours is not None:
                usable = args.session_hours * 3600.0 * 0.9            # keep 10% for setup and saving
                result["sessions_needed"] = max(1, math.ceil(seconds / usable))
                if result["sessions_needed"] > 1:
                    notes.append("longer than one session: checkpoint and resume (see free-gpu-platforms, "
                                 "checkpoint_guard.py plan)")
    result["warnings"] = warnings
    result["notes"] = notes
    return result


def _check_pos(name: str, v, allow_zero: bool = False) -> None:
    if v is None:
        return
    bad = not math.isfinite(v) if isinstance(v, float) else False
    if bad or v < 0 or (v == 0 and not allow_zero):
        raise InputError(f"--{name} must be {'non-negative' if allow_zero else 'positive'}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--config", required=True, help="Hugging Face config.json of the base model")
    p.add_argument("--rank", "-r", type=int, default=16)
    p.add_argument("--alpha", type=float, help="lora_alpha (default 2 x rank)")
    p.add_argument("--rslora", action="store_true", help="rank-stabilised LoRA: scaling = alpha / sqrt(r)")
    p.add_argument("--targets", default="all-linear",
                   help="all-linear | attention | mlp | comma-separated module names (e.g. q_proj,v_proj)")
    p.add_argument("--lr", type=float, help="learning rate, to sanity-check it")
    p.add_argument("--examples", type=int, help="training examples (rows)")
    p.add_argument("--batch-size", type=int, default=1, help="per-device micro-batch")
    p.add_argument("--grad-accum", type=int, default=1)
    p.add_argument("--num-gpus", type=int, default=1)
    p.add_argument("--epochs", type=float, default=1.0)
    p.add_argument("--packing", action="store_true", help="examples are packed into --max-length sequences")
    p.add_argument("--avg-tokens", type=float, help="average tokens per example (needed with --packing)")
    p.add_argument("--max-length", type=int, default=1024, help="max sequence length (packing block size)")
    p.add_argument("--seconds-per-step", type=float, help="measured seconds per optimizer step")
    p.add_argument("--session-hours", type=float, help="free-GPU session limit, to count sessions")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        _check_pos("rank", args.rank)
        _check_pos("alpha", args.alpha)
        _check_pos("lr", args.lr)
        _check_pos("examples", args.examples)
        _check_pos("batch-size", args.batch_size)
        _check_pos("grad-accum", args.grad_accum)
        _check_pos("num-gpus", args.num_gpus)
        _check_pos("epochs", args.epochs)
        _check_pos("avg-tokens", args.avg_tokens)
        _check_pos("max-length", args.max_length)
        _check_pos("seconds-per-step", args.seconds_per_step)
        _check_pos("session-hours", args.session_hours)
        if args.packing and args.avg_tokens is None:
            raise InputError("--packing needs --avg-tokens")
        if args.packing and args.examples is None:
            raise InputError("--packing needs --examples")
        try:
            cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InputError(f"cannot read config {args.config}: {exc}") from None
        model, notes = model_from_config(cfg)
        result = plan(args, model, notes)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"base model: {result['base_params'] / 1e9:.3f} B params ({result['model_type']}, "
              f"{result['layers']} layers)")
        print(f"LoRA r={result['rank']} alpha={result['alpha']:g} (scaling {result['scaling']:g}"
              f"{', rsLoRA' if result['rslora'] else ''}) on {', '.join(result['targets'])}")
        for m, n in result["trainable_by_module"].items():
            print(f"  {m:14} {n:>14,}")
        print(f"  {'total':14} {result['trainable_params']:>14,}  = {result['percent_of_base']:.3f}% of base "
              f"({result['percent_of_total']:.3f}% of base+adapter, as PEFT prints it)")
        print(f"  adapter file  ~{result['adapter_mib_16bit']:g} MiB in 16-bit, {result['adapter_mib_fp32']:g} MiB fp32")
        if "total_steps" in result:
            print(f"steps: {result['steps_per_epoch']} per epoch x {result['epochs']:g} = {result['total_steps']} "
                  f"optimizer steps, effective batch {result['effective_batch']}"
                  + (f" ({result['packed_sequences']} packed sequences)" if "packed_sequences" in result else ""))
        if "train_hours" in result:
            print(f"time: ~{result['train_hours']:g} h"
                  + (f", {result['sessions_needed']} session(s)" if "sessions_needed" in result else ""))
        for w in result["warnings"]:
            print(f"warning: {w}")
        for n in result["notes"]:
            print(f"note: {n}")
    return 1 if result["warnings"] else 0


if __name__ == "__main__":
    sys.exit(main())
