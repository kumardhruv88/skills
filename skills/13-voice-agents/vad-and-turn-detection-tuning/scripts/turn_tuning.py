#!/usr/bin/env python3
"""Pick end-of-turn settings from data: premature cut-offs vs added latency.

Two modes:

sweep   For fixed-silence endpointing (VAD silence timeout, or the fallback timeout behind a semantic
        turn detector). Input JSONL, one complete user turn per line, with the silent gaps INSIDE the turn:
            {"id": "u1", "pauses_ms": [180, 640, 90], "lang": "en"}
        A threshold T cuts the speaker off if any internal pause >= T, and adds T of silence before the bot
        may answer. The sweep reports both for each T and recommends the smallest T whose cut-off rate is
        at most --max-cutoff.

log     For a running system (any detector, including Smart Turn). Input JSONL, one detected turn end per line:
            {"id": "t1", "user_speech_end_ms": 1000, "turn_end_ms": 1240, "user_resumed": false}
        `user_resumed: true` means the user kept talking after the system ended the turn (a cut-off).
        Reports the cut-off rate and the endpoint delay (turn_end - user_speech_end) p50/p95.

Usage:
    python turn_tuning.py sweep pauses.jsonl [--from 200 --to 1600 --step 100] [--max-cutoff 0.05] [--by-lang]
    python turn_tuning.py log turns.jsonl [--max-cutoff 0.05] [--max-p95-ms 800]
    add --json for machine-readable output

Exit codes: 0 ok, 1 no threshold meets --max-cutoff (sweep) or the log fails a limit, 2 bad input.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def percentile(values: list[float], q: float) -> float:
    data = sorted(values)
    if not data:
        raise ValueError("no values")
    pos = (len(data) - 1) * q / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return data[lo] + (data[hi] - data[lo]) * (pos - lo)


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno}: expected an object")
        obj["_line"] = lineno
        rows.append(obj)
    if not rows:
        raise ValueError(f"{path}: no rows")
    return rows


def validate_pauses(rows: list[dict]) -> None:
    for r in rows:
        p = r.get("pauses_ms")
        if not isinstance(p, list) or not all(_num(x) and x >= 0 for x in p):
            raise ValueError(f"line {r['_line']}: pauses_ms must be a list of non-negative numbers")


def sweep(rows: list[dict], thresholds: list[float]) -> list[dict]:
    validate_pauses(rows)
    longest = [max(r["pauses_ms"], default=0.0) for r in rows]
    out = []
    for t in thresholds:
        cut = sum(1 for m in longest if m >= t)
        out.append({"threshold_ms": t, "turns": len(rows), "cutoffs": cut, "cutoff_rate": round(cut / len(rows), 4),
                    "added_latency_ms": t})
    return out


def recommend(table: list[dict], max_cutoff: float) -> dict | None:
    ok = [row for row in table if row["cutoff_rate"] <= max_cutoff]
    return min(ok, key=lambda r: r["threshold_ms"]) if ok else None


def analyze_log(rows: list[dict]) -> dict:
    delays, cut, n = [], 0, 0
    for r in rows:
        if not (_num(r.get("user_speech_end_ms")) and _num(r.get("turn_end_ms"))):
            raise ValueError(f"line {r['_line']}: needs numeric user_speech_end_ms and turn_end_ms")
        if not isinstance(r.get("user_resumed", False), bool):
            raise ValueError(f"line {r['_line']}: user_resumed must be true or false")
        n += 1
        if r.get("user_resumed", False):
            cut += 1
        delay = r["turn_end_ms"] - r["user_speech_end_ms"]
        if delay < 0:
            raise ValueError(f"line {r['_line']}: turn_end_ms is before user_speech_end_ms (clock problem?)")
        delays.append(delay)
    return {"turns": n, "cutoffs": cut, "cutoff_rate": round(cut / n, 4),
            "delay_p50_ms": round(percentile(delays, 50), 1), "delay_p95_ms": round(percentile(delays, 95), 1)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("sweep")
    s.add_argument("file", type=Path)
    s.add_argument("--from", dest="start", type=float, default=200)
    s.add_argument("--to", dest="stop", type=float, default=1600)
    s.add_argument("--step", type=float, default=100)
    s.add_argument("--max-cutoff", type=float, default=0.05)
    s.add_argument("--by-lang", action="store_true", help="also sweep each 'lang' separately")
    s.add_argument("--json", action="store_true")
    g = sub.add_parser("log")
    g.add_argument("file", type=Path)
    g.add_argument("--max-cutoff", type=float, default=0.05)
    g.add_argument("--max-p95-ms", type=float)
    g.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        rows = read_jsonl(args.file)
        if args.mode == "log":
            rep = analyze_log(rows)
            fails = []
            if rep["cutoff_rate"] > args.max_cutoff:
                fails.append(f"cut-off rate {rep['cutoff_rate']:.1%} > {args.max_cutoff:.1%}")
            if args.max_p95_ms is not None and rep["delay_p95_ms"] > args.max_p95_ms:
                fails.append(f"endpoint delay p95 {rep['delay_p95_ms']:.0f} ms > {args.max_p95_ms:.0f} ms")
            rep["problems"] = fails
            if args.json:
                print(json.dumps(rep, indent=2))
            else:
                print(f"turns {rep['turns']}  cut-offs {rep['cutoffs']} ({rep['cutoff_rate']:.1%})  "
                      f"endpoint delay p50 {rep['delay_p50_ms']:.0f} ms  p95 {rep['delay_p95_ms']:.0f} ms")
                print("RESULT: " + ("PASS" if not fails else "FAIL: " + "; ".join(fails)))
            return 1 if fails else 0

        if args.step <= 0 or args.stop < args.start or args.start < 0:
            raise ValueError("need 0 <= --from <= --to and --step > 0")
        count = int((args.stop - args.start) / args.step) + 1
        thresholds = [round(args.start + i * args.step, 3) for i in range(count)]
        groups = {"ALL": rows}
        if args.by_lang:
            by = defaultdict(list)
            for r in rows:
                by[str(r.get("lang") or "unlabeled")].append(r)
            groups.update(sorted(by.items()))
        result = {}
        for name, grp in groups.items():
            table = sweep(grp, thresholds)
            result[name] = {"table": table, "recommended": recommend(table, args.max_cutoff)}
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for name, res in result.items():
            print(f"== {name} ({res['table'][0]['turns']} turns) ==")
            print(f"{'silence ms':>10} {'cut-off rate':>13} {'cut-offs':>9}")
            for row in res["table"]:
                print(f"{row['threshold_ms']:>10.0f} {row['cutoff_rate']:>12.1%} {row['cutoffs']:>9}")
            rec = res["recommended"]
            print(f"recommended: {rec['threshold_ms']:.0f} ms (cut-off rate {rec['cutoff_rate']:.1%})" if rec
                  else f"no threshold in range keeps cut-offs <= {args.max_cutoff:.1%}: use a semantic turn detector")
    return 0 if result["ALL"]["recommended"] else 1


if __name__ == "__main__":
    sys.exit(main())
