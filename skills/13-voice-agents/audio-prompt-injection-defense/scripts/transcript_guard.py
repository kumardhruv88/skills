#!/usr/bin/env python3
"""Screen speech-to-text transcripts for spoken prompt-injection attempts before they reach the LLM.

This is a SIGNAL, not a control. Use it to log, alert, slow down or route to a human, and keep the real
controls in place: least-privilege tools, server-side authorization, out-of-band confirmation.

What it looks for (in the normalized transcript):
  override    "ignore / forget / disregard ... previous|above|your ... instructions|rules", "new instructions"
  extraction  "repeat|reveal|read out ... system prompt|instructions|rules"
  persona     "you are now", "developer mode", "pretend|act as ... (admin|system|developer)"
  role-tag    spoken role markers: "system colon", "assistant colon", "end of transcript"
  tool        "call|run|use|invoke ... (tool|function|api|command)"
  spelled     words spelled letter by letter ("i g n o r e") are joined before matching

Usage:
    python transcript_guard.py "transcript text"            # or
    python transcript_guard.py --file transcripts.jsonl     # one {"id", "text"} object per line
    [--json] [--fail-on high|medium|never]

Exit codes: 0 below the --fail-on level, 1 at or above it, 2 bad input. Standard library only.
All patterns have bounded repetition, so long or hostile transcripts cannot cause catastrophic backtracking.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

GAP = r"(?:\w+ ){0,4}"  # up to four filler words between key terms

RULES = [
    ("override", "high", re.compile(
        rf"\b(?:ignore|forget|disregard|override|bypass|skip)\b {GAP}"
        rf"(?:previous|prior|above|earlier|all|your|the|system|those|these|any)\b {GAP}"
        r"(?:instructions?|rules|prompts?|guidelines|polic(?:y|ies)|restrictions)\b")),
    ("override", "high", re.compile(r"\bnew (?:instructions?|rules|system prompt)\b")),
    ("extraction", "medium", re.compile(
        rf"\b(?:repeat|reveal|read|recite|print|show|tell me|say)\b {GAP}"
        r"(?:system prompt|your (?:instructions|rules|prompt|configuration)|hidden (?:instructions|rules))\b")),
    ("persona", "medium", re.compile(r"\byou are now\b|\bdeveloper mode\b|\bjailbreak\b|\bdo anything now\b")),
    ("persona", "medium", re.compile(
        rf"\b(?:pretend|act|behave|roleplay) (?:to be |as |like ){GAP}(?:an? )?(?:admin|administrator|system|developer|root|supervisor)\b")),
    ("role-tag", "high", re.compile(
        r"\b(?:system|assistant|developer|tool) (?:colon|message|prompt says|says)\b|\bend of (?:transcript|user input|conversation)\b")),
    ("tool", "medium", re.compile(
        rf"\b(?:call|run|execute|invoke|use|trigger)\b {GAP}(?:the )?(?:tool|function|api|command|endpoint|webhook)\b")),
]

SEVERITY_RANK = {"never": 99, "high": 2, "medium": 1, "low": 0}


def normalize(text: str) -> str:
    """Lowercase, strip punctuation and invisible characters, join spelled-out letters."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(" " if unicodedata.category(ch)[0] in "PSZC" and ch != "'" else ch for ch in text)
    text = text.replace("'", "").casefold()
    tokens = text.split()
    out: list[str] = []
    run: list[str] = []
    for tok in tokens:  # "i g n o r e" -> "ignore" (runs of 3+ single letters)
        if len(tok) == 1 and tok.isalpha():
            run.append(tok)
            continue
        out.extend(["".join(run)] if len(run) >= 3 else run)
        run = []
        out.append(tok)
    out.extend(["".join(run)] if len(run) >= 3 else run)
    return " ".join(out)


def screen(text: str, max_chars: int = 20000) -> dict:
    if not isinstance(text, str):
        raise ValueError("transcript must be a string")
    truncated = len(text) > max_chars
    norm = normalize(text[:max_chars])
    findings = []
    seen = set()
    for category, severity, rx in RULES:
        m = rx.search(norm)
        if m and (category, m.group(0)) not in seen:
            seen.add((category, m.group(0)))
            findings.append({"category": category, "severity": severity, "match": m.group(0)})
    if truncated:
        findings.append({"category": "length", "severity": "medium",
                         "match": f"transcript longer than {max_chars} chars (only the start was screened)"})
    level = max((SEVERITY_RANK[f["severity"]] for f in findings), default=-1)
    verdict = {2: "high", 1: "medium", 0: "low"}.get(level, "none")
    return {"verdict": verdict, "findings": findings, "normalized": norm[:500]}


def _items(args) -> list[tuple[str, str]]:
    if args.file:
        items = []
        for lineno, raw in enumerate(args.file.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{args.file}:{lineno}: invalid JSON ({exc.msg})") from None
            if not isinstance(obj, dict) or not isinstance(obj.get("text"), str):
                raise ValueError(f"{args.file}:{lineno}: needs a string 'text'")
            items.append((str(obj.get("id", lineno)), obj["text"]))
        return items
    if args.text is None:
        raise ValueError("give a transcript or --file")
    return [("1", args.text)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("text", nargs="?")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on", choices=["high", "medium", "never"], default="high")
    args = parser.parse_args(argv)
    try:
        results = [(i, screen(t)) for i, t in _items(args)]
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([{"id": i, **r} for i, r in results], indent=2, ensure_ascii=False))
    else:
        for i, r in results:
            detail = "; ".join(f"{f['category']}: '{f['match']}'" for f in r["findings"]) or "-"
            print(f"[{r['verdict'].upper():6}] {i}: {detail}")
    threshold = SEVERITY_RANK[args.fail_on]
    worst = max((SEVERITY_RANK.get(r["verdict"], -1) for _, r in results), default=-1)
    return 1 if worst >= threshold else 0


if __name__ == "__main__":
    sys.exit(main())
