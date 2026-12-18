#!/usr/bin/env python3
"""Pretrain a small GPT (model.py, Llama-style) on token files from prepare_data.py. One GPU or CPU.

    python train.py --data-dir data/tinystories --out-dir runs/ts15m                    # T4: fp16 + GradScaler
    python train.py --data-dir data/tinystories --out-dir runs/ts15m --resume           # continue after a stop
    python train.py --data-dir data/tinystories --out-dir runs/ts15m --sample-only --prompt "Once upon a time"

What it does: random-window batches from memory-mapped token files; AdamW with weight decay on matrices only
(no decay on norms, biases or embeddings); linear warm-up then cosine decay to min_lr; autocast (bf16 on
compute capability >= 8.0, fp16 + GradScaler on older GPUs such as the T4, fp32 on CPU); gradient
accumulation and clipping; eval loss every --eval-every steps; checkpoint with model, optimizer, scaler,
step and RNG states (atomic write, loaded with weights_only=True); JSON Lines log readable by
loss_triage.py from the loss-divergence-triage skill; text samples with temperature and top-k.

Needs PyTorch 2.3+ and NumPy. model.py must sit next to this file (it is a copy of the
transformer-implementation skill's assets/model.py).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pickle
import struct
import sys
import time
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import ModelConfig, Transformer  # noqa: E402

MAGIC = b"TOKBIN\x00\x00"            # keep in sync with prepare_data.py and scripts/token_file.py
VERSION = 1
HEADER = struct.Struct("<8sIIIIQ")
NO_EOT = 0xFFFFFFFF


# ---------------------------------------------------------------- data
class TokenData:
    def __init__(self, path: Path):
        size = path.stat().st_size
        with path.open("rb") as f:
            raw = f.read(HEADER.size)
        if len(raw) < HEADER.size:
            raise ValueError(f"{path}: too small to be a token file")
        magic, version, itemsize, vocab, eot, n = HEADER.unpack(raw)
        if magic != MAGIC or version != VERSION or itemsize not in (2, 4):
            raise ValueError(f"{path}: not a v1 token file (run prepare_data.py)")
        if size != HEADER.size + n * itemsize:
            raise ValueError(f"{path}: size does not match the header (truncated?)")
        self.path, self.n, self.vocab_size = path, n, vocab
        self.eot_id = None if eot == NO_EOT else eot
        self.dtype = np.dtype("<u2" if itemsize == 2 else "<u4")

    def batch(self, batch_size: int, seq_len: int, gen: torch.Generator, device: torch.device):
        """Random windows: x = tokens[i : i+T], y = tokens[i+1 : i+T+1]."""
        # Re-open the memmap per batch: cheap, and avoids the memory growth of one long-lived memmap.
        data = np.memmap(self.path, dtype=self.dtype, mode="r", offset=HEADER.size, shape=(self.n,))
        starts = torch.randint(0, self.n - seq_len, (batch_size,), generator=gen).tolist()
        x = torch.from_numpy(np.stack([data[i:i + seq_len] for i in starts]).astype(np.int64))
        y = torch.from_numpy(np.stack([data[i + 1:i + 1 + seq_len] for i in starts]).astype(np.int64))
        if device.type == "cuda":
            return x.pin_memory().to(device, non_blocking=True), y.pin_memory().to(device, non_blocking=True)
        return x.to(device), y.to(device)


def load_codec(data_dir: Path):
    """encode/decode functions from meta.json, or (None, None) if the tokenizer is unavailable."""
    meta_path = data_dir / "meta.json"
    if not meta_path.is_file():
        return None, None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("tokenizer") == "byte":
        return (lambda s: list(s.encode("utf-8")),
                lambda ids: bytes(i for i in ids if i < 256).decode("utf-8", errors="replace"))
    if meta.get("tokenizer") == "hf" and meta.get("tokenizer_file"):
        try:
            from tokenizers import Tokenizer
            tok = Tokenizer.from_file(meta["tokenizer_file"])
        except Exception:  # missing package or file: train anyway, print ids instead of text
            return None, None
        return (lambda s: tok.encode(s, add_special_tokens=False).ids, lambda ids: tok.decode(list(ids)))
    return None, None


# ---------------------------------------------------------------- optimisation
def get_lr(step: int, lr: float, min_lr: float, warmup: int, decay_steps: int) -> float:
    """Linear warm-up to lr, cosine decay to min_lr at decay_steps, then constant min_lr."""
    if step < warmup:
        return lr * (step + 1) / warmup
    if step >= decay_steps:
        return min_lr
    ratio = (step - warmup) / max(1, decay_steps - warmup)
    return min_lr + 0.5 * (1.0 + math.cos(math.pi * ratio)) * (lr - min_lr)


def make_optimizer(model: nn.Module, lr: float, weight_decay: float, betas, device: torch.device):
    """Weight decay on weight matrices only. Norm weights, biases and embeddings (incl. a tied head) don't decay."""
    embedding_ids = {id(m.weight) for m in model.modules() if isinstance(m, nn.Embedding)}
    decay, no_decay = [], []
    for _, p in model.named_parameters():            # named_parameters() yields a tied tensor once
        if not p.requires_grad:
            continue
        (decay if p.dim() >= 2 and id(p) not in embedding_ids else no_decay).append(p)
    groups = [{"params": decay, "weight_decay": weight_decay}, {"params": no_decay, "weight_decay": 0.0}]
    extra = {"fused": True} if device.type == "cuda" else {}
    return torch.optim.AdamW(groups, lr=lr, betas=betas, **extra), len(decay), len(no_decay)


