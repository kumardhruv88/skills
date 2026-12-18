#!/usr/bin/env python3
"""Embed a JSONL file with a local sentence-transformers model and write {"id", "vector"} lines for embed_eval.py.

Optional helper: needs `pip install sentence-transformers` (Apache-2.0) and downloads the model from the
Hugging Face Hub on first use. --dry-run needs no dependencies and no network: it validates the input and
shows exactly what text (with prefix) would be embedded.

  # queries and documents usually need DIFFERENT prefixes or prompts: read the model card
  python embed_with_sentence_transformers.py --model intfloat/multilingual-e5-large \
      --input queries.jsonl --id-field qid --prefix "query: " --out e5.queries.jsonl
  python embed_with_sentence_transformers.py --model intfloat/multilingual-e5-large \
      --input corpus.jsonl --prefix "passage: " --out e5.docs.jsonl
  python embed_with_sentence_transformers.py --model Qwen/Qwen3-Embedding-0.6B \
      --input queries.jsonl --id-field qid --prompt-name query --out qwen3.queries.jsonl --dry-run

Exit codes: 0 = ok, 2 = usage/input error or missing dependency.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

MAX_FILE_BYTES = 500 * 1024 * 1024
MAX_ROWS = 1_000_000
MAX_TEXT_CHARS = 200_000


class InputError(ValueError):
    pass


def load_rows(path: str, id_field: str, text_field: str) -> list[tuple[str, str]]:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_FILE_BYTES:
            raise InputError(f"{path}: file too large")
        lines = p.read_text(encoding="utf-8-sig").splitlines()
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    rows, seen = [], set()
    for ln, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        if len(rows) >= MAX_ROWS:
            raise InputError(f"{path}: more than {MAX_ROWS} rows")
        try:
            o = json.loads(raw)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{ln}: invalid JSON ({e.msg})") from None
        if not isinstance(o, dict):
            raise InputError(f"{path}:{ln}: each line must be a JSON object")
        rid, text = o.get(id_field), o.get(text_field)
        if isinstance(rid, bool) or not isinstance(rid, (str, int)) or str(rid).strip() == "":
            raise InputError(f"{path}:{ln}: {id_field!r} must be a non-empty string or integer")
        if not isinstance(text, str) or not text.strip():
            raise InputError(f"{path}:{ln}: {text_field!r} must be a non-empty string")
        if len(text) > MAX_TEXT_CHARS:
            raise InputError(f"{path}:{ln}: text longer than {MAX_TEXT_CHARS} characters")
        if str(rid) in seen:
            raise InputError(f"{path}:{ln}: duplicate id {rid!r}")
        seen.add(str(rid))
        rows.append((str(rid), text))
    if not rows:
        raise InputError(f"{path}: no rows")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write embedding JSONL ({id, vector}) with sentence-transformers.")
    ap.add_argument("--model", required=True, help="Hugging Face model id or local path")
    ap.add_argument("--input", required=True, help="JSONL with an id field and a text field")
    ap.add_argument("--out", required=True)
    ap.add_argument("--id-field", default="id")
    ap.add_argument("--text-field", default="text")
    ap.add_argument("--prefix", default="", help='literal text prepended to every input, e.g. "query: "')
    ap.add_argument("--prompt-name", help="named prompt stored with the model (e.g. query), see its model card")
    ap.add_argument("--truncate-dim", type=int, help="Matryoshka truncation (only for models trained for it)")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--device", help="cpu, cuda, mps (default: auto)")
    ap.add_argument("--revision", help="pin a model revision (commit hash) for reproducible results")
    ap.add_argument("--trust-remote-code", action="store_true",
                    help="run model code from the Hub (some models need it); review that code first")
    ap.add_argument("--no-normalize", action="store_true", help="keep raw vectors (default: unit-normalise)")
    ap.add_argument("--dry-run", action="store_true", help="validate input and show the plan; no deps needed")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.batch_size < 1 or a.batch_size > 4096:
            raise InputError("--batch-size must be between 1 and 4096")
        if a.truncate_dim is not None and a.truncate_dim < 1:
            raise InputError("--truncate-dim must be positive")
        if a.prefix and a.prompt_name:
            raise InputError("use either --prefix or --prompt-name, not both")
        rows = load_rows(a.input, a.id_field, a.text_field)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    texts = [a.prefix + t for _, t in rows]
    if a.dry_run:
        plan = {"model": a.model, "rows": len(rows), "out": a.out, "prefix": a.prefix, "prompt_name": a.prompt_name,
                "truncate_dim": a.truncate_dim, "normalize": not a.no_normalize, "revision": a.revision,
                "trust_remote_code": a.trust_remote_code, "first_input": texts[0][:200]}
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0
    try:
        from sentence_transformers import SentenceTransformer  # lazy: only needed for a real run
    except ImportError:
        print("error: sentence-transformers is not installed (pip install sentence-transformers); "
              "use --dry-run to check inputs without it", file=sys.stderr)
        return 2
    kwargs = {"truncate_dim": a.truncate_dim, "trust_remote_code": a.trust_remote_code}
    if a.revision:
        kwargs["revision"] = a.revision
    if a.device:
        kwargs["device"] = a.device
    model = SentenceTransformer(a.model, **kwargs)
    enc = {"batch_size": a.batch_size, "normalize_embeddings": not a.no_normalize, "show_progress_bar": False}
    if a.prompt_name:
        enc["prompt_name"] = a.prompt_name
    vecs = model.encode(texts, **enc)
    out_lines = []
    for (rid, _), v in zip(rows, vecs):
        values = [round(float(x), 6) for x in v]
        if not all(math.isfinite(x) for x in values):
            print(f"error: non-finite value in the vector for {rid!r}; nothing written", file=sys.stderr)
            return 2
        out_lines.append(json.dumps({"id": rid, "vector": values}) + "\n")
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(out_lines)
    print(f"wrote {len(rows)} vectors of dimension {len(vecs[0])} to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
