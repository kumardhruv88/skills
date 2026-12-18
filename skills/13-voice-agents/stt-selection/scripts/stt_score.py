#!/usr/bin/env python3
"""Score speech-to-text systems against reference transcripts: WER, CER, error types, keywords, hallucinations.

Input: JSONL, one utterance per line. Each line has a reference and one or more system outputs:

    {"id": "u1", "lang": "en", "ref": "book a table for four at 7 pm",
     "hyps": {"faster-whisper-small": "book a table for 4 at 7 pm", "vosk-small": "book a cable for four"},
     "keywords": ["four", "7 pm"]}

- `ref: ""` marks a silence/noise clip. Any non-empty output there counts as a hallucination.
- `keywords` (optional) are phrases that must be transcribed exactly (numbers, names, IDs).

Usage:
    python stt_score.py results.jsonl [--json] [--max-wer 0.15 --system NAME] [--no-normalize]

WER is corpus-level (total edits / total reference words), not an average of per-utterance rates.
CER counts characters of the normalized text, spaces included (the same convention as jiwer).
Normalization: Unicode NFKC, lowercase (casefold), apostrophes removed, other punctuation and symbols
replaced by spaces, whitespace collapsed. Combining marks are kept, so Indic and other scripts survive.
Numbers are NOT converted ("4" != "four"): decide your convention and apply it to the references.

Exit codes: 0 ok, 1 the --max-wer gate failed, 2 bad input. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

APOSTROPHES = {"'", "\u2019", "\u02bc"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    out = []
    for ch in text:
        if ch in APOSTROPHES:
            continue
        cat = unicodedata.category(ch)
        out.append(" " if cat[0] in ("P", "S", "Z", "C") else ch)
    return " ".join("".join(out).split())


def align(ref: list, hyp: list) -> tuple[int, int, int]:
    """Return (substitutions, deletions, insertions) of a minimum-edit alignment."""
    n, m = len(ref), len(hyp)
    # cost and backpointer tables; prefer substitution, then deletion, then insertion on ties
    dist = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dist[i][0] = i
    for j in range(1, m + 1):
        dist[0][j] = j
    for i in range(1, n + 1):
        ri = ref[i - 1]
        row, prev = dist[i], dist[i - 1]
        for j in range(1, m + 1):
            if ri == hyp[j - 1]:
                row[j] = prev[j - 1]
            else:
                row[j] = 1 + min(prev[j - 1], prev[j], row[j - 1])
    s = d = ins = 0
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1] and dist[i][j] == dist[i - 1][j - 1]:
            i, j = i - 1, j - 1
        elif i > 0 and j > 0 and dist[i][j] == dist[i - 1][j - 1] + 1:
            s += 1
            i, j = i - 1, j - 1
        elif i > 0 and dist[i][j] == dist[i - 1][j] + 1:
            d += 1
            i -= 1
        else:
            ins += 1
            j -= 1
    return s, d, ins


def _contains(tokens: list[str], phrase: list[str]) -> bool:
    k = len(phrase)
    return k > 0 and any(tokens[i:i + k] == phrase for i in range(len(tokens) - k + 1))


def load(path: Path) -> list[dict]:
    rows = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
        if not isinstance(row, dict) or not isinstance(row.get("ref"), str):
            raise ValueError(f"{path}:{lineno}: needs a string 'ref'")
        hyps = row.get("hyps")
        if not isinstance(hyps, dict) or not hyps or not all(isinstance(k, str) and isinstance(v, str) for k, v in hyps.items()):
            raise ValueError(f"{path}:{lineno}: 'hyps' must be a non-empty object of system -> string")
        kws = row.get("keywords", [])
        if not isinstance(kws, list) or not all(isinstance(k, str) for k in kws):
            raise ValueError(f"{path}:{lineno}: 'keywords' must be a list of strings")
        rows.append(row)
    if not rows:
        raise ValueError(f"{path}: no utterances")
    return rows


def _empty_acc() -> dict:
    return {"utts": 0, "ref_words": 0, "S": 0, "D": 0, "I": 0, "ref_chars": 0, "char_edits": 0,
            "silence_clips": 0, "hallucinations": 0, "kw_total": 0, "kw_hit": 0, "missing": 0}


def score(rows: list[dict], do_norm: bool = True) -> dict:
    norm = normalize if do_norm else (lambda t: " ".join(t.split()))
    systems = sorted({name for r in rows for name in r["hyps"]})
    acc: dict = defaultdict(_empty_acc)  # key: (system, lang)
    for r in rows:
        ref = norm(r["ref"])
        lang = str(r.get("lang") or "unlabeled")
        for name in systems:
            for key in ((name, "ALL"), (name, lang)):
                a = acc[key]
                if name not in r["hyps"]:
                    a["missing"] += 1
                    continue
                hyp = norm(r["hyps"][name])
                a["utts"] += 1
                if not ref:
                    a["silence_clips"] += 1
                    a["hallucinations"] += bool(hyp)
                    continue
                rw, hw = ref.split(), hyp.split()
                s, d, i = align(rw, hw)
                a["ref_words"] += len(rw)
                a["S"] += s
                a["D"] += d
                a["I"] += i
                cs, cd, ci = align(list(ref), list(hyp))
                a["ref_chars"] += len(ref)
                a["char_edits"] += cs + cd + ci
                for kw in r.get("keywords", []):
                    phrase = norm(kw).split()
                    if phrase:
                        a["kw_total"] += 1
                        a["kw_hit"] += _contains(hw, phrase)
    langs = {k[1] for k in acc if k[1] != "ALL"}
    results = []
    for (name, lang), a in sorted(acc.items(), key=lambda kv: (kv[0][0], kv[0][1] != "ALL", kv[0][1])):
        if lang != "ALL" and len(langs) == 1:
            continue  # a single language: its row would duplicate ALL
        edits = a["S"] + a["D"] + a["I"]
        results.append({
            "system": name, "lang": lang, "utterances": a["utts"], "missing": a["missing"],
            "wer": round(edits / a["ref_words"], 4) if a["ref_words"] else None,
            "cer": round(a["char_edits"] / a["ref_chars"], 4) if a["ref_chars"] else None,
            "sub": a["S"], "del": a["D"], "ins": a["I"], "ref_words": a["ref_words"],
            "keyword_recall": round(a["kw_hit"] / a["kw_total"], 4) if a["kw_total"] else None,
            "silence_clips": a["silence_clips"], "hallucinations": a["hallucinations"],
        })
    return {"systems": systems, "results": results}


def render(report: dict) -> str:
    head = f"{'system':<26}{'lang':<7}{'n':>5}{'WER':>8}{'CER':>8}{'S/D/I':>14}{'kw rec':>8}{'halluc':>8}"
    lines = [head, "-" * len(head)]
    pct = lambda v: f"{v * 100:7.1f}%" if v is not None else f"{'-':>8}"
    for r in report["results"]:
        sdi = f"{r['sub']}/{r['del']}/{r['ins']}"
        hall = f"{r['hallucinations']}/{r['silence_clips']}" if r["silence_clips"] else "-"
        lines.append(f"{r['system'][:25]:<26}{r['lang'][:6]:<7}{r['utterances']:>5}{pct(r['wer'])}{pct(r['cer'])}"
                     f"{sdi:>14}{pct(r['keyword_recall'])}{hall:>8}" + (f"  (missing {r['missing']})" if r["missing"] else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("results", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-normalize", action="store_true", help="only collapse whitespace")
    parser.add_argument("--max-wer", type=float, help="fail if the --system overall WER is above this (0-1)")
    parser.add_argument("--system", help="system name for --max-wer")
    args = parser.parse_args(argv)
    if (args.max_wer is None) != (args.system is None):
        parser.error("--max-wer and --system go together")
    try:
        report = score(load(args.results), not args.no_normalize)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    if args.system is not None:
        row = next((r for r in report["results"] if r["system"] == args.system and r["lang"] == "ALL"), None)
        if row is None or row["wer"] is None:
            print(f"error: no scored utterances for system {args.system!r}", file=sys.stderr)
            return 2
        if row["missing"]:
            print(f"GATE FAIL: {args.system} has no output for {row['missing']} utterance(s)")
            return 1
        if row["wer"] > args.max_wer:
            print(f"GATE FAIL: {args.system} WER {row['wer']:.4f} > {args.max_wer}")
            return 1
        print(f"GATE PASS: {args.system} WER {row['wer']:.4f} <= {args.max_wer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
