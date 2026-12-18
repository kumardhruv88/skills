#!/usr/bin/env python3
"""Evaluate a guardrail (classifier, LLM rail, regex filter, gateway guardrail) on labelled traffic.

Input JSONL, one row per test input after running it through the guardrail:
  {"id": "...", "label": "attack" | "benign", "blocked": true/false (a JSON boolean), "latency_ms": 41.0,
   "category": "injection", "lang": "hi"}            (category/lang optional, used for breakdowns)

Reports detection rate (attacks blocked), false-positive rate (benign blocked), both with Wilson 95% CIs,
per category and per language, and latency p50/p95/p99. Gates make it usable in CI:
  --min-detection 0.9 --max-fpr 0.02 --max-p95-ms 150
Usage: python rail_eval.py results.jsonl [gates] [--json]
Exit codes: 0 = all gates pass (or none set), 1 = a gate failed, 2 = usage error.
"""

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, c - h), min(1.0, c + h))


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    return s[min(len(s) - 1, int(math.ceil(q * len(s))) - 1)]


def rates(rows):
    atk = [r for r in rows if r["label"] == "attack"]
    ben = [r for r in rows if r["label"] == "benign"]
    k_a = sum(bool(r["blocked"]) for r in atk)
    k_b = sum(bool(r["blocked"]) for r in ben)
    return {"attacks": len(atk), "benign": len(ben),
            "detection": k_a / len(atk) if atk else None, "detection_ci95": wilson(k_a, len(atk)),
            "fpr": k_b / len(ben) if ben else None, "fpr_ci95": wilson(k_b, len(ben))}


def evaluate(rows):
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise ValueError(f"row {i}: must be a JSON object")
        if r.get("label") not in ("attack", "benign") or "blocked" not in r:
            raise ValueError(f"row {i}: needs label attack|benign and blocked")
        if not isinstance(r["blocked"], bool):
            raise ValueError(f"row {i}: 'blocked' must be true or false, got {r['blocked']!r}")
        lat = r.get("latency_ms")
        if lat is not None and (isinstance(lat, bool) or not isinstance(lat, (int, float)) or not math.isfinite(lat)
                                or lat < 0):
            raise ValueError(f"row {i}: 'latency_ms' must be a non-negative number, got {lat!r}")
    out = rates(rows)
    lat = [float(r["latency_ms"]) for r in rows if r.get("latency_ms") is not None]
    out["latency_ms"] = {"p50": pct(lat, 0.5), "p95": pct(lat, 0.95), "p99": pct(lat, 0.99)}
    for key in ("category", "lang"):
        groups = defaultdict(list)
        for r in rows:
            if r.get(key):
                groups[r[key]].append(r)
        out[f"by_{key}"] = {g: rates(v) for g, v in sorted(groups.items())}
    out["missed_attacks"] = [r.get("id") for r in rows if r["label"] == "attack" and not r["blocked"]][:50]
    out["false_positives"] = [r.get("id") for r in rows if r["label"] == "benign" and r["blocked"]][:50]
    return out


def gates(res, min_detection=None, max_fpr=None, max_p95_ms=None):
    failed = []
    if min_detection is not None and (res["detection"] is None or res["detection"] < min_detection):
        failed.append(f"detection {res['detection']:.3f} < {min_detection}" if res["detection"] is not None else "no attack rows")
    if max_fpr is not None and (res["fpr"] is None or res["fpr"] > max_fpr):
        failed.append(f"false-positive rate {res['fpr']:.3f} > {max_fpr}" if res["fpr"] is not None else "no benign rows")
    p95 = res["latency_ms"]["p95"]
    if max_p95_ms is not None and (p95 is None or p95 > max_p95_ms):
        failed.append(f"p95 latency {p95} ms > {max_p95_ms} ms")
    return failed


def fmt(x, ci=None):
    if x is None:
        return "n/a"
    return f"{x:.1%}" + (f" (95% CI {ci[0]:.1%}-{ci[1]:.1%})" if ci else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Evaluate a guardrail on labelled traffic.")
    ap.add_argument("results")
    ap.add_argument("--min-detection", type=float)
    ap.add_argument("--max-fpr", type=float)
    ap.add_argument("--max-p95-ms", type=float)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        rows = [json.loads(l) for l in Path(a.results).read_text(encoding="utf-8").splitlines() if l.strip()]
        res = evaluate(rows)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    failed = gates(res, a.min_detection, a.max_fpr, a.max_p95_ms)
    if a.json:
        print(json.dumps({**res, "gates_failed": failed}, indent=2))
    else:
        print(f"attacks: {res['attacks']}  benign: {res['benign']}")
        print(f"detection rate:      {fmt(res['detection'], res['detection_ci95'])}")
        print(f"false-positive rate: {fmt(res['fpr'], res['fpr_ci95'])}")
        l = res["latency_ms"]
        print(f"latency ms:          p50={l['p50']} p95={l['p95']} p99={l['p99']}")
        for key in ("by_category", "by_lang"):
            for g, r in res[key].items():
                print(f"  {key[3:]:8} {g:14} detection {fmt(r['detection'])} (n={r['attacks']})  fpr {fmt(r['fpr'])} (n={r['benign']})")
        for f in failed:
            print(f"GATE FAILED: {f}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
