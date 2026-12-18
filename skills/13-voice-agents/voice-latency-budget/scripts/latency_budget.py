#!/usr/bin/env python3
"""Check a voice agent's measured latency against a per-stage budget.

Input: a JSONL file with one object per conversational turn. Each object maps event names to
timestamps in milliseconds (any common clock per turn), for example:

    {"turn": "t1", "user_speech_end": 1000, "turn_end_detected": 1210, "stt_final": 1290,
     "llm_first_token": 1610, "tts_first_audio": 1790, "bot_audio_start": 1830}

Budget: a JSON file naming stages as spans between two events, with optional p50/p95/max limits:

    {"stages": {"endpointing": {"from": "user_speech_end", "to": "turn_end_detected", "p95_ms": 300}},
     "total": {"from": "user_speech_end", "to": "bot_audio_start", "p50_ms": 800, "p95_ms": 1200}}

Usage:
    python latency_budget.py turns.jsonl --budget budget.json [--json] [--min-turns 20]

Exit codes: 0 every limit met, 1 a limit exceeded or too few usable turns, 2 bad input.
Percentiles use linear interpolation between closest ranks (the numpy default). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

LIMIT_KEYS = (("p50_ms", 50.0), ("p95_ms", 95.0), ("max_ms", 100.0))


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 100]."""
    if not values:
        raise ValueError("percentile of empty list")
    data = sorted(values)
    if len(data) == 1:
        return data[0]
    pos = (len(data) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return data[lo] + (data[hi] - data[lo]) * (pos - lo)


def load_turns(path: Path) -> list[dict]:
    turns = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno}: each line must be a JSON object")
        turns.append(obj)
    return turns


def validate_budget(budget: dict) -> list[tuple[str, dict]]:
    if not isinstance(budget, dict):
        raise ValueError("budget must be a JSON object")
    spans: list[tuple[str, dict]] = []
    stages = budget.get("stages", {})
    if not isinstance(stages, dict):
        raise ValueError("budget.stages must be an object")
    spans.extend(stages.items())
    if "total" in budget:
        spans.append(("TOTAL", budget["total"]))
    if not spans:
        raise ValueError("budget defines no stages and no total")
    for name, span in spans:
        if not isinstance(span, dict) or not isinstance(span.get("from"), str) or not isinstance(span.get("to"), str):
            raise ValueError(f"stage {name!r} needs string 'from' and 'to' event names")
        for key, _ in LIMIT_KEYS:
            if key in span and (not isinstance(span[key], (int, float)) or isinstance(span[key], bool) or span[key] < 0):
                raise ValueError(f"stage {name!r}: {key} must be a non-negative number")
    return spans


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def evaluate(turns: list[dict], budget: dict, min_turns: int = 1) -> dict:
    spans = validate_budget(budget)
    report = {"turns": len(turns), "stages": [], "ok": True, "problems": []}
    for name, span in spans:
        durations: list[float] = []
        missing = negative = 0
        for turn in turns:
            start, end = _num(turn.get(span["from"])), _num(turn.get(span["to"]))
            if start is None or end is None:
                missing += 1
                continue
            if end < start:
                negative += 1  # clock skew or wrong event order: never silently count as fast
                continue
            durations.append(end - start)
        row = {"stage": name, "from": span["from"], "to": span["to"], "n": len(durations),
               "missing": missing, "negative": negative, "checks": []}
        if durations:
            row.update(p50_ms=round(percentile(durations, 50), 1), p95_ms=round(percentile(durations, 95), 1),
                       max_ms=round(max(durations), 1))
        if len(durations) < min_turns:
            report["ok"] = False
            report["problems"].append(f"{name}: only {len(durations)} usable turns (need {min_turns})")
        if negative:
            report["ok"] = False
            report["problems"].append(f"{name}: {negative} turns where '{span['to']}' is before '{span['from']}'")
        for key, q in LIMIT_KEYS:
            if key not in span or not durations:
                continue
            actual = row[key]
            passed = actual <= span[key]
            row["checks"].append({"limit": key, "budget": span[key], "actual": actual, "pass": passed})
            if not passed:
                report["ok"] = False
                report["problems"].append(f"{name}: {key} {actual} > budget {span[key]}")
        report["stages"].append(row)
    return report


def render(report: dict) -> str:
    lines = [f"turns: {report['turns']}",
             f"{'stage':<22}{'n':>5}{'p50':>9}{'p95':>9}{'max':>9}  budget"]
    for row in report["stages"]:
        def fmt(key):
            return f"{row[key]:>9.0f}" if key in row else f"{'-':>9}"
        verdicts = ", ".join(f"{c['limit'][:-3]}<={c['budget']:g} {'ok' if c['pass'] else 'OVER'}" for c in row["checks"])
        extra = f"  (missing {row['missing']})" if row["missing"] else ""
        lines.append(f"{row['stage']:<22}{row['n']:>5}{fmt('p50_ms')}{fmt('p95_ms')}{fmt('max_ms')}  {verdicts or '-'}{extra}")
    lines.append("RESULT: " + ("PASS" if report["ok"] else "FAIL"))
    lines.extend(f"  - {p}" for p in report["problems"])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("turns", type=Path, help="JSONL file, one turn per line")
    parser.add_argument("--budget", type=Path, required=True, help="budget JSON file")
    parser.add_argument("--min-turns", type=int, default=1, help="fail if a stage has fewer usable turns")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        turns = load_turns(args.turns)
        budget = json.loads(args.budget.read_text(encoding="utf-8"))
        report = evaluate(turns, budget, args.min_turns)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
