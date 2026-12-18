#!/usr/bin/env python3
"""Lint a dashboard spec (JSON) for the problems that make dashboards untrusted or unread.

Spec format (unknown keys are input errors, so typos such as "defintion" do not pass silently):
  {
    "title": "Self-serve revenue",                  required
    "question": "Is self-serve revenue on track?",   required: the one question this dashboard answers
    "owner": "growth-analytics",                     default owner for tiles
    "refresh": "daily 06:00 UTC",                    default refresh/freshness for tiles
    "tiles": [{
      "id": "mrr", "title": "MRR (last 28 days)",    required, id unique
      "metric": "mrr_usd",                           required
      "headline": true,                              headline KPI (default false)
      "definition": "Sum of active subscription ...",
      "chart": "kpi",                                one of SUPPORTED_CHARTS below
      "time_window": "last 28 days",                 required
      "comparison": "vs previous 28 days",           required for headline KPIs
      "target": 120000,                              number or text; recommended for headline KPIs
      "owner": "...", "refresh": "...",              override the dashboard defaults
      "categories": 4,                               optional: number of slices/series (pie/donut check)
      "y_axis_zero": true,                           optional: false on bar/column/area is an error
      "status_colour_only": false                    optional: true = status shown only by colour
    }]
  }

Errors: missing-question, too-many-headline-kpis (> 7), missing-definition, missing-owner,
missing-freshness, unlabelled-mixed-windows (tiles use different time windows and a tile title does not
contain its window), headline-without-comparison, unsupported-chart, pie-too-many-slices (> 5),
bar-zero-baseline, duplicate-id.
Warnings: headline-kpis-above-5, no-headline-kpi, headline-without-target, gauge-chart, colour-only-status,
too-many-tiles (> 20).

Exit codes: 0 = no errors (warnings allowed), 1 = errors, 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

MAX_BYTES = 2_000_000
MAX_TILES = 500
MAX_STR = 2000
MAX_HEADLINE = 7
IDEAL_HEADLINE = 5
MAX_TILES_WARN = 20
MAX_PIE_SLICES = 5
SUPPORTED_CHARTS = {
    "kpi", "line", "bar", "column", "stacked_bar", "stacked_bar_100", "area", "stacked_area", "scatter",
    "table", "histogram", "box", "heatmap", "choropleth", "symbol_map", "sparkline", "dot", "bullet",
    "pie", "donut", "gauge", "funnel", "text",
}
ZERO_BASELINE_CHARTS = {"bar", "column", "stacked_bar", "area", "stacked_area", "histogram", "funnel"}
DASH_KEYS = {"title", "question", "owner", "refresh", "tiles", "description"}
TILE_STR = {"id", "title", "metric", "definition", "chart", "time_window", "comparison", "owner", "refresh"}
TILE_BOOL = {"headline", "y_axis_zero", "status_colour_only"}
TILE_KEYS = TILE_STR | TILE_BOOL | {"target", "categories"}


class InputError(ValueError):
    pass


def _str(v, where: str, required: bool = False) -> str | None:
    if v is None:
        if required:
            raise InputError(f"{where} is required")
        return None
    if not isinstance(v, str):
        raise InputError(f"{where} must be a string")
    if len(v) > MAX_STR:
        raise InputError(f"{where} longer than {MAX_STR} characters")
    v = v.strip()
    if required and not v:
        raise InputError(f"{where} must not be empty")
    return v or None


def validate(spec) -> dict:
    if not isinstance(spec, dict):
        raise InputError("spec must be a JSON object")
    unknown = sorted(set(spec) - DASH_KEYS)
    if unknown:
        raise InputError(f"unknown dashboard keys: {', '.join(unknown)}")
    d = {"title": _str(spec.get("title"), "title", True)}
    for k in ("question", "owner", "refresh", "description"):
        d[k] = _str(spec.get(k), k)
    tiles = spec.get("tiles")
    if not isinstance(tiles, list) or not tiles:
        raise InputError("tiles must be a non-empty list")
    if len(tiles) > MAX_TILES:
        raise InputError(f"more than {MAX_TILES} tiles")
    out = []
    for i, t in enumerate(tiles):
        w = f"tiles[{i}]"
        if not isinstance(t, dict):
            raise InputError(f"{w} must be an object")
        unknown = sorted(set(t) - TILE_KEYS)
        if unknown:
            raise InputError(f"{w}: unknown keys: {', '.join(unknown)}")
        tile = {}
        for k in TILE_STR:
            tile[k] = _str(t.get(k), f"{w}.{k}", k in ("id", "title", "metric", "chart", "time_window"))
        tile["chart"] = tile["chart"].lower()
        for k in TILE_BOOL:
            v = t.get(k)
            if v is not None and not isinstance(v, bool):
                raise InputError(f"{w}.{k} must be true or false")
            tile[k] = v
        tile["headline"] = bool(tile["headline"])
        tgt = t.get("target")
        if isinstance(tgt, bool) or not (tgt is None or isinstance(tgt, str)
                                         or (isinstance(tgt, (int, float)) and math.isfinite(tgt))):
            raise InputError(f"{w}.target must be a finite number or a string")
        tile["target"] = _str(tgt, f"{w}.target") if isinstance(tgt, str) else tgt
        cats = t.get("categories")
        if cats is not None and (isinstance(cats, bool) or not isinstance(cats, int) or not 0 <= cats <= 10**6):
            raise InputError(f"{w}.categories must be an integer between 0 and 1000000")
        tile["categories"] = cats
        out.append(tile)
    d["tiles"] = out
    return d


def lint(d: dict) -> list[dict]:
    findings: list[dict] = []

    def add(sev, rule, where, msg):
        findings.append({"severity": sev, "rule": rule, "tile": where, "message": msg})

    if not d["question"]:
        add("error", "missing-question", None,
            "state the one question this dashboard answers; split it if there are several")
    tiles = d["tiles"]
    headline = [t for t in tiles if t["headline"]]
    if len(headline) > MAX_HEADLINE:
        add("error", "too-many-headline-kpis", None,
            f"{len(headline)} headline KPIs: keep 3-{IDEAL_HEADLINE} (at most {MAX_HEADLINE}); move the rest to "
            "drill-down pages")
    elif len(headline) > IDEAL_HEADLINE:
        add("warning", "headline-kpis-above-5", None, f"{len(headline)} headline KPIs: 3-{IDEAL_HEADLINE} read best")
    elif not headline:
        add("warning", "no-headline-kpi", None, "no headline KPI: mark the 3-5 numbers that answer the question")
    if len(tiles) > MAX_TILES_WARN:
        add("warning", "too-many-tiles", None,
            f"{len(tiles)} tiles: slow to load and to read; split into a summary and drill-down pages")
    seen: set[str] = set()
    windows = {t["time_window"].lower() for t in tiles}
    mixed = len(windows) > 1
    for t in tiles:
        tid = t["id"]
        if tid in seen:
            add("error", "duplicate-id", tid, "tile ids must be unique")
        seen.add(tid)
        if not t["definition"]:
            add("error", "missing-definition", tid,
                f"'{t['metric']}' has no definition next to the number (formula, filters, source)")
        if not (t["owner"] or d["owner"]):
            add("error", "missing-owner", tid, "no owner: who answers questions and fixes it when it breaks?")
        if not (t["refresh"] or d["refresh"]):
            add("error", "missing-freshness", tid, "no refresh schedule: show a 'data as of' timestamp")
        if mixed and t["time_window"].lower() not in t["title"].lower():
            add("error", "unlabelled-mixed-windows", tid,
                f"dashboard mixes time windows ({', '.join(sorted(windows))}); put '{t['time_window']}' in "
                "the tile title or align the windows")
        if t["headline"]:
            if not t["comparison"]:
                add("error", "headline-without-comparison", tid,
                    "a KPI without a comparison (previous period, same period last year) cannot be judged")
            if t["target"] is None:
                add("warning", "headline-without-target", tid, "add a target or threshold so 'good' is explicit")
        chart = t["chart"]
        if chart not in SUPPORTED_CHARTS:
            hint = " (dual axes and 3D distort comparisons)" if ("dual" in chart or "3d" in chart) else ""
            add("error", "unsupported-chart", tid,
                f"chart '{chart}' is not supported{hint}; use one of: {', '.join(sorted(SUPPORTED_CHARTS))}")
        if chart == "gauge":
            add("warning", "gauge-chart", tid, "gauges use a lot of space for one number: use a KPI or bullet chart")
        if chart in ("pie", "donut") and t["categories"] is not None and t["categories"] > MAX_PIE_SLICES:
            add("error", "pie-too-many-slices", tid,
                f"{t['categories']} slices: use a sorted bar chart (pie/donut only for <= {MAX_PIE_SLICES})")
        if chart in ZERO_BASELINE_CHARTS and t["y_axis_zero"] is False:
            add("error", "bar-zero-baseline", tid, f"{chart} encodes length: the value axis must start at zero")
        if t["status_colour_only"]:
            add("warning", "colour-only-status", tid,
                "status shown only by colour: add text, an icon or an arrow (colour-blind readers)")
    return findings


def render(d: dict, findings: list[dict]) -> str:
    if not findings:
        return f"{d['title']}: OK ({len(d['tiles'])} tiles, no findings)"
    lines = [f"{d['title']}:"]
    for f in findings:
        where = f["tile"] or "(dashboard)"
        lines.append(f"  {f['severity'].upper():7} {f['rule']:27} {where}: {f['message']}")
    errors = sum(f["severity"] == "error" for f in findings)
    lines.append(f"{errors} error(s), {len(findings) - errors} warning(s)")
    return "\n".join(lines)


def load_json(path: str):
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    if size > MAX_BYTES:
        raise InputError(f"{path}: larger than {MAX_BYTES} bytes")
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as e:
        raise InputError(f"{path}: not valid JSON ({e})") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Lint a dashboard spec for KPI hierarchy, definitions and freshness.")
    ap.add_argument("spec", help="dashboard spec JSON")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        d = validate(load_json(a.spec))
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    findings = lint(d)
    errors = sum(f["severity"] == "error" for f in findings)
    if a.json:
        print(json.dumps({"title": d["title"], "tiles": len(d["tiles"]), "errors": errors,
                          "warnings": len(findings) - errors, "findings": findings}, indent=2))
    else:
        print(render(d, findings))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