def pick_device(name: str) -> torch.device:
    if name == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device(name)


def pick_dtype(name: str, device: torch.device) -> str:
    if name != "auto":
        return name
    if device.type == "cuda":
        # bf16 needs compute capability 8.0+ (Ampere). The T4 is 7.5: use fp16 with a GradScaler.
        return "bf16" if torch.cuda.get_device_capability(device)[0] >= 8 else "fp16"
    return "fp32"


@torch.no_grad()
def evaluate(model, splits: dict, args, ctx, device) -> dict:
    model.train(False)                                # eval mode: dropout off
    out = {}
    for name, data in splits.items():
        gen = torch.Generator().manual_seed(args.seed + 1)  # same batches every eval: comparable numbers
        losses = []
        for _ in range(args.eval_batches):
            x, y = data.batch(args.batch_size, args.seq_len, gen, device)
            with ctx:
                _, loss = model(x, y)
            losses.append(float(loss))
        out[name] = sum(losses) / len(losses)
    model.train()
    return out


def sample(model, encode, decode, prompt: str, args, ctx, device, eot_id) -> str:
    raw = model._orig_mod if hasattr(model, "_orig_mod") else model
    ids = encode(prompt) if (encode and prompt) else [eot_id if eot_id is not None else 0]
    ids = ids[-(raw.cfg.max_seq_len - 1):]
    n_new = min(args.sample_tokens, raw.cfg.max_seq_len - len(ids))
    raw.train(False)
    gen = torch.Generator(device=device).manual_seed(args.seed)
    with ctx:
        out = raw.generate(torch.tensor([ids], device=device), n_new, temperature=args.temperature,
                           top_k=args.top_k or None, generator=gen)
    raw.train()
    new = out[0, len(ids):].tolist()
    if eot_id is not None and eot_id in new:
        new = new[:new.index(eot_id)]
    return (prompt + decode(new)) if decode else " ".join(map(str, new))


