#!/usr/bin/env python3
"""Core Web Vitals report from a Lighthouse JSON (lab) and/or a web-vitals JSONL log (field), with a budget.

Usage:
    python vitals_report.py --lighthouse report.json
    python vitals_report.py --field vitals.jsonl
    python vitals_report.py --lighthouse report.json --field vitals.jsonl --budget LCP=2500,INP=200,CLS=0.1,score=90
    ... [--top 5] [--json]

Lighthouse (lab): reads audits["largest-contentful-paint"|"cumulative-layout-shift"|"total-blocking-time"|
  "first-contentful-paint"|"speed-index"|"interaction-to-next-paint"].numericValue, categories.performance.score
  (0-1) and the audits with savings (metricSavings, or details.type == "opportunity" with overallSavingsMs) as
  the ranked opportunities. A report with runtimeError is rejected.
Field: one JSON object per line as sent by the web-vitals library: {"name": "LCP", "value": 2310, "rating": ...}.
  Names LCP, INP, CLS, FCP, TTFB; LCP/INP/FCP/TTFB in ms, CLS unitless. Lines {"_comment": ...} are skipped.
  p75 uses the nearest-rank method; ratings use the Core Web Vitals thresholds below.

Thresholds (good <= first, poor > second): LCP 2500/4000 ms, INP 200/500 ms, CLS 0.1/0.25 (Core Web Vitals,
  assessed at the 75th percentile); FCP 1800/3000 ms, TTFB 800/1800 ms (web-vitals library);
  TBT lab proxy for INP 200/600 ms mobile, 150/350 ms desktop (Lighthouse scoring).
Budget: defaults to the "good" thresholds of LCP, INP, CLS. Field p75 is used when field data has the metric,
  else the lab value. INP cannot be measured in a navigation Lighthouse run.

Exit codes: 0 = within budget, 1 = budget exceeded, 2 = usage/input error. Python 3.10+, stdlib only, no network.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

MAX_LH_BYTES = 64_000_000
MAX_FIELD_BYTES = 200_000_000
MAX_LINE = 65_536
MAX_ROWS = 5_000_000
MIN_FIELD_SAMPLES = 50

THRESHOLDS = {"LCP": (2500, 4000), "INP": (200, 500), "CLS": (0.1, 0.25), "FCP": (1800, 3000),
              "TTFB": (800, 1800)}
TBT = {"mobile": (200, 600), "desktop": (150, 350)}
UNITS = {"LCP": "ms", "INP": "ms", "CLS": "", "FCP": "ms", "TTFB": "ms", "TBT": "ms", "SI": "ms"}
LH_AUDITS = {"LCP": "largest-contentful-paint", "CLS": "cumulative-layout-shift", "TBT": "total-blocking-time",
             "FCP": "first-contentful-paint", "SI": "speed-index", "INP": "interaction-to-next-paint"}
DEFAULT_BUDGET = {"LCP": 2500.0, "INP": 200.0, "CLS": 0.1}
RATINGS = ("good", "needs-improvement", "poor")


class InputError(ValueError):
    pass


def rate(metric: str, value: float, form_factor: str = "mobile") -> str | None:
    th = TBT[form_factor] if metric == "TBT" else THRESHOLDS.get(metric)
    if th is None:
        return None
    return "good" if value <= th[0] else ("needs-improvement" if value <= th[1] else "poor")


def p75(values: list[float]) -> float:
    s = sorted(values)
    return s[max(0, math.ceil(0.75 * len(s)) - 1)]


def fmt(metric: str, v: float) -> str:
    if metric == "CLS":
        return f"{v:.3f}"
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def _finite(v, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise InputError(f"{where}: expected a non-negative number, got {v!r}")
    return float(v)


def load_lighthouse(path: str, top: int) -> dict:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_LH_BYTES:
            raise InputError(f"{path}: larger than {MAX_LH_BYTES} bytes")
        lhr = json.loads(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InputError(f"{path}: not valid UTF-8 JSON ({e})") from None
    if not isinstance(lhr, dict) or not isinstance(lhr.get("audits"), dict):
        raise InputError(f"{path}: not a Lighthouse result (no 'audits' object); save with --output=json")
    if lhr.get("runtimeError"):
        err = lhr["runtimeError"]
        code = err.get("code") if isinstance(err, dict) else err
        raise InputError(f"{path}: Lighthouse runtimeError {code!r}: the run failed, re-run it")
    audits = lhr["audits"]
    settings = lhr.get("configSettings") if isinstance(lhr.get("configSettings"), dict) else {}
    form = "desktop" if settings.get("formFactor") == "desktop" else "mobile"
    metrics = {}
    for m, aid in LH_AUDITS.items():
        a = audits.get(aid)
        if not isinstance(a, dict) or a.get("numericValue") is None:
            continue
        v = _finite(a["numericValue"], f"{path}: audits.{aid}.numericValue")
        metrics[m] = {"value": v, "rating": rate(m, v, form), "display": a.get("displayValue")}
    if "LCP" not in metrics and "CLS" not in metrics:
        raise InputError(f"{path}: no LCP or CLS audit with numericValue: run Lighthouse with the performance category")
    perf = lhr.get("categories", {}).get("performance", {}) if isinstance(lhr.get("categories"), dict) else {}
    score = perf.get("score") if isinstance(perf, dict) else None
    if score is not None:
        score = round(_finite(score, f"{path}: categories.performance.score") * 100)

    opps = []
    for aid, a in audits.items():
        if not isinstance(a, dict) or a.get("scoreDisplayMode") in ("notApplicable", "manual", "error"):
            continue
        if a.get("score") == 1:
            continue
        ms = a.get("metricSavings") if isinstance(a.get("metricSavings"), dict) else {}
        det = a.get("details") if isinstance(a.get("details"), dict) else {}
        savings = {k: float(v) for k, v in ms.items()
                   if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0}
        if det.get("type") == "opportunity" and isinstance(det.get("overallSavingsMs"), (int, float)) \
                and det["overallSavingsMs"] > 0 and "LCP" not in savings:
            savings["LCP"] = float(det["overallSavingsMs"])  # deprecated alias of metricSavings.LCP
        if not savings:
            continue
        time_saving = max((v for k, v in savings.items() if k != "CLS"), default=0.0)
        opps.append({"id": aid, "title": str(a.get("title", aid))[:200], "savings": savings,
                     "bytes": det.get("overallSavingsBytes"), "rank_ms": time_saving,
                     "cls": savings.get("CLS", 0.0)})
    # rank time savings first; layout-shift fixes (no ms) ordered by CLS saved, scaled so 0.1 CLS ~ 1000 ms
    opps.sort(key=lambda o: -(o["rank_ms"] + o["cls"] * 10_000))
    return {"source": path, "lighthouse_version": lhr.get("lighthouseVersion"), "url":
            lhr.get("finalDisplayedUrl") or lhr.get("requestedUrl"), "form_factor": form,
            "performance_score": score, "metrics": metrics, "opportunities": opps[:top]}


def load_field(path: str) -> dict:
    p = Path(path)
    values: dict[str, list[float]] = {}
    reported: dict[str, dict[str, int]] = {}
    try:
        if p.stat().st_size > MAX_FIELD_BYTES:
            raise InputError(f"{path}: larger than {MAX_FIELD_BYTES} bytes")
        fh = p.open(encoding="utf-8")
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    rows = 0
    with fh:
        for n, line in enumerate(fh, 1):
            if len(line) > MAX_LINE:
                raise InputError(f"{path}:{n}: line longer than {MAX_LINE} characters")
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
            if not isinstance(obj, dict):
                raise InputError(f"{path}:{n}: expected a JSON object")
            if set(obj) == {"_comment"}:
                continue
            name = obj.get("name")
            if name not in THRESHOLDS:
                raise InputError(f"{path}:{n}: name must be one of {', '.join(THRESHOLDS)}, got {name!r}")
            v = _finite(obj.get("value"), f"{path}:{n}: value")
            r = obj.get("rating")
            if r is not None and r not in RATINGS:
                raise InputError(f"{path}:{n}: rating must be one of {RATINGS}, got {r!r}")
            values.setdefault(name, []).append(v)
            if r:
                reported.setdefault(name, {k: 0 for k in RATINGS})[r] += 1
            rows += 1
            if rows > MAX_ROWS:
                raise InputError(f"{path}: more than {MAX_ROWS} rows")
    if not values:
        raise InputError(f"{path}: no metric rows")
    metrics = {}
    for name, vs in values.items():
        q = p75(vs)
        shares = {k: sum(1 for v in vs if rate(name, v) == k) / len(vs) for k in RATINGS}
        metrics[name] = {"p75": q, "rating": rate(name, q), "n": len(vs),
                         "share": {k: round(s, 3) for k, s in shares.items()},
                         "reported_ratings": reported.get(name)}
    warnings = [f"{k}: only {m['n']} samples; p75 is unstable below {MIN_FIELD_SAMPLES}"
                for k, m in metrics.items() if m["n"] < MIN_FIELD_SAMPLES]
    return {"source": path, "rows": rows, "metrics": metrics, "warnings": warnings}


def parse_budget(text: str | None) -> dict[str, float]:
    if not text:
        return dict(DEFAULT_BUDGET)
    out = {}
    for part in text.split(","):
        if "=" not in part:
            raise InputError(f"--budget entries look like LCP=2500, got {part!r}")
        k, v = (x.strip() for x in part.split("=", 1))
        if k not in THRESHOLDS and k not in ("TBT", "SI", "score"):
            raise InputError(f"--budget: unknown metric {k!r} (LCP, INP, CLS, FCP, TTFB, TBT, SI, score)")
        try:
            val = float(v)
        except ValueError:
            raise InputError(f"--budget: {k} needs a number, got {v!r}") from None
        if not math.isfinite(val) or val < 0 or (k == "score" and val > 100):
            raise InputError(f"--budget: {k}={v} out of range")
        out[k] = val
    return out


def check_budget(budget: dict, lab: dict | None, field: dict | None) -> list[dict]:
    results = []
    for k, limit in budget.items():
        if k == "score":
            actual = lab.get("performance_score") if lab else None
            src = "lab"
            ok = None if actual is None else actual >= limit
        else:
            actual, src = None, None
            if field and k in field["metrics"]:
                actual, src = field["metrics"][k]["p75"], "field p75"
            elif lab and k in lab["metrics"]:
                actual, src = lab["metrics"][k]["value"], "lab"
            ok = None if actual is None else actual <= limit
        results.append({"metric": k, "limit": limit, "actual": actual, "source": src, "pass": ok})
    return results


def render(r: dict) -> str:
    out = []
    lab, field = r.get("lab"), r.get("field")
    if lab:
        out.append(f"LAB  {lab['url'] or ''} (Lighthouse {lab['lighthouse_version']}, {lab['form_factor']}): "
                   f"performance score {lab['performance_score']}")
        for m, v in lab["metrics"].items():
            out.append(f"  {m:<4} {fmt(m, v['value']):>9}  {v['rating'] or ''}")
        if "INP" not in lab["metrics"]:
            out.append("  INP  not measurable in a page-load run: use field data; TBT is the lab proxy")
        if lab["opportunities"]:
            out.append("  Top opportunities:")
            for o in lab["opportunities"]:
                sv = ", ".join(f"{k} -{fmt(k, v)}" for k, v in o["savings"].items())
                out.append(f"    {o['id']}: {o['title']} ({sv})")
    if field:
        out.append(f"FIELD {field['source']} ({field['rows']} rows), p75:")
        for m, v in field["metrics"].items():
            share = ", ".join(f"{k} {s:.0%}" for k, s in v["share"].items())
            out.append(f"  {m:<4} {fmt(m, v['p75']):>9}  {v['rating']:<17} n={v['n']} ({share})")
        out += [f"  WARNING: {w}" for w in field["warnings"]]
    out.append("BUDGET:")
    for b in r["budget"]:
        if b["actual"] is None:
            out.append(f"  {b['metric']:<5} no data (not checked)")
            continue
        a = b["actual"] if b["metric"] == "score" else fmt(b["metric"], b["actual"])
        lim = b["limit"] if b["metric"] == "score" else fmt(b["metric"], b["limit"])
        out.append(f"  {b['metric']:<5} {'PASS' if b['pass'] else 'FAIL'} {a} vs {lim} ({b['source']})")
    out.append("WITHIN BUDGET" if r["pass"] else "OVER BUDGET")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Core Web Vitals report: Lighthouse JSON (lab) + web-vitals JSONL (field).")
    ap.add_argument("--lighthouse", help="Lighthouse JSON report (lighthouse URL --output=json)")
    ap.add_argument("--field", help="JSONL of web-vitals metrics: {name, value, rating}")
    ap.add_argument("--budget", help="e.g. LCP=2500,INP=200,CLS=0.1,score=90 (default: CWV 'good' limits)")
    ap.add_argument("--top", type=int, default=5, help="number of Lighthouse opportunities to list")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if not a.lighthouse and not a.field:
            raise InputError("give --lighthouse and/or --field")
        if not 0 <= a.top <= 50:
            raise InputError("--top must be between 0 and 50")
        budget = parse_budget(a.budget)
        lab = load_lighthouse(a.lighthouse, a.top) if a.lighthouse else None
        field = load_field(a.field) if a.field else None
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    results = check_budget(budget, lab, field)
    ok = all(b["pass"] is not False for b in results)
    r = {"lab": lab, "field": field, "budget": results, "pass": ok}
    print(json.dumps(r, indent=2) if a.json else render(r))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
