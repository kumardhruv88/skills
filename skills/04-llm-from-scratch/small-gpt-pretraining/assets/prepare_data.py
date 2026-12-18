#!/usr/bin/env python3
"""Tokenise text ONCE into train/val token files for train.py (streams; constant memory).

Input:  .txt files whose documents are separated by a marker (TinyStories uses "<|endoftext|>"),
        or .jsonl files with one {"text": ...} object per line.
Output: OUT_DIR/train.bin, OUT_DIR/val.bin (header + uint16/uint32 tokens, see scripts/token_file.py)
        and OUT_DIR/meta.json (tokenizer, vocab size, end-of-text id, counts). The .bin files are data:
        keep them out of git.

Tokenizers:
  byte  standard library only: UTF-8 bytes 0-255 + end-of-text id 256 (vocab 257). Good for tests and tiny
        runs; sequences are ~4x longer than with BPE.
  hf    a local Hugging Face `tokenizers` tokenizer.json (e.g. from the bpe-tokenizer-training skill):
        pip install tokenizers. No network access.

Every document gets the end-of-text id appended, so the model learns where stories end.

    python prepare_data.py --input TinyStories-train.txt --val-input TinyStories-valid.txt \
        --tokenizer hf --tokenizer-file tokenizer.json --out-dir data/tinystories
    python prepare_data.py --input corpus.jsonl --val-fraction 0.01 --tokenizer byte --out-dir data/mine
Exit codes: 0 ok, 1 no documents or an empty split, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import struct
import sys
from array import array
from pathlib import Path

MAGIC = b"TOKBIN\x00\x00"            # keep in sync with scripts/token_file.py and train.py
VERSION = 1
HEADER = struct.Struct("<8sIIIIQ")
NO_EOT = 0xFFFFFFFF
READ_CHARS = 1 << 20


class ByteTokenizer:
    vocab_size = 257
    eot_id = 256

    def encode(self, text: str) -> list[int]:
        return list(text.encode("utf-8"))

    def decode(self, ids) -> str:
        return bytes(i for i in ids if i < 256).decode("utf-8", errors="replace")


class HFTokenizer:
    def __init__(self, path: str, eot_token: str | None):
        try:
            from tokenizers import Tokenizer
        except ImportError:
            raise ValueError("--tokenizer hf needs the `tokenizers` package: pip install tokenizers") from None
        self.tok = Tokenizer.from_file(path)
        self.vocab_size = self.tok.get_vocab_size(with_added_tokens=True)
        self.eot_id = None
        if eot_token:
            self.eot_id = self.tok.token_to_id(eot_token)
            if self.eot_id is None:
                raise ValueError(f"end-of-text token {eot_token!r} is not in the tokenizer; "
                                 "pass --eot-token with the right string, or --eot-token '' for none")

    def encode(self, text: str) -> list[int]:
        return self.tok.encode(text, add_special_tokens=False).ids

    def decode(self, ids) -> str:
        return self.tok.decode(list(ids))


class TokenWriter:
    """Writes header + tokens to PATH.tmp, then renames, so a crash never leaves a half file named PATH."""

    def __init__(self, path: Path, itemsize: int, vocab_size: int, eot_id: int | None):
        self.path, self.tmp = path, path.with_name(path.name + ".tmp")
        self.typecode = "H" if itemsize == 2 else "I"
        self.itemsize, self.vocab_size, self.eot_id = itemsize, vocab_size, eot_id
        self.count = 0
        self.f = self.tmp.open("wb")
        self.f.write(b"\x00" * HEADER.size)               # placeholder until the count is known

    def write(self, ids: list[int]) -> None:
        if not ids:
            return
        if max(ids) >= self.vocab_size or min(ids) < 0:
            raise ValueError(f"token id out of range [0, {self.vocab_size})")
        arr = array(self.typecode, ids)
        if sys.byteorder == "big":
            arr.byteswap()                                # the format is little-endian
        self.f.write(arr.tobytes())
        self.count += len(ids)

    def close(self) -> None:
        self.f.seek(0)
        self.f.write(HEADER.pack(MAGIC, VERSION, self.itemsize, self.vocab_size,
                                 NO_EOT if self.eot_id is None else self.eot_id, self.count))
        self.f.close()
        os.replace(self.tmp, self.path)

    def abort(self) -> None:
        self.f.close()
        self.tmp.unlink(missing_ok=True)


def iter_documents(path: Path, separator: str, text_field: str):
    """Yield stripped, non-empty documents from a .txt (separator-delimited) or .jsonl file."""
    if path.suffix.lower() == ".jsonl":
        with path.open("r", encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
                text = obj.get(text_field) if isinstance(obj, dict) else None
                if not isinstance(text, str):
                    raise ValueError(f"{path}:{lineno}: no string field {text_field!r}")
                if text.strip():
                    yield text.strip()
        return
    if not separator:
        raise ValueError("--separator must not be empty")
    buf = ""
    with path.open("r", encoding="utf-8") as f:
        while True:
            chunk = f.read(READ_CHARS)
            if not chunk:
                break
            buf += chunk
            *docs, buf = buf.split(separator)             # the last piece may be incomplete
            for doc in docs:
                if doc.strip():
                    yield doc.strip()
    if buf.strip():
        yield buf.strip()


def prepare(inputs: list[Path], val_inputs: list[Path], out_dir: Path, tokenizer, tokenizer_name: str,
            tokenizer_file: str | None, val_fraction: float, seed: int, separator: str, text_field: str,
            max_docs: int | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    itemsize = 2 if tokenizer.vocab_size <= 2 ** 16 else 4
    writers = {s: TokenWriter(out_dir / f"{s}.bin", itemsize, tokenizer.vocab_size, tokenizer.eot_id)
               for s in ("train", "val")}
    docs = {"train": 0, "val": 0}
    rng = random.Random(seed)
    eot = [] if tokenizer.eot_id is None else [tokenizer.eot_id]
    try:
        sources = [(p, None) for p in inputs] + [(p, "val") for p in val_inputs]
        for path, forced in sources:
            seen = 0
            for doc in iter_documents(path, separator, text_field):
                if max_docs is not None and seen >= max_docs:
                    break
                seen += 1
                if forced:
                    split = forced
                elif val_inputs:
                    split = "train"
                else:
                    split = "val" if rng.random() < val_fraction else "train"
                writers[split].write(tokenizer.encode(doc) + eot)
                docs[split] += 1
    except BaseException:
        for w in writers.values():
            w.abort()
        raise
    for w in writers.values():
        w.close()
    meta = {"format": "TOKBIN v1", "tokenizer": tokenizer_name, "tokenizer_file": tokenizer_file,
            "vocab_size": tokenizer.vocab_size, "eot_id": tokenizer.eot_id,
            "dtype": "uint16" if itemsize == 2 else "uint32",
            "train_tokens": writers["train"].count, "val_tokens": writers["val"].count,
            "train_docs": docs["train"], "val_docs": docs["val"],
            "inputs": [p.name for p in inputs], "val_inputs": [p.name for p in val_inputs],
            "val_fraction": None if val_inputs else val_fraction, "seed": seed}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--input", nargs="+", required=True, help=".txt or .jsonl files for training")
    parser.add_argument("--val-input", nargs="*", default=[], help="separate validation files (else split)")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--tokenizer", choices=("byte", "hf"), default="byte")
    parser.add_argument("--tokenizer-file", help="tokenizer.json for --tokenizer hf")
    parser.add_argument("--eot-token", default="<|endoftext|>", help="hf: end-of-text token string ('' = none)")
    parser.add_argument("--separator", default="<|endoftext|>", help="document separator in .txt files")
    parser.add_argument("--text-field", default="text", help="field name in .jsonl files")
    parser.add_argument("--val-fraction", type=float, default=0.005, help="share of documents for val")
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument("--max-docs", type=int, help="use at most this many documents per input file (quick experiments)")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        inputs = [Path(p) for p in args.input]
        val_inputs = [Path(p) for p in args.val_input]
        for p in inputs + val_inputs:
            if not p.is_file():
                raise ValueError(f"input not found: {p}")
        if not 0.0 < args.val_fraction < 1.0:
            raise ValueError("--val-fraction must be between 0 and 1")
        if args.max_docs is not None and args.max_docs < 1:
            raise ValueError("--max-docs must be >= 1")
        if args.tokenizer == "hf":
            if not args.tokenizer_file or not Path(args.tokenizer_file).is_file():
                raise ValueError("--tokenizer hf needs --tokenizer-file pointing to a tokenizer.json")
            tokenizer = HFTokenizer(args.tokenizer_file, args.eot_token or None)
        else:
            tokenizer = ByteTokenizer()
        meta = prepare(inputs, val_inputs, Path(args.out_dir), tokenizer, args.tokenizer, args.tokenizer_file,
                       args.val_fraction, args.seed, args.separator, args.text_field, args.max_docs)
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    problems = [f"{s} split is empty" for s in ("train", "val") if meta[f"{s}_tokens"] == 0]
    meta["problems"] = problems
    if args.json:
        print(json.dumps(meta, indent=2))
    else:
        print(f"train: {meta['train_docs']:,} docs, {meta['train_tokens']:,} tokens; "
              f"val: {meta['val_docs']:,} docs, {meta['val_tokens']:,} tokens; "
              f"vocab {meta['vocab_size']} ({meta['dtype']}) -> {args.out_dir}")
        for p in problems:
            print(f"  - problem: {p} (add data, raise --val-fraction or pass --val-input)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