# ---------------------------------------------------------------- checkpoints
def save_checkpoint(path: Path, raw_model, opt, scaler, step: int, best_val: float, args, gen) -> None:
    ckpt = {"model": raw_model.state_dict(), "optimizer": opt.state_dict(), "scaler": scaler.state_dict(),
            "step": step, "best_val": best_val, "model_config": asdict(raw_model.cfg),
            "train_args": {k: v for k, v in vars(args).items() if isinstance(v, (str, int, float, bool))},
            "rng": {"train_gen": gen.get_state(), "torch": torch.get_rng_state(),
                    "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else []}}
    tmp = path.with_name(path.name + ".tmp")
    torch.save(ckpt, tmp)
    os.replace(tmp, path)                             # atomic: a crash never leaves a half-written ckpt.pt


def load_checkpoint(path: Path) -> dict:
    # weights_only=True refuses arbitrary pickled objects; the checkpoint holds only tensors and plain types.
    return torch.load(path, map_location="cpu", weights_only=True)


# ---------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", required=True, help="folder with train.bin, val.bin and meta.json")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--resume", action="store_true", help="continue from OUT_DIR/ckpt.pt")
    p.add_argument("--sample-only", action="store_true", help="load OUT_DIR/ckpt.pt and print samples")
    g = p.add_argument_group("model (ignored with --resume: the checkpoint's config is used)")
    g.add_argument("--dim", type=int, default=288)
    g.add_argument("--n-layers", type=int, default=6)
    g.add_argument("--n-heads", type=int, default=6)
    g.add_argument("--n-kv-heads", type=int, default=None)
    g.add_argument("--seq-len", type=int, default=256)
    g.add_argument("--dropout", type=float, default=0.0)
    g = p.add_argument_group("training")
    g.add_argument("--batch-size", type=int, default=32)
    g.add_argument("--grad-accum", type=int, default=4)
    g.add_argument("--max-steps", type=int, default=5000)
    g.add_argument("--lr", type=float, default=5e-4)
    g.add_argument("--min-lr", type=float, default=None, help="default lr / 10")
    g.add_argument("--warmup-steps", type=int, default=200)
    g.add_argument("--lr-decay-steps", type=int, default=None, help="end of the cosine; default max-steps")
    g.add_argument("--weight-decay", type=float, default=0.1)
    g.add_argument("--beta1", type=float, default=0.9)
    g.add_argument("--beta2", type=float, default=0.95)
    g.add_argument("--grad-clip", type=float, default=1.0, help="0 = no clipping (the norm is still logged)")
    g.add_argument("--dtype", choices=("auto", "fp32", "bf16", "fp16"), default="auto")
    g.add_argument("--device", default="auto", help="auto, cpu, cuda, cuda:1, ...")
    g.add_argument("--compile", action="store_true", help="torch.compile (needs Triton; Linux GPUs)")
    g.add_argument("--seed", type=int, default=1337)
    g = p.add_argument_group("eval, logging, sampling")
    g.add_argument("--eval-every", type=int, default=250)
    g.add_argument("--eval-batches", type=int, default=50)
    g.add_argument("--log-every", type=int, default=10)
    g.add_argument("--prompt", default="")
    g.add_argument("--sample-tokens", type=int, default=200)
    g.add_argument("--temperature", type=float, default=0.8)
    g.add_argument("--top-k", type=int, default=50, help="0 = no top-k")
    return p


def check_args(a) -> None:
    for name in ("dim", "n_layers", "n_heads", "seq_len", "batch_size", "grad_accum", "max_steps",
                 "eval_every", "eval_batches", "log_every", "sample_tokens"):
        if getattr(a, name) < 1:
            raise ValueError(f"--{name.replace('_', '-')} must be >= 1")
    if a.warmup_steps < 0 or a.top_k < 0:
        raise ValueError("--warmup-steps and --top-k must be >= 0")
    for name in ("lr", "weight_decay", "grad_clip", "temperature"):
        v = getattr(a, name)
        if not math.isfinite(v) or v < 0:
            raise ValueError(f"--{name.replace('_', '-')} must be a finite number >= 0")
    if a.lr == 0:
        raise ValueError("--lr must be > 0")
    if not (0 <= a.beta1 < 1 and 0 <= a.beta2 < 1):
        raise ValueError("--beta1/--beta2 must be in [0, 1)")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        check_args(args)
        data_dir, out_dir = Path(args.data_dir), Path(args.out_dir)
        train_data, val_data = TokenData(data_dir / "train.bin"), TokenData(data_dir / "val.bin")
        if train_data.vocab_size != val_data.vocab_size:
            raise ValueError("train.bin and val.bin have different vocab sizes")
        ckpt_path = out_dir / "ckpt.pt"
        ckpt = None
        if args.resume or args.sample_only:
            if not ckpt_path.is_file():
                raise ValueError(f"no checkpoint at {ckpt_path}")
            ckpt = load_checkpoint(ckpt_path)
            cfg = ModelConfig(**ckpt["model_config"])
            args.seq_len = cfg.max_seq_len
        else:
            cfg = ModelConfig(vocab_size=train_data.vocab_size, dim=args.dim, n_layers=args.n_layers,
                              n_heads=args.n_heads, n_kv_heads=args.n_kv_heads, max_seq_len=args.seq_len,
                              dropout=args.dropout)
        if train_data.vocab_size > cfg.vocab_size:
            raise ValueError(f"data vocab {train_data.vocab_size} > model vocab {cfg.vocab_size}")
        for name, d in (("train", train_data), ("val", val_data)):
            if d.n <= args.seq_len:
                raise ValueError(f"{name} split has {d.n} tokens; need more than seq_len={args.seq_len}")
        device = pick_device(args.device)
        dtype = pick_dtype(args.dtype, device)
        if device.type != "cuda" and dtype == "fp16":
            raise ValueError("fp16 autocast with a GradScaler needs a CUDA GPU; use fp32 or bf16 on CPU")
    except (ValueError, OSError, TypeError, KeyError, RuntimeError, pickle.UnpicklingError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    torch.manual_seed(args.seed)
    if device.type == "cuda":
        torch.set_float32_matmul_precision("high")    # TF32 matmuls on Ampere+; no effect on a T4
    ptdtype = {"fp32": torch.float32, "bf16": torch.bfloat16, "fp16": torch.float16}[dtype]
    ctx = nullcontext() if dtype == "fp32" else torch.autocast(device_type=device.type, dtype=ptdtype)
    encode, decode = load_codec(data_dir)

    raw_model = Transformer(cfg).to(device)           # weights stay fp32; autocast handles low precision
    if ckpt is not None:
        raw_model.load_state_dict(ckpt["model"])
    if args.sample_only:
        print(sample(raw_model, encode, decode, args.prompt, args, ctx, device, train_data.eot_id))
        return 0

    min_lr = args.lr / 10 if args.min_lr is None else args.min_lr
    decay_steps = args.lr_decay_steps or args.max_steps
    opt, n_decay, n_no_decay = make_optimizer(raw_model, args.lr, args.weight_decay,
                                              (args.beta1, args.beta2), device)
    scaler = torch.amp.GradScaler(device.type, enabled=(dtype == "fp16"))
    gen = torch.Generator().manual_seed(args.seed)    # batch sampling RNG, saved in the checkpoint
    step, best_val = 0, float("inf")
    if ckpt is not None:
        opt.load_state_dict(ckpt["optimizer"])
        scaler.load_state_dict(ckpt["scaler"])
        step, best_val = ckpt["step"], ckpt["best_val"]
        gen.set_state(ckpt["rng"]["train_gen"])
        torch.set_rng_state(ckpt["rng"]["torch"])
        if device.type == "cuda" and ckpt["rng"]["cuda"]:
            torch.cuda.set_rng_state_all(ckpt["rng"]["cuda"])
        print(f"resumed from step {step} (best val {best_val:.4f})")
    start_step = step
    model = torch.compile(raw_model) if args.compile else raw_model

    out_dir.mkdir(parents=True, exist_ok=True)
    tokens_per_step = args.batch_size * args.seq_len * args.grad_accum
    print(f"model {raw_model.num_params():,} params | {dtype} on {device} | {tokens_per_step:,} tokens/step | "
          f"{n_decay} decayed / {n_no_decay} non-decayed tensors")
    log = (out_dir / "train_log.jsonl").open("a", encoding="utf-8")
    model.train()
    t_last, tokens_since = time.time(), 0
    try:
        while True:
            if step % args.eval_every == 0 or step == args.max_steps:
                losses = evaluate(model, {"train": train_data, "val": val_data}, args, ctx, device)
                print(f"step {step}: train {losses['train']:.4f} | val {losses['val']:.4f}")
                log.write(json.dumps({"step": step, "eval_loss": losses["val"],
                                      "train_eval_loss": losses["train"]}) + "\n")
                log.flush()
                if losses["val"] < best_val:
                    best_val = losses["val"]
                    torch.save(raw_model.state_dict(), out_dir / "best_model.pt")
                if step > start_step or ckpt is None:
                    save_checkpoint(ckpt_path, raw_model, opt, scaler, step, best_val, args, gen)
                if step > 0:
                    print("sample:", sample(model, encode, decode, args.prompt, args, ctx, device,
                                            train_data.eot_id).replace("\n", " ")[:300])
            if step >= args.max_steps:
                break

            lr = get_lr(step, args.lr, min_lr, args.warmup_steps, decay_steps)
            for group in opt.param_groups:
                group["lr"] = lr
            loss_sum = 0.0
            for _ in range(args.grad_accum):
                x, y = train_data.batch(args.batch_size, args.seq_len, gen, device)
                with ctx:
                    _, loss = model(x, y)
                    loss = loss / args.grad_accum     # average over micro-batches
                scaler.scale(loss).backward()
                loss_sum += float(loss.detach())
            scaler.unscale_(opt)                      # clip the true gradients, not the scaled ones
            grad_norm = float(torch.nn.utils.clip_grad_norm_(
                raw_model.parameters(), args.grad_clip if args.grad_clip > 0 else float("inf")))
            scaler.step(opt)                          # skipped automatically if fp16 grads overflowed
            scaler.update()
            opt.zero_grad(set_to_none=True)
            step += 1
            tokens_since += tokens_per_step

            if step % args.log_every == 0 or step == args.max_steps:
                dt = time.time() - t_last
                rec = {"step": step, "loss": loss_sum, "grad_norm": grad_norm, "lr": lr,
                       "tokens": step * tokens_per_step, "tok_per_s": tokens_since / max(dt, 1e-9)}
                log.write(json.dumps(rec) + "\n")
                log.flush()
                print(f"step {step} | loss {loss_sum:.4f} | grad norm {grad_norm:.3f} | lr {lr:.2e} | "
                      f"{rec['tok_per_s']:,.0f} tok/s")
                t_last, tokens_since = time.time(), 0
    finally:
        log.close()
    print(f"done: step {step}, best val {best_val:.4f}; checkpoint {ckpt_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
