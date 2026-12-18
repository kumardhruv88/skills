#!/usr/bin/env python3
"""LoRA / QLoRA supervised fine-tuning with Hugging Face TRL + PEFT (+ bitsandbytes), sized for a free 16 GB T4.

Data: JSONL, one example per line, in one format for the whole file:
  {"messages": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]}
  {"prompt": "...", "completion": "..."}          (loss on the completion only, TRL's default)
  {"text": "..."}                                  (loss on everything)

Examples:
  python train_sft_lora.py --model Qwen/Qwen2.5-0.5B-Instruct --train-file train.jsonl --dry-run
  python train_sft_lora.py --model Qwen/Qwen2.5-1.5B-Instruct --train-file train.jsonl --eval-file eval.jsonl \
      --output-dir out/qwen-lora --max-minutes 680 --resume
  python train_sft_lora.py --merge-only --model Qwen/Qwen2.5-1.5B-Instruct --adapter out/qwen-lora/final \
      --merge-dir out/qwen-merged

--dry-run checks the arguments and the data files and prints the resolved configuration without importing
torch or downloading anything. A Hugging Face token, if needed, is read from the HF_TOKEN environment
variable by huggingface_hub; this script never prints it.

Tested API surface: trl>=1.0 (SFTConfig.max_length, assistant_only_loss, packing), transformers>=4.56.2
(from_pretrained(dtype=...)), peft (LoraConfig, PeftModel.merge_and_unload), bitsandbytes>=0.46.1.
Exit codes: 0 success, 1 runtime failure, 2 usage or data error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

ROLES = {"system", "user", "assistant", "tool"}
MAX_REPORTED_ERRORS = 10


class UsageError(ValueError):
    pass


# ---- data validation (standard library only, used by --dry-run and before training) -------------------------
def _example_format(obj: dict) -> str:
    if "messages" in obj:
        return "messages"
    if "prompt" in obj and "completion" in obj:
        chat = isinstance(obj["prompt"], list) or isinstance(obj["completion"], list)
        return "prompt-completion-chat" if chat else "prompt-completion"
    if "text" in obj:
        return "text"
    return "unknown"


def _check_messages(msgs, where: str) -> list[str]:
    errs = []
    if not isinstance(msgs, list) or not msgs:
        return [f"{where}: messages must be a non-empty list"]
    for i, m in enumerate(msgs):
        if not isinstance(m, dict) or m.get("role") not in ROLES or not isinstance(m.get("content"), str):
            errs.append(f"{where}: message {i} needs a role in {sorted(ROLES)} and string content")
    if not errs:
        if msgs[-1]["role"] != "assistant" or not msgs[-1]["content"].strip():
            errs.append(f"{where}: the last message must be a non-empty assistant turn")
        if any(m["role"] == "system" for m in msgs[1:]):
            errs.append(f"{where}: a system message may only come first")
    return errs


def validate_jsonl(path: str) -> dict:
    """Check a JSONL file has one known format and well-formed examples. Raises UsageError."""
    p = Path(path)
    if not p.is_file():
        raise UsageError(f"data file not found: {path}")
    formats: dict[str, int] = {}
    errors: list[str] = []
    rows = 0
    try:
        with p.open(encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                rows += 1
                where = f"{p.name}:{lineno}"
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    errors.append(f"{where}: invalid JSON ({exc.msg})")
                    continue
                if not isinstance(obj, dict):
                    errors.append(f"{where}: each line must be a JSON object")
                    continue
                fmt = _example_format(obj)
                formats[fmt] = formats.get(fmt, 0) + 1
                if fmt == "messages":
                    errors.extend(_check_messages(obj["messages"], where))
                elif fmt == "prompt-completion-chat":
                    pr, co = obj["prompt"], obj["completion"]
                    if not (isinstance(pr, list) and isinstance(co, list)):
                        errors.append(f"{where}: prompt and completion must both be strings or both lists")
                    else:
                        errors.extend(_check_messages(pr + co, where))
                elif fmt == "prompt-completion":
                    pr, co = obj["prompt"], obj["completion"]
                    if not (isinstance(pr, str) and isinstance(co, str) and co.strip()):
                        errors.append(f"{where}: prompt and completion must be strings, completion non-empty")
                elif fmt == "text":
                    if not isinstance(obj["text"], str) or not obj["text"].strip():
                        errors.append(f"{where}: text must be a non-empty string")
                else:
                    errors.append(f"{where}: unknown format (need messages, prompt+completion, or text)")
    except UnicodeDecodeError:
        raise UsageError(f"{path} is not UTF-8") from None
    if rows == 0:
        raise UsageError(f"{path} has no examples")
    known = [f for f in formats if f != "unknown"]
    if len(known) > 1:
        errors.append(f"{p.name}: mixed formats {formats}; use one format per file")
    if errors:
        shown = "\n  ".join(errors[:MAX_REPORTED_ERRORS])
        more = f"\n  ... and {len(errors) - MAX_REPORTED_ERRORS} more" if len(errors) > MAX_REPORTED_ERRORS else ""
        raise UsageError(f"{path}: {len(errors)} problem(s):\n  {shown}{more}")
    return {"rows": rows, "format": known[0]}


# ---- arguments ---------------------------------------------------------------------------------------------
def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--model", required=True, help="base model id on the Hub or a local folder")
    p.add_argument("--train-file", help="training JSONL")
    p.add_argument("--eval-file", help="held-out JSONL (recommended)")
    p.add_argument("--output-dir", default="out/sft-lora")
    p.add_argument("--no-4bit", action="store_true", help="plain LoRA on a 16-bit base instead of QLoRA")
    p.add_argument("--precision", choices=["auto", "fp16", "bf16"], default="auto",
                   help="auto: bf16 on compute capability >= 8.0 (Ampere+), else fp16 (T4)")
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--alpha", type=int, help="lora_alpha (default 2 x rank)")
    p.add_argument("--dropout", type=float, default=0.05)
    p.add_argument("--targets", default="all-linear", help='"all-linear" or comma-separated module names')
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--epochs", type=float, default=1.0)
    p.add_argument("--batch-size", type=int, default=2, help="per-device micro-batch")
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--max-length", type=int, default=1024, help="tokens; longer examples are truncated")
    p.add_argument("--packing", action="store_true")
    p.add_argument("--assistant-only-loss", action="store_true",
                   help="messages data: loss on assistant turns only (needs a chat template with generation tags)")
    p.add_argument("--warmup", type=float, default=0.03, help="warmup as a fraction of total steps")
    p.add_argument("--optim", default="paged_adamw_8bit", help="e.g. paged_adamw_8bit, adamw_torch")
    p.add_argument("--eval-steps", type=int, default=50)
    p.add_argument("--save-steps", type=int, default=50, help="see free-gpu-platforms checkpoint_guard.py plan")
    p.add_argument("--save-total-limit", type=int, default=2)
    p.add_argument("--max-minutes", type=float, help="save and stop after this many minutes (session limit)")
    p.add_argument("--resume", action="store_true", help="continue from the last checkpoint in --output-dir")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--trust-remote-code", action="store_true", help="run model code from the Hub (review it first)")
    p.add_argument("--merge-dir", help="after training, merge the adapter into a 16-bit base and save here")
    p.add_argument("--merge-only", action="store_true", help="only merge --adapter into --model (no training)")
    p.add_argument("--adapter", help="adapter folder for --merge-only")
    p.add_argument("--dry-run", action="store_true", help="validate arguments and data, print the config, exit")
    return p.parse_args(argv)


def check_args(a) -> dict:
    """Validate arguments and data files; return the resolved plan. Raises UsageError."""
    if a.merge_only:
        if not a.adapter or not a.merge_dir:
            raise UsageError("--merge-only needs --adapter and --merge-dir")
        if a.dry_run and not Path(a.adapter).is_dir():
            raise UsageError(f"adapter folder not found: {a.adapter}")
        return {"mode": "merge", "model": a.model, "adapter": a.adapter, "merge_dir": a.merge_dir}
    if not a.train_file:
        raise UsageError("--train-file is required (or use --merge-only)")
    for name, v, lo, hi in (("rank", a.rank, 1, 1024), ("batch-size", a.batch_size, 1, 4096),
                            ("grad-accum", a.grad_accum, 1, 4096), ("max-length", a.max_length, 16, 1 << 20),
                            ("eval-steps", a.eval_steps, 1, 10 ** 9), ("save-steps", a.save_steps, 1, 10 ** 9),
                            ("save-total-limit", a.save_total_limit, 1, 1000)):
        if not lo <= v <= hi:
            raise UsageError(f"--{name} must be between {lo} and {hi}")
    alpha = a.alpha if a.alpha is not None else 2 * a.rank
    if alpha <= 0:
        raise UsageError("--alpha must be positive")
    for name, v, ok in (("dropout", a.dropout, 0 <= a.dropout < 1), ("lr", a.lr, 0 < a.lr <= 1e-2),
                        ("epochs", a.epochs, 0 < a.epochs <= 100), ("warmup", a.warmup, 0 <= a.warmup < 1)):
        if not (math.isfinite(v) and ok):
            raise UsageError(f"--{name} {v} is out of range")
    if a.max_minutes is not None and not (math.isfinite(a.max_minutes) and a.max_minutes > 0):
        raise UsageError("--max-minutes must be positive")
    targets = a.targets if a.targets == "all-linear" else [t.strip() for t in a.targets.split(",") if t.strip()]
    if not targets:
        raise UsageError("--targets is empty")
    train = validate_jsonl(a.train_file)
    ev = validate_jsonl(a.eval_file) if a.eval_file else None
    if ev and ev["format"] != train["format"]:
        raise UsageError(f"eval format {ev['format']} differs from train format {train['format']}")
    if a.assistant_only_loss and train["format"] not in ("messages", "prompt-completion-chat"):
        raise UsageError("--assistant-only-loss needs conversational data (messages, or prompt/completion lists)")
    if a.merge_dir and Path(a.merge_dir).resolve() == Path(a.output_dir).resolve():
        raise UsageError("--merge-dir must differ from --output-dir")
    return {"mode": "train", "model": a.model, "qlora": not a.no_4bit, "precision": a.precision,
            "train": train, "eval": ev, "lora": {"r": a.rank, "alpha": alpha, "dropout": a.dropout,
                                                  "targets": targets},
            "lr": a.lr, "epochs": a.epochs, "batch_size": a.batch_size, "grad_accum": a.grad_accum,
            "effective_batch": a.batch_size * a.grad_accum, "max_length": a.max_length, "packing": a.packing,
            "assistant_only_loss": a.assistant_only_loss, "optim": a.optim, "save_steps": a.save_steps,
            "output_dir": a.output_dir, "max_minutes": a.max_minutes, "resume": a.resume,
            "merge_dir": a.merge_dir, "hf_token_in_env": bool(os.environ.get("HF_TOKEN"))}


# ---- training (imports heavy libraries lazily) ---------------------------------------------------------------
def resolve_precision(choice: str) -> str:
    import torch

    if not torch.cuda.is_available():
        raise UsageError("no CUDA GPU found; this recipe needs one (Colab/Kaggle: turn on the GPU accelerator)")
    major, minor = torch.cuda.get_device_capability()
    # Do not use torch.cuda.is_bf16_supported(): by default it also counts emulation and says True on a T4.
    native_bf16 = major >= 8
    if choice == "auto":
        return "bf16" if native_bf16 else "fp16"
    if choice == "bf16" and not native_bf16:
        raise UsageError(f"this GPU (compute capability {major}.{minor}) has no native bf16; use --precision fp16")
    return choice


def build_sft_config(SFTConfig, a, plan: dict, precision: str):
    import dataclasses

    fields = {f.name for f in dataclasses.fields(SFTConfig)}
    missing = {"max_length", "packing", "assistant_only_loss", "eval_strategy"} - fields
    if missing:
        raise UsageError(f"installed trl/transformers are too old (missing {sorted(missing)}); "
                         "pip install -r requirements.txt")
    kw = dict(output_dir=a.output_dir, per_device_train_batch_size=a.batch_size,
              per_device_eval_batch_size=a.batch_size, gradient_accumulation_steps=a.grad_accum,
              num_train_epochs=a.epochs, learning_rate=a.lr, lr_scheduler_type="cosine", optim=a.optim,
              max_grad_norm=1.0, logging_steps=10, save_strategy="steps", save_steps=a.save_steps,
              save_total_limit=a.save_total_limit, max_length=a.max_length, packing=a.packing,
              assistant_only_loss=a.assistant_only_loss, fp16=precision == "fp16", bf16=precision == "bf16",
              report_to="none", seed=a.seed,
              eval_strategy="steps" if plan["eval"] else "no")
    if plan["eval"]:
        kw["eval_steps"] = a.eval_steps
    if "warmup_ratio" in fields:      # transformers < 5
        kw["warmup_ratio"] = a.warmup
    else:                             # transformers >= 5: a float in [0, 1) is a ratio of total steps
        kw["warmup_steps"] = a.warmup
    # Gradient (activation) checkpointing is on by default in TRL's configs; it is left at that default.
    return SFTConfig(**kw)


def make_time_limit_callback(max_minutes: float):
    from transformers import TrainerCallback

    class StopBeforeLimit(TrainerCallback):
        def __init__(self):
            self.stop_at = time.monotonic() + max_minutes * 60.0

        def on_step_end(self, args, state, control, **kwargs):
            if time.monotonic() >= self.stop_at:
                control.should_save = True
                control.should_training_stop = True
            return control

    return StopBeforeLimit()


def train(a, plan: dict) -> int:
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from transformers.trainer_utils import get_last_checkpoint
    from trl import SFTConfig, SFTTrainer

    precision = resolve_precision(a.precision)
    compute_dtype = torch.float16 if precision == "fp16" else torch.bfloat16
    quant = None
    if not a.no_4bit:
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                   bnb_4bit_compute_dtype=compute_dtype)
    tokenizer = AutoTokenizer.from_pretrained(a.model, trust_remote_code=a.trust_remote_code)
    model = AutoModelForCausalLM.from_pretrained(
        a.model, quantization_config=quant, dtype=compute_dtype,
        device_map={"": torch.cuda.current_device()}, trust_remote_code=a.trust_remote_code)

    files = {"train": a.train_file}
    if a.eval_file:
        files["eval"] = a.eval_file
    data = load_dataset("json", data_files=files)
    peft_config = LoraConfig(r=a.rank, lora_alpha=plan["lora"]["alpha"], lora_dropout=a.dropout,
                             target_modules=plan["lora"]["targets"], bias="none", task_type="CAUSAL_LM")
    trainer = SFTTrainer(model=model, args=build_sft_config(SFTConfig, a, plan, precision),
                         train_dataset=data["train"], eval_dataset=data.get("eval"),
                         processing_class=tokenizer, peft_config=peft_config)
    if a.max_minutes:
        trainer.add_callback(make_time_limit_callback(a.max_minutes))
    trainer.model.print_trainable_parameters()

    last = get_last_checkpoint(a.output_dir) if a.resume and Path(a.output_dir).is_dir() else None
    print(f"precision {precision}; {'resuming from ' + last if last else 'starting fresh'}", flush=True)
    trainer.train(resume_from_checkpoint=last)
    print(f"peak GPU memory: {torch.cuda.max_memory_allocated() / 2 ** 30:.2f} GiB allocated, "
          f"{torch.cuda.max_memory_reserved() / 2 ** 30:.2f} GiB reserved", flush=True)
    if trainer.state.global_step < trainer.state.max_steps:
        print(f"stopped at step {trainer.state.global_step}/{trainer.state.max_steps} (time limit); "
              "run again with --resume", flush=True)
        return 0
    final = Path(a.output_dir) / "final"
    trainer.save_model(str(final))            # saves the adapter only (adapter_config.json + weights)
    tokenizer.save_pretrained(str(final))
    if plan["eval"]:
        print(json.dumps(trainer.evaluate()), flush=True)
    print(f"adapter saved to {final}", flush=True)
    if a.merge_dir:
        del trainer, model
        torch.cuda.empty_cache()
        return merge(a.model, str(final), a.merge_dir, a.trust_remote_code)
    return 0


def merge(model_id: str, adapter: str, out_dir: str, trust_remote_code: bool) -> int:
    """Merge into a freshly loaded 16-bit base on the CPU. Never merge into the 4-bit training model."""
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    base = AutoModelForCausalLM.from_pretrained(model_id, dtype="auto", device_map="cpu",
                                                trust_remote_code=trust_remote_code)
    merged = PeftModel.from_pretrained(base, adapter).merge_and_unload()
    merged.save_pretrained(out_dir)
    tok_source = adapter if (Path(adapter) / "tokenizer_config.json").is_file() else model_id
    AutoTokenizer.from_pretrained(tok_source, trust_remote_code=trust_remote_code).save_pretrained(out_dir)
    print(f"merged model saved to {out_dir}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        a = parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        plan = check_args(a)
        if a.dry_run:
            print(json.dumps({"dry_run": True, **plan}, indent=2))
            return 0
        if plan["mode"] == "merge":
            return merge(a.model, a.adapter, a.merge_dir, a.trust_remote_code)
        return train(a, plan)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ImportError as exc:
        print(f"error: {exc}. Install the recipe's dependencies: pip install -r requirements.txt", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
