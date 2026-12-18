#!/usr/bin/env python3
"""Pick an honest chart for a question, and lint Vega-Lite specs for misleading encodings.

Subcommands
  recommend SPEC.json   a small JSON description of the question and the data, e.g.
                          {"question": "trend", "series": 3, "categories": 0, "points": 52,
                           "time_ordered": true, "parts_of_whole": false}
                        keys: question (comparison | trend | distribution | part_to_whole | relationship |
                        ranking | geo), series (>= 1), categories (>= 0), points (>= 1), time_ordered,
                        parts_of_whole, variables (>= 1, relationship), values_are_rates (geo),
                        long_labels. Unknown keys are errors (typos should not pass silently).
                        Prints recommended charts with reasons, charts to avoid, and encoding rules.
  lint SPEC.vl.json     checks a Vega-Lite spec (top level, layers, concat, facet/repeat):
                          error   bar-zero-baseline     bar length on a scale without zero (zero:false,
                                                        a domain not containing 0, or a log scale)
                          error   pie-too-many-slices   arc mark with more than 5 categories
                          error   dual-axis             layer with resolve.scale.y "independent"
                          error   categorical-on-quant  categorical/rainbow scheme on a quantitative colour
                          warning too-many-colours      more than 8 colours in one nominal colour channel
                          warning missing-axis-title    x/y field without an explicit title
                          warning unknown-slice-count   arc mark with no inline data to count categories

Exit codes: recommend 0 = done; lint 0 = no errors (warnings allowed), 1 = errors; 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

MAX_BYTES = 2_000_000
MAX_INT = 1_000_000_000
QUESTIONS = ("comparison", "trend", "distribution", "part_to_whole", "relationship", "ranking", "geo")
INT_KEYS = {"series": 1, "categories": 0, "points": 1, "variables": 1}
BOOL_KEYS = ("time_ordered", "parts_of_whole", "values_are_rates", "long_labels")
CATEGORICAL_SCHEMES = {
    "accent", "category10", "category20", "category20b", "category20c", "dark2", "paired", "pastel1",
    "pastel2", "set1", "set2", "set3", "tableau10", "tableau20", "observable10", "rainbow", "sinebow",
}
MAX_PIE_SLICES = 5
MAX_COLOURS = 8
COMPOSITES = ("layer", "concat", "hconcat", "vconcat")

ENCODING_RULES = [
    "Bars and areas encode length: start the value axis at zero.",
    "No dual y axes by default: use two aligned charts or index both series to 100.",
    "No 3D, no pie/donut with more than 5 slices; sort bars by value unless the categories have an order.",
    "Colour-blind-safe palettes (Okabe-Ito, viridis, ColorBrewer); sequential for magnitude, diverging only "
    "around a meaningful midpoint, categorical only for unordered groups, at most 8 colours.",
    "Label series directly instead of a legend where possible; title axes with units.",
    "Never rely on colour alone: add labels, shapes or position.",
]


class InputError(ValueError):
    pass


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


# ---------------------------------------------------------------- recommend

def validate_question(spec) -> dict:
    if not isinstance(spec, dict):
        raise InputError("spec must be a JSON object")
    unknown = sorted(set(spec) - {"question", *INT_KEYS, *BOOL_KEYS})
    if unknown:
        raise InputError(f"unknown keys: {', '.join(unknown)}")
    q = spec.get("question")
    if q not in QUESTIONS:
        raise InputError(f"question must be one of {', '.join(QUESTIONS)}")
    out = {"question": q}
    defaults = {"series": 1, "categories": 0, "points": 1, "variables": 2}
    for k, lo in INT_KEYS.items():
        v = spec.get(k, defaults[k])
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= MAX_INT:
            raise InputError(f"{k} must be an integer between {lo} and {MAX_INT}")
        out[k] = v
    for k in BOOL_KEYS:
        v = spec.get(k, False)
        if not isinstance(v, bool):
            raise InputError(f"{k} must be true or false")
        out[k] = v
    return out


def recommend(s: dict) -> dict:
    q, series, cats, pts = s["question"], s["series"], s["categories"], s["points"]
    rec: list[dict] = []
    avoid: list[dict] = []
    notes: list[str] = []

    def r(chart, why):
        rec.append({"chart": chart, "why": why})

    def a(chart, why):
        avoid.append({"chart": chart, "why": why})

    if q == "comparison":
        if s["time_ordered"]:
            notes.append("Time-ordered comparison is a trend question: see the line-chart guidance.")
        orient = "horizontal bar" if (cats > 7 or s["long_labels"]) else "bar"
        if series == 1:
            r(f"sorted {orient}", "length on a common zero baseline is the most accurate comparison")
            if cats > 30:
                r("top-N bar plus 'other'", f"{cats} bars are unreadable; show the top 10-15")
        elif series <= 3:
            r(f"grouped {orient}", f"{series} series side by side on one baseline")
            r("dot plot", "compact, and does not need a zero baseline because it encodes position")
        else:
            r("small multiples of bars", f"{series} series in one grouped bar is a colour puzzle")
            r("heatmap", "categories x series with a sequential palette, values labelled")
        a("stacked bar for comparing non-first segments", "only the bottom segment shares a baseline")
        a("3D bars", "perspective distorts length")
    elif q == "trend":
        if not s["time_ordered"]:
            notes.append("A trend needs a time-ordered axis; set time_ordered or rethink the question.")
        if pts < 7:
            r("column chart", f"{pts} time points are discrete periods; bars read better than a line")
        else:
            r("line chart", "position along a continuous time axis shows change and rate")
        if s["parts_of_whole"] and series <= 5:
            r("stacked area or 100% stacked columns", "composition over time with few parts")
        if series > 5:
            r("small multiples or highlight-one line", f"{series} overlapping lines become spaghetti")
        else:
            notes.append("Label each line at its end instead of a legend.")
        a("dual y axes", "the visual crossing point is arbitrary; index to 100 or use two panels")
        a("pie per period", "angles cannot be compared across pies")
    elif q == "distribution":
        groups = max(series, cats)
        if pts < 30:
            r("strip / dot plot", f"with {pts} points show every point; summaries hide them")
        else:
            r("histogram", "shape, skew and modes; try 2-3 bin widths before choosing")
            r("ECDF", "no binning choice; percentiles read directly")
        if groups > 1:
            r("box plot or violin per group (with points if n is small)", f"compares {groups} distributions")
            if groups > 6:
                r("ridgeline", f"{groups} groups stacked compactly")
        a("bar of the mean only", "hides spread, outliers and sample size")
    elif q == "part_to_whole":
        if series > 1:
            r("100% stacked bar", "compares composition across groups")
        if cats <= MAX_PIE_SLICES and series == 1:
            r("bar (or pie/donut with labels)", f"{cats} parts: a pie is acceptable if values are labelled")
        else:
            r("sorted bar", f"{cats} parts are easier to compare as lengths")
            if cats > 20:
                r("treemap", "many hierarchical parts; label the largest")
        if not s["parts_of_whole"]:
            notes.append("Values must sum to a meaningful whole; otherwise this is a comparison question.")
        a(f"pie/donut with more than {MAX_PIE_SLICES} slices", "small angles are indistinguishable")
        a("3D pie", "perspective inflates front slices")
    elif q == "relationship":
        v = s["variables"]
        if v <= 2:
            if pts > 5000:
                r("hexbin / 2D density", f"{pts} points overplot; show density")
            else:
                r("scatter plot", "two quantitative variables; add a trend line only if justified")
        elif v == 3:
            r("scatter with colour or size for the third variable", "size for magnitude, colour for group")
        else:
            r("scatterplot matrix or correlation heatmap", f"{v} variables pairwise")
        if s["time_ordered"]:
            r("connected scatter", "shows how the relationship moved over time")
        a("dual-axis line chart", "implies a relationship through arbitrary scaling")
    elif q == "ranking":
        r("sorted horizontal bar", "order is the message; long labels fit")
        if cats > 20:
            r("top-N bar", f"{cats} items: show top 10-15 and say so in the title")
        if s["time_ordered"]:
            r("slope chart (2 periods) or bump chart", "change in rank over time")
        a("unsorted bar", "makes the reader do the ranking")
    else:  # geo
        if s["values_are_rates"]:
            r("choropleth", "rates (per capita, %) are comparable between regions of different size")
        else:
            r("proportional symbol map", "counts scale with population; area-filled regions mislead")
            notes.append("For a choropleth, normalise counts to rates first.")
        r("sorted bar of regions", "if location is not the point, a bar is more precise than a map")
        a("choropleth of raw counts", "large or populous regions dominate regardless of the rate")
        a("rainbow colour scale", "not perceptually ordered; use a sequential palette")
    if series > MAX_COLOURS:
        notes.append(f"{series} series exceed {MAX_COLOURS} distinguishable colours: facet or highlight.")
    return {"input": s, "recommend": rec, "avoid": avoid, "notes": notes, "encoding_rules": ENCODING_RULES}


def render_recommend(res: dict) -> str:
    lines = [f"Question: {res['input']['question']}", "Recommended:"]
    lines += [f"  - {x['chart']}: {x['why']}" for x in res["recommend"]]
    lines.append("Avoid:")
    lines += [f"  - {x['chart']}: {x['why']}" for x in res["avoid"]]
    if res["notes"]:
        lines.append("Notes:")
        lines += [f"  - {n}" for n in res["notes"]]
    lines.append("Encoding rules:")
    lines += [f"  - {n}" for n in res["encoding_rules"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- lint (Vega-Lite)

def _mark_type(unit: dict) -> str | None:
    m = unit.get("mark")
    if isinstance(m, str):
        return m
    if isinstance(m, dict) and isinstance(m.get("type"), str):
        return m["type"]
    return None


def iter_units(spec: dict, path: str, data, encoding: dict):
    """Yield (path, unit, inline_values, merged_encoding) for every unit spec."""
    if not isinstance(spec, dict):
        return
    d = spec.get("data")
    if isinstance(d, dict):
        data = d.get("values") if isinstance(d.get("values"), list) else None
    enc = dict(encoding)
    if isinstance(spec.get("encoding"), dict):
        enc.update(spec["encoding"])
    if "mark" in spec:
        yield path, spec, data, enc
    for key in COMPOSITES:
        children = spec.get(key)
        if isinstance(children, list):
            for i, child in enumerate(children):
                # only layers inherit encodings; concatenated views are independent
                yield from iter_units(child, f"{path}.{key}[{i}]", data, enc if key == "layer" else {})
    if isinstance(spec.get("spec"), dict):  # facet / repeat
        yield from iter_units(spec["spec"], f"{path}.spec", data, enc)


def iter_composites(spec, path: str):
    if not isinstance(spec, dict):
        return
    yield path, spec
    for key in COMPOSITES:
        if isinstance(spec.get(key), list):
            for i, child in enumerate(spec[key]):
                yield from iter_composites(child, f"{path}.{key}[{i}]")
    if isinstance(spec.get("spec"), dict):
        yield from iter_composites(spec["spec"], f"{path}.spec")


def _distinct(values, field) -> int | None:
    if values is None or not isinstance(field, str):
        return None
    return len({json.dumps(row.get(field), sort_keys=True) for row in values if isinstance(row, dict)})


def _scheme_name(scale: dict) -> str | None:
    s = scale.get("scheme")
    if isinstance(s, dict):
        s = s.get("name")
    return s.lower() if isinstance(s, str) else None


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def lint_spec(spec) -> list[dict]:
    if not isinstance(spec, dict):
        raise InputError("Vega-Lite spec must be a JSON object")
    findings: list[dict] = []

    def add(sev, rule, where, msg):
        findings.append({"severity": sev, "rule": rule, "path": where, "message": msg})

    units = list(iter_units(spec, "$", None, {}))
    if not units:
        raise InputError("no 'mark' found: is this a Vega-Lite spec?")
    for where, unit, values, enc in units:
        mark = _mark_type(unit)
        for ch in ("x", "y"):
            c = enc.get(ch)
            if not isinstance(c, dict):
                continue
            scale = c.get("scale") if isinstance(c.get("scale"), dict) else {}
            if mark == "bar" and c.get("type") == "quantitative" and not c.get("bin") \
                    and f"{ch}2" not in enc:
                dom = scale.get("domain")
                bad = scale.get("zero") is False or scale.get("type") == "log"
                if isinstance(dom, list) and len(dom) == 2 and all(_num(v) for v in dom):
                    bad = bad or not (min(dom) <= 0 <= max(dom))
                if bad:
                    add("error", "bar-zero-baseline", f"{where}.encoding.{ch}",
                        "bar length must start at zero: remove zero:false / the non-zero domain / log scale, "
                        "or use a dot plot or line")
            if "field" in c or "aggregate" in c:
                axis = c.get("axis", {})
                titled = "title" in c or (isinstance(axis, dict) and "title" in axis)
                if axis is not None and not titled:
                    add("warning", "missing-axis-title", f"{where}.encoding.{ch}",
                        f"axis '{c.get('field', c.get('aggregate'))}' has no explicit title (add units)")
        color = enc.get("color")
        if isinstance(color, dict):
            scale = color.get("scale") if isinstance(color.get("scale"), dict) else {}
            scheme = _scheme_name(scale)
            if color.get("type") == "quantitative" and scheme in CATEGORICAL_SCHEMES:
                add("error", "categorical-on-quant", f"{where}.encoding.color",
                    f"scheme '{scheme}' is categorical/rainbow on quantitative data: use a sequential "
                    "(viridis, blues) or diverging scheme")
            if color.get("type") in ("nominal", "ordinal", None):
                n = _distinct(values, color.get("field"))
                rng = scale.get("range")
                if isinstance(rng, list) and len(rng) > MAX_COLOURS:
                    n = max(n or 0, len(rng))
                if n is not None and n > MAX_COLOURS and mark != "arc":
                    add("warning", "too-many-colours", f"{where}.encoding.color",
                        f"{n} colours: more than {MAX_COLOURS} cannot be told apart; facet, group into "
                        "'other' or highlight one")
        if mark == "arc":
            field = None
            for ch in ("color", "theta"):
                c = enc.get(ch)
                if isinstance(c, dict) and c.get("type") in ("nominal", "ordinal"):
                    field = c.get("field")
                    break
            if field is None and isinstance(color, dict):
                field = color.get("field")
            n = _distinct(values, field)
            if n is None:
                n = len(values) if isinstance(values, list) and field is None else None
            if n is None:
                add("warning", "unknown-slice-count", where,
                    f"arc mark without inline data: check there are at most {MAX_PIE_SLICES} slices")
            elif n > MAX_PIE_SLICES:
                add("error", "pie-too-many-slices", where,
                    f"{n} slices: more than {MAX_PIE_SLICES} are unreadable; use a sorted bar chart")
    for where, node in iter_composites(spec, "$"):
        res = node.get("resolve")
        if "layer" in node and isinstance(res, dict):
            for kind in ("scale", "axis"):
                part = res.get(kind)
                if isinstance(part, dict) and part.get("y") == "independent":
                    add("error", "dual-axis", f"{where}.resolve.{kind}.y",
                        "independent y in a layer creates dual axes: use two aligned panels or index to 100")
                    break
    return findings


def render_lint(path: str, findings: list[dict]) -> str:
    if not findings:
        return f"{path}: OK (no findings)"
    lines = [f"{path}:"]
    lines += [f"  {f['severity'].upper():7} {f['rule']:22} {f['path']}: {f['message']}" for f in findings]
    errors = sum(f["severity"] == "error" for f in findings)
    lines.append(f"{errors} error(s), {len(findings) - errors} warning(s)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chart recommendation and Vega-Lite honesty lint.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rc = sub.add_parser("recommend", help="recommend charts for a question spec (JSON)")
    rc.add_argument("spec")
    rc.add_argument("--json", action="store_true")
    li = sub.add_parser("lint", help="lint a Vega-Lite JSON spec")
    li.add_argument("spec")
    li.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        data = load_json(a.spec)
        if a.cmd == "recommend":
            res = recommend(validate_question(data))
            print(json.dumps(res, indent=2) if a.json else render_recommend(res))
            return 0
        findings = lint_spec(data)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    errors = sum(f["severity"] == "error" for f in findings)
    print(json.dumps({"file": a.spec, "errors": errors, "findings": findings}, indent=2) if a.json
          else render_lint(a.spec, findings))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
