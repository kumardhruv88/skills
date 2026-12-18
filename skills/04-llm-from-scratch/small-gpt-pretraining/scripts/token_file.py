#!/usr/bin/env python3
"""Inspect and validate token files, and plan a pretraining run (standard library only).

Token file format (written by assets/prepare_data.py, read by assets/train.py), little-endian:
  bytes 0-7    magic b"TOKBIN\\0\\0"
  bytes 8-11   uint32 version (1)
  bytes 12-15  uint32 itemsize: 2 (uint16 tokens, vocab <= 65536) or 4 (uint32)
  bytes 16-19  uint32 vocab_size
  bytes 20-23  uint32 end-of-text token id (0xFFFFFFFF = none)
  bytes 24-31  uint64 number of tokens
  then the tokens, num_tokens * itemsize bytes.

Subcommands:
  inspect FILE [--vocab-size V]              header, size check, max token id < vocab, documents (EOT count)
  plan --train FILE [--val FILE] --params N --batch-size B --seq-len T [--grad-accum G] --steps S
       [--tokens-per-sec X] [--max-epochs 10]
       tokens per step, total tokens, epochs over the train split, tokens/parameter, 6*N*D FLOPs, time
  plan --train-tokens N ...                   plan before you have prepared the data
Exit codes: 0 ok, 1 invalid file or a plan that will not work, 2 usage error / unreadable file. --json.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from array import array
from pathlib import Path

MAGIC = b"TOKBIN\x00\x00"
VERSION = 1
HEADER = struct.Struct("<8sIIIIQ")          # 32 bytes
NO_EOT = 0xFFFFFFFF
TYPECODES = {2: "H", 4: "I"}
CHUNK_TOKENS = 1 << 20
CHINCHILLA_TOKENS_PER_PARAM = 20


class TokenFileError(ValueError):
    """The file exists but is not a valid token file (exit 1)."""


def itemsize_for(vocab_size: int) -> int:
    if vocab_size < 1 or vocab_size > 2 ** 32 - 1:
        raise ValueError("vocab_size must be between 1 and 2**32 - 1")
    return 2 if vocab_size <= 2 ** 16 else 4


def pack_header(itemsize: int, vocab_size: int, eot_id: int | None, num_tokens: int) -> bytes:
    if itemsize not in TYPECODES:
        raise ValueError("itemsize must be 2 or 4")
    return HEADER.pack(MAGIC, VERSION, itemsize, vocab_size, NO_EOT if eot_id is None else eot_id, num_tokens)


def read_header(path: Path) -> dict:
    """Parse and check the header against the file size. Raises OSError or TokenFileError."""
    size = path.stat().st_size
    with path.open("rb") as f:
        raw = f.read(HEADER.size)
    if len(raw) < HEADER.size:
        raise TokenFileError(f"file is {size} bytes, smaller than the {HEADER.size}-byte header")
    magic, version, itemsize, vocab, eot, n = HEADER.unpack(raw)
    if magic != MAGIC:
        raise TokenFileError(f"bad magic {magic!r}: not a token file from prepare_data.py")
    if version != VERSION:
        raise TokenFileError(f"unsupported version {version}")
    if itemsize not in TYPECODES:
        raise TokenFileError(f"itemsize {itemsize} is not 2 or 4")
    if vocab < 1:
        raise TokenFileError("vocab_size is 0")
    if itemsize == 2 and vocab > 2 ** 16:
        raise TokenFileError(f"vocab_size {vocab} does not fit uint16 tokens")
    expected = HEADER.size + n * itemsize
    if size != expected:
        raise TokenFileError(f"file is {size} bytes but the header says {n} tokens x {itemsize} bytes "
                             f"+ {HEADER.size} = {expected} (truncated or still being written?)")
    return {"path": str(path), "version": version, "dtype": "uint16" if itemsize == 2 else "uint32",
            "itemsize": itemsize, "vocab_size": vocab, "eot_id": None if eot == NO_EOT else eot,
            "num_tokens": n, "bytes": size}


def iter_tokens(path: Path, header: dict):
    """Yield arrays of token ids, chunk by chunk (constant memory)."""
    with path.open("rb") as f:
        f.seek(HEADER.size)
        remaining = header["num_tokens"]
        while remaining:
            take = min(remaining, CHUNK_TOKENS)
            chunk = array(TYPECODES[header["itemsize"]])
            chunk.frombytes(f.read(take * header["itemsize"]))
            if sys.byteorder == "big":
                chunk.byteswap()
            remaining -= take
            yield chunk


def inspect_file(path: Path, vocab_override: int | None = None) -> dict:
    header = read_header(path)
    vocab = vocab_override or header["vocab_size"]
    eot = header["eot_id"]
    max_id, min_id, eot_count = -1, None, 0
    for chunk in iter_tokens(path, header):
        if chunk:
            max_id = max(max_id, max(chunk))
            lo = min(chunk)
            min_id = lo if min_id is None else min(min_id, lo)
            if eot is not None:
                eot_count += chunk.count(eot)
    problems = []
    if header["num_tokens"] == 0:
        problems.append("file has no tokens")
    if max_id >= vocab:
        problems.append(f"max token id {max_id} >= vocab_size {vocab}: embedding lookup will fail or "
                        "the tokenizer and model disagree")
    if eot is not None and eot >= vocab:
        problems.append(f"eot_id {eot} >= vocab_size {vocab}")
    if vocab_override and vocab_override < header["vocab_size"]:
        problems.append(f"--vocab-size {vocab_override} is smaller than the header's {header['vocab_size']}")
    result = dict(header, checked_vocab_size=vocab, max_token_id=max_id, min_token_id=min_id,
                  eot_count=eot_count if eot is not None else None, problems=problems, ok=not problems)
    return result


def plan(train_tokens: int, val_tokens: int | None, params: int, batch_size: int, seq_len: int,
         grad_accum: int, steps: int, tokens_per_sec: float | None = None, max_epochs: float = 10.0) -> dict:
    tokens_per_step = batch_size * seq_len * grad_accum
    total = tokens_per_step * steps
    epochs = total / train_tokens if train_tokens else math.inf
    ratio = total / params
    problems, notes = [], []
    if train_tokens < seq_len + 1:
        problems.append(f"train split has {train_tokens} tokens, fewer than seq_len + 1 = {seq_len + 1}")
    if val_tokens is not None and val_tokens < seq_len + 1:
        problems.append(f"val split has {val_tokens} tokens, fewer than seq_len + 1 = {seq_len + 1}")
    if val_tokens is None:
        notes.append("no val split given: you cannot see overfitting without one")
    if epochs > max_epochs:
        problems.append(f"{epochs:.1f} epochs over the train split (> {max_epochs:g}): the model will memorise; "
                        "use more data, fewer steps or a smaller model")
    elif epochs > 1:
        notes.append(f"{epochs:.2f} epochs: a few repeats are fine, watch val loss for overfitting")
    if ratio < CHINCHILLA_TOKENS_PER_PARAM:
        notes.append(f"{ratio:.1f} tokens/parameter is below the ~{CHINCHILLA_TOKENS_PER_PARAM} compute-optimal "
                     "ratio (Chinchilla): the model is under-trained for its size; fine for a quick experiment")
    else:
        notes.append(f"{ratio:.1f} tokens/parameter (Chinchilla compute-optimal is ~{CHINCHILLA_TOKENS_PER_PARAM}; "
                     "small models keep improving well beyond it)")
    out = {"tokens_per_step": tokens_per_step, "total_tokens": total, "train_tokens": train_tokens,
           "val_tokens": val_tokens, "params": params, "epochs": epochs, "tokens_per_param": ratio,
           "train_flops_6nd": 6 * params * total, "problems": problems, "notes": notes, "ok": not problems}
    if tokens_per_sec:
        out["hours"] = total / tokens_per_sec / 3600
    return out


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_in = sub.add_parser("inspect", help="validate a token file")
    p_in.add_argument("file")
    p_in.add_argument("--vocab-size", type=_positive_int, help="model vocab size to check token ids against")
    p_pl = sub.add_parser("plan", help="tokens, epochs and time for a planned run")
    src = p_pl.add_mutually_exclusive_group(required=True)
    src.add_argument("--train", help="train token file")
    src.add_argument("--train-tokens", type=_positive_int)
    p_pl.add_argument("--val", help="val token file")
    p_pl.add_argument("--params", type=_positive_int, required=True, help="model parameters (param_count.py)")
    p_pl.add_argument("--batch-size", type=_positive_int, required=True)
    p_pl.add_argument("--seq-len", type=_positive_int, required=True)
    p_pl.add_argument("--grad-accum", type=_positive_int, default=1)
    p_pl.add_argument("--steps", type=_positive_int, required=True)
    p_pl.add_argument("--tokens-per-sec", type=_positive_float, help="measured throughput, for a time estimate")
    p_pl.add_argument("--max-epochs", type=_positive_float, default=10.0)
    for p in (p_in, p_pl):
        p.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "inspect":
            result = inspect_file(Path(args.file), args.vocab_size)
        else:
            headers = {}
            for name in ("train", "val"):
                if getattr(args, name):
                    headers[name] = read_header(Path(getattr(args, name)))
            if len(headers) == 2 and (headers["train"]["vocab_size"] != headers["val"]["vocab_size"]
                                      or headers["train"]["itemsize"] != headers["val"]["itemsize"]):
                raise TokenFileError("train and val files have different vocab sizes or dtypes")
            train_tokens = headers["train"]["num_tokens"] if "train" in headers else args.train_tokens
            val_tokens = headers["val"]["num_tokens"] if "val" in headers else None
            result = plan(train_tokens, val_tokens, args.params, args.batch_size, args.seq_len,
                          args.grad_accum, args.steps, args.tokens_per_sec, args.max_epochs)
    except TokenFileError as exc:
        if args.json:
            print(json.dumps({"ok": False, "problems": [str(exc)]}, indent=2))
        else:
            print(f"INVALID  {exc}")
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.cmd == "inspect":
        r = result
        print(f"{'OK' if r['ok'] else 'INVALID'}  {r['path']}: {r['num_tokens']:,} tokens ({r['dtype']}), "
              f"vocab {r['vocab_size']}, max id {r['max_token_id']}, eot {r['eot_id']}"
              + (f" x {r['eot_count']:,} (~documents)" if r["eot_count"] is not None else ""))
        for p in r["problems"]:
            print(f"  - {p}")
    else:
        r = result
        print(f"{'OK' if r['ok'] else 'PROBLEM'}  {r['tokens_per_step']:,} tokens/step x {args.steps:,} steps "
              f"= {r['total_tokens']:,} tokens")
        print(f"  train {r['train_tokens']:,} tokens -> {r['epochs']:.2f} epochs; "
              f"val {r['val_tokens'] if r['val_tokens'] is not None else 'n/a'}")
        print(f"  {r['tokens_per_param']:.1f} tokens/parameter; ~{r['train_flops_6nd']:.3g} training FLOPs (6ND)")
        if "hours" in r:
            print(f"  ~{r['hours']:.2f} h ({r['hours'] * 60:.0f} min) at {args.tokens_per_sec:,.0f} tokens/s")
        for p in r["problems"]:
            print(f"  - problem: {p}")
        for n in r["notes"]:
            print(f"  - {n}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
