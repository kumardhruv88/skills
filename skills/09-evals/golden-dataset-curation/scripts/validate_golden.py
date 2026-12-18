#!/usr/bin/env python3
"""Validate a golden (evaluation) dataset in JSONL before you trust any score computed on it.

Each line is one case. Required fields: id, input. Recommended: expected (reference answer) or
expected_behavior (rubric text), tags (list), source, split. With --rag, also: reference_contexts (list of
strings) and/or relevant_doc_ids (list), plus answerable (bool, default true).

Checks
  errors    bad JSON, missing/empty required fields, duplicate ids, exact duplicate inputs, same input in two
            splits (leakage), relevant_doc_ids missing from --corpus, answerable case with no reference
  warnings  near-duplicate inputs (token Jaccard >= --near-dup), PII-looking values (email, phone, card
            numbers), no negative/unanswerable cases (--rag), reference answer poorly supported by its
            contexts (--rag), tag imbalance, tiny dataset
Stats: counts per tag/split, input length percentiles.

Usage: python validate_golden.py golden.jsonl [--rag] [--corpus corpus.jsonl] [--near-dup 0.9] [--json]
Exit codes: 0 = no errors, 1 = errors, 2 = usage error.
"""

import argparse
import json
import re
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

TOKEN = re.compile(r"[a-z0-9]+")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?<!\d)(\+?\d[\d ().-]{8,}\d)(?!\d)")
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
SAFE_EMAIL_DOMAINS = (".example", "example.com", "example.org", "example.net", ".test", ".invalid")


def norm(text):
    return " ".join(TOKEN.findall(str(text).lower()))


def jaccard(a, b):
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / len(sa | sb) if sa | sb else 1.0


def luhn_ok(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
        alt = not alt
    return total % 10 == 0


def pii_hits(text):
    hits = []
    for m in EMAIL.finditer(text):
        if not m.group(0).lower().endswith(SAFE_EMAIL_DOMAINS):
            hits.append("email")
    for m in CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            hits.append("card-number")
    if PHONE.search(text) and "card-number" not in hits:
        hits.append("phone")
    return sorted(set(hits))


def pct(sorted_vals, q):
    return sorted_vals[int(round(q * (len(sorted_vals) - 1)))]


def support(answer, contexts):
    a = set(norm(answer).split())
    c = set(norm(" ".join(contexts)).split())
    return len(a & c) / len(a) if a else 1.0


def validate(lines, rag=False, corpus_ids=None, near_dup=0.9):
    errors, warnings, rows = [], [], []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            errors.append(f"line {n}: invalid JSON ({e.msg})")
            continue
        if not isinstance(row, dict):
            errors.append(f"line {n}: each line must be a JSON object")
            continue
        row["_line"] = n
        rows.append(row)

    ids = Counter(str(r.get("id", "")).strip() for r in rows)
    for r in rows:
        where = f"line {r['_line']} (id={r.get('id')!r})"
        for field in ("id", "input"):
            if not str(r.get(field, "")).strip():
                errors.append(f"{where}: missing or empty '{field}'")
        if not (str(r.get("expected", "")).strip() or str(r.get("expected_behavior", "")).strip()):
            if not (rag and r.get("answerable") is False):
                warnings.append(f"{where}: no 'expected' or 'expected_behavior'; what does a pass look like?")
        text = " ".join(str(r.get(k, "")) for k in ("input", "expected", "expected_behavior"))
        for hit in pii_hits(text):
            warnings.append(f"{where}: possible PII ({hit}); anonymise or use .example data")
        if rag:
            answerable = r.get("answerable", True)
            ctxs = r.get("reference_contexts") or []
            docs = r.get("relevant_doc_ids") or []
            if answerable and not ctxs and not docs:
                errors.append(f"{where}: answerable RAG case needs reference_contexts or relevant_doc_ids")
            if corpus_ids is not None:
                missing = [d for d in docs if d not in corpus_ids]
                if missing:
                    errors.append(f"{where}: relevant_doc_ids not in corpus: {missing}")
            if answerable and ctxs and r.get("expected"):
                s = support(r["expected"], ctxs)
                if s < 0.5:
                    warnings.append(f"{where}: only {s:.0%} of the reference answer's words appear in its contexts; "
                                    "is the answer grounded?")
    for i, c in ids.items():
        if i and c > 1:
            errors.append(f"duplicate id {i!r} ({c} rows)")

    by_text = {}
    for r in rows:
        by_text.setdefault(norm(r.get("input", "")), []).append(r)
    for text, group in by_text.items():
        if text and len(group) > 1:
            splits = {str(g.get("split", "")) for g in group}
            ids_ = [g.get("id") for g in group]
            if len(splits - {""}) > 1:
                errors.append(f"leakage: same input in splits {sorted(splits)}: ids {ids_}")
            else:
                errors.append(f"exact duplicate input: ids {ids_}")
    uniq = [(t, g[0].get("id")) for t, g in by_text.items() if t]
    if len(uniq) <= 3000:  # O(n^2); skip on very large sets
        for (ta, ia), (tb, ib) in combinations(uniq, 2):
            if jaccard(ta, tb) >= near_dup:
                warnings.append(f"near-duplicate inputs: {ia!r} ~ {ib!r}")

    tags = Counter(t for r in rows for t in (r.get("tags") or []))
    splits = Counter(str(r.get("split", "unspecified")) for r in rows)
    lengths = sorted(len(str(r.get("input", "")).split()) for r in rows) or [0]
    if rag and rows and not any(r.get("answerable") is False for r in rows):
        warnings.append("no unanswerable cases (answerable: false); add some to test refusals/hallucination")
    if len(rows) < 30:
        warnings.append(f"only {len(rows)} cases; confidence intervals will be wide (aim for 50-200+ per slice)")
    if tags and max(tags.values()) > 0.6 * len(rows) and len(tags) > 1:
        top = tags.most_common(1)[0]
        warnings.append(f"tag imbalance: {top[0]!r} is {top[1]}/{len(rows)} cases")
    stats = {"cases": len(rows), "tags": dict(tags.most_common()), "splits": dict(splits),
             "input_words": {"p50": pct(lengths, 0.5), "p90": pct(lengths, 0.9), "max": lengths[-1]}}
    return errors, warnings, stats


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate a golden evaluation dataset (JSONL).")
    ap.add_argument("dataset")
    ap.add_argument("--rag", action="store_true", help="also apply RAG-specific checks")
    ap.add_argument("--corpus", help="JSONL corpus with an 'id' per document, to check relevant_doc_ids")
    ap.add_argument("--near-dup", type=float, default=0.9)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        lines = Path(a.dataset).read_text(encoding="utf-8").splitlines()
        corpus_ids = None
        if a.corpus:
            corpus_ids = {str(json.loads(l)["id"]) for l in Path(a.corpus).read_text(encoding="utf-8").splitlines() if l.strip()}
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    errors, warnings, stats = validate(lines, a.rag, corpus_ids, a.near_dup)
    if a.json:
        print(json.dumps({"errors": errors, "warnings": warnings, "stats": stats}, indent=2))
    else:
        for e in errors:
            print("ERROR  ", e)
        for w in warnings:
            print("WARN   ", w)
        print(f"\n{stats['cases']} case(s); {len(errors)} error(s), {len(warnings)} warning(s)")
        print("tags:", stats["tags"] or "-", "| splits:", stats["splits"], "| input words:", stats["input_words"])
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
