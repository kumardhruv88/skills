#!/usr/bin/env python3
"""Profile a CSV, check it against data-quality rules, and measure drift between two snapshots.

Subcommands
  profile FILE.csv               per column: inferred type, null %, distinct, min/max, top values, and issues:
                                 mixed types, leading/trailing spaces, sentinel values (-999, "N/A",
                                 1900-01-01 ...), textual nulls ("NULL", "None"), leading zeros, non-ISO dates,
                                 invisible characters (NBSP, zero-width, stray BOM), mixed-script lookalikes
                                 (Latin + Cyrillic/Greek in one value) and case/spacing variants of one value.
                                 File level: BOM, non-UTF-8 bytes, duplicate/blank headers, ragged rows,
                                 exact duplicate rows. Sentinels are excluded from type inference and min/max.
  check FILE.csv --rules R.json  rules per column: not_null, unique, type, min, max, min_date, max_date,
                                 allowed, regex (fullmatch, pattern <= 200 chars), max_null_pct,
                                 max_age_days (freshness against --now), references (values must exist in a
                                 column of another CSV); and row_count {min, max}. Exit 1 on any failure.
  drift BASE.csv CURRENT.csv     population stability index (PSI) per shared column: numeric columns binned
                                 on baseline quantiles, categorical columns by category share; null-rate
                                 change; added/removed columns. Exit 1 when PSI >= --threshold, a null rate
                                 moves more than --null-delta, or the column set changed.

Exit codes: 0 = done / all checks pass, 1 = check failures or drift, 2 = usage or input error.
Python 3.10+, standard library only, no network. Use --no-examples to keep cell values out of the output.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

MAX_BYTES = 200_000_000
MAX_ROWS = 2_000_000
MAX_FIELD = 1_000_000
MAX_RULES_BYTES = 1_000_000
MAX_DISTINCT = 200_000
MAX_REGEX_LEN = 200
MAX_MATCH_LEN = 1_000
EXAMPLE_LEN = 40

NULL_TOKENS = {"", "null", "none", "nan", "nil"}
TEXT_SENTINELS = {"n/a", "na", "#n/a", "-", "--", "?", "unknown", "missing", "tbd", "not available"}
NUM_SENTINELS = {-999.0, -9999.0, -99999.0, 9999.0, 99999.0, 999999.0, 9999999.0}
DATE_SENTINELS = {"1900-01-01", "1899-12-30", "1970-01-01", "0001-01-01", "2099-12-31", "9999-12-31",
                  "0000-00-00"}
BOOLS = {"true", "false", "yes", "no"}
INT_RE = re.compile(r"[+-]?\d{1,30}")
FLOAT_RE = re.compile(r"[+-]?(?:\d{1,30}\.\d{0,30}|\.\d{1,30}|\d{1,30})(?:[eE][+-]?\d{1,4})?")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
DATETIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:?\d{2})?")
OTHER_DATE_RE = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}/\d{1,2}/\d{1,2}")
INVISIBLE = {0x00A0, 0x2007, 0x202F, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF, 0x00AD}
NESTED_QUANT_RE = re.compile(r"\([^()]{0,200}[+*}][^()]{0,200}\)\s{0,5}[+*{]")
WIDEN = {"integer": "number", "date": "datetime"}
TYPES = ("integer", "number", "date", "datetime", "boolean", "string")
RULE_KEYS = {"not_null", "unique", "type", "min", "max", "min_date", "max_date", "allowed", "regex",
             "max_null_pct", "max_age_days", "references"}


class InputError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- reading

def read_csv(path: str, delimiter: str = ",") -> dict:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"file not found: {path}")
    size = p.stat().st_size
    if size > MAX_BYTES:
        raise InputError(f"{path} is larger than {MAX_BYTES} bytes; profile a sample instead")
    raw = p.read_bytes()
    issues = []
    if raw.startswith(b"\xef\xbb\xbf"):
        issues.append({"issue": "bom", "detail": "file starts with a UTF-8 byte-order mark; readers that do not "
                                                 "strip it see a first column named '\\ufeff<name>'"})
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        issues.append({"issue": "not_utf8", "detail": f"invalid UTF-8 at byte {e.start}; decoded as Latin-1"})
        text = raw.decode("latin-1")
    csv.field_size_limit(MAX_FIELD)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        raise InputError(f"{path} is empty") from None
    except csv.Error as e:
        raise InputError(f"{path}: CSV error: {e}") from None
    if not header or all(not h.strip() for h in header):
        raise InputError(f"{path} has no header row")
    names = [h.strip() for h in header]
    for i, (h, n) in enumerate(zip(header, names)):
        if not n:
            issues.append({"issue": "blank_header", "detail": f"column {i + 1} has no name"})
        elif h != n:
            issues.append({"issue": "header_whitespace", "detail": f"column {n!r} has spaces around its name"})
    dup = [n for n, c in Counter(names).items() if c > 1 and n]
    if dup:
        issues.append({"issue": "duplicate_header", "detail": f"repeated column names: {', '.join(dup)}"})
    rows, ragged = [], 0
    try:
        for rec in reader:
            if not rec:
                continue
            if len(rec) != len(names):
                ragged += 1
                rec = (rec + [""] * len(names))[: len(names)]
            rows.append(rec)
            if len(rows) > MAX_ROWS:
                raise InputError(f"{path} has more than {MAX_ROWS} rows; profile a sample instead")
    except csv.Error as e:
        raise InputError(f"{path}: CSV error near line {reader.line_num}: {e}") from None
    if ragged:
        issues.append({"issue": "ragged_rows", "detail": f"{ragged} rows have a different number of fields than "
                                                         f"the header (padded or cut)"})
    return {"path": path, "names": names, "rows": rows, "issues": issues}


# ---------------------------------------------------------------------------------------------- classify

def is_null(v: str) -> bool:
    return v.strip().lower() in NULL_TOKENS


def parse_number(s: str) -> float | None:
    if not FLOAT_RE.fullmatch(s):
        return None
    x = float(s)
    return x if math.isfinite(x) else None


def parse_date(s: str) -> date | None:
    try:
        if DATE_RE.fullmatch(s):
            return date.fromisoformat(s)
        if DATETIME_RE.fullmatch(s):
            return datetime.strptime(s[:10], "%Y-%m-%d").date() if _valid_dt(s) else None
    except ValueError:
        return None
    return None


def _valid_dt(s: str) -> bool:
    try:
        datetime.strptime(s[:16].replace("T", " "), "%Y-%m-%d %H:%M")
        return True
    except ValueError:
        return False


def classify(s: str) -> str:
    """Type of a stripped, non-null value."""
    if INT_RE.fullmatch(s):
        return "integer"
    if parse_number(s) is not None:
        return "number"
    if DATE_RE.fullmatch(s) and parse_date(s):
        return "date"
    if DATETIME_RE.fullmatch(s) and parse_date(s):
        return "datetime"
    if s.lower() in BOOLS:
        return "boolean"
    return "string"


def sentinel(s: str) -> bool:
    if s.lower() in TEXT_SENTINELS or s in DATE_SENTINELS or s[:10] in DATE_SENTINELS and DATETIME_RE.fullmatch(s):
        return True
    x = parse_number(s)
    return x is not None and x in NUM_SENTINELS


def norm_variant(s: str) -> str:
    s = "".join(ch for ch in unicodedata.normalize("NFKC", s) if ord(ch) not in INVISIBLE
                and unicodedata.category(ch) != "Cf")
    return " ".join(s.split()).casefold()


def scripts_in(s: str) -> set[str]:
    found = set()
    for ch in s:
        if ch.isalpha():
            if ch.isascii():
                found.add("LATIN")
            else:
                name = unicodedata.name(ch, "")
                for sc in ("CYRILLIC", "GREEK"):
                    if name.startswith(sc):
                        found.add(sc)
    return found


def short(v: str) -> str:
    v = v.encode("unicode_escape").decode("ascii") if any(not ch.isprintable() or ord(ch) in INVISIBLE
                                                             for ch in v) else v
    return v if len(v) <= EXAMPLE_LEN else v[: EXAMPLE_LEN - 3] + "..."


def quoted(items: list[str]) -> str:
    return ", ".join("'" + x + "'" for x in items)


# ---------------------------------------------------------------------------------------------- profile

def profile_column(name: str, values: list[str], top: int, examples: bool) -> dict:
    n = len(values)
    nulls = textual_nulls = 0
    types: Counter = Counter()
    type_rows: dict[str, list[int]] = {}
    counts: Counter = Counter()
    sentinels: Counter = Counter()
    issues: dict[str, dict] = {}
    nums, dates, lengths = [], [], []
    distinct_capped = False

    def flag(issue, row, value=None):
        d = issues.setdefault(issue, {"issue": issue, "count": 0, "rows": [], "examples": []})
        d["count"] += 1
        if len(d["rows"]) < 5:
            d["rows"].append(row)
        if examples and value is not None and len(d["examples"]) < 3 and short(value) not in d["examples"]:
            d["examples"].append(short(value))

    for i, v in enumerate(values):
        row = i + 2  # line 1 is the header
        s = v.strip()
        if s.lower() in NULL_TOKENS:
            nulls += 1
            if s:
                textual_nulls += 1
                flag("textual_null", row, v)
            continue
        if v != s:
            flag("leading_trailing_space", row, v)
        if any(ord(ch) in INVISIBLE or unicodedata.category(ch) == "Cf" for ch in v):
            flag("invisible_character", row, v)
        if len(scripts_in(s)) > 1:
            flag("mixed_script_lookalike", row, v)
        if len(counts) < MAX_DISTINCT or s in counts:
            counts[s] += 1
        else:
            distinct_capped = True
        if sentinel(s):
            sentinels[s] += 1
            flag("sentinel_value", row, v)
            continue
        t = classify(s)
        types[t] += 1
        type_rows.setdefault(t, [])
        if len(type_rows[t]) < 3:
            type_rows[t].append(row)
        if t in ("integer", "number"):
            nums.append(int(s) if t == "integer" else float(s))
            if t == "integer" and len(s.lstrip("+-")) > 1 and s.lstrip("+-").startswith("0"):
                flag("leading_zeros", row, v)
        elif t in ("date", "datetime"):
            dates.append(parse_date(s))
        else:
            lengths.append(len(s))
            if OTHER_DATE_RE.fullmatch(s):
                flag("non_iso_date", row, v)

    merged = Counter()  # integer+number -> number, date+datetime -> datetime; a single type keeps its name
    for t, c in types.items():
        merged[WIDEN.get(t, t) if len(types) > 1 else t] += c
    if not merged:
        inferred = "empty"
    elif len(merged) == 1:
        inferred = next(iter(merged))
    else:
        inferred = "mixed"
        dominant = merged.most_common(1)[0][0]
        minority = {t: c for t, c in merged.items() if t != dominant}
        d = {"issue": "mixed_types", "count": sum(minority.values()), "types": dict(merged),
             "rows": sorted(r for t, rs in type_rows.items()
                            if WIDEN.get(t, t) != dominant for r in rs)[:5],
             "examples": []}
        if examples:
            for i, v in enumerate(values):
                s = v.strip()
                if (not is_null(v) and not sentinel(s)
                        and WIDEN.get(classify(s), classify(s)) != dominant):
                    d["examples"].append(short(v))
                    if len(d["examples"]) >= 3:
                        break
        issues["mixed_types"] = d

    # values that differ only by case, spacing, invisible characters or compatibility forms
    if not distinct_capped and inferred in ("string", "mixed", "boolean"):
        raw_groups: dict[str, set[str]] = {}
        for v in values:  # raw values, so variants that differ only by surrounding spaces are caught too
            if not is_null(v):
                raw_groups.setdefault(norm_variant(v), set()).add(v)
        variants = [sorted(g) for g in raw_groups.values() if len(g) > 1]
        if variants:
            issues["inconsistent_variants"] = {
                "issue": "inconsistent_variants", "count": len(variants), "rows": [],
                "examples": [" | ".join(short(x) for x in g[:4]) for g in variants[:3]] if examples else []}

    non_null = n - nulls
    distinct = len(counts)
    col = {"name": name, "type": inferred, "rows": n, "nulls": nulls,
           "null_pct": round(100 * nulls / n, 2) if n else 0.0,
           "distinct": distinct, "distinct_capped": distinct_capped,
           "unique": not distinct_capped and non_null > 0 and distinct == non_null,
           "type_counts": dict(types), "sentinels": dict(sentinels) if examples else sum(sentinels.values())}
    if nums:
        col.update({"min": min(nums), "max": max(nums), "mean": round(math.fsum(nums) / len(nums), 6)})
    if dates:
        col.update({"min": min(dates).isoformat(), "max": max(dates).isoformat()})
    if lengths and not nums and not dates:
        col.update({"min_length": min(lengths), "max_length": max(lengths)})
    if examples:
        col["top_values"] = [{"value": short(v), "count": c} for v, c in counts.most_common(top)]
    if non_null and distinct == 1:
        issues["constant"] = {"issue": "constant", "count": n, "rows": [], "examples": []}
    if non_null == 0:
        issues["all_null"] = {"issue": "all_null", "count": n, "rows": [], "examples": []}
    col["issues"] = list(issues.values())
    return col


def profile(data: dict, top: int, examples: bool) -> dict:
    names, rows = data["names"], data["rows"]
    file_issues = list(data["issues"])
    dup_rows = sum(c - 1 for c in Counter(tuple(r) for r in rows).values() if c > 1)
    if dup_rows:
        file_issues.append({"issue": "duplicate_rows", "detail": f"{dup_rows} rows are exact copies of an "
                                                                 f"earlier row"})
    cols = [profile_column(nm or f"column_{i + 1}", [r[i] for r in rows], top, examples)
            for i, nm in enumerate(names)]
    return {"file": data["path"], "rows": len(rows), "columns": len(names), "file_issues": file_issues,
            "profile": cols, "issue_count": len(file_issues) + sum(len(c["issues"]) for c in cols)}


def render_profile(r: dict) -> str:
    lines = [f"{r['file']}: {r['rows']} rows x {r['columns']} columns, {r['issue_count']} issue(s)"]
    lines += [f"  FILE  {i['issue']}: {i['detail']}" for i in r["file_issues"]]
    for c in r["profile"]:
        rng = ""
        if "min" in c:
            rng = f" min={c['min']} max={c['max']}"
        elif "min_length" in c:
            rng = f" len={c['min_length']}..{c['max_length']}"
        uniq = " unique" if c["unique"] else ""
        lines.append(f"  {c['name']}: {c['type']}, nulls {c['null_pct']}%, distinct {c['distinct']}"
                     f"{'+' if c['distinct_capped'] else ''}{uniq}{rng}")
        if c.get("top_values"):
            lines.append("      top: " + ", ".join(f"{t['value']!r} x{t['count']}" for t in c["top_values"]))
        for i in c["issues"]:
            ex = f" e.g. {quoted(i['examples'])}" if i.get("examples") else ""
            rows = f" rows {i['rows']}" if i.get("rows") else ""
            lines.append(f"      ! {i['issue']} ({i['count']}){rows}{ex}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- check

def _num(v, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise InputError(f"{where} must be a finite number")
    return float(v)


def _iso(v, where: str) -> date:
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        raise InputError(f"{where} must be an ISO date string YYYY-MM-DD")
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise InputError(f"{where} is not a valid date: {v!r}") from None


def load_rules(path: str) -> tuple[dict, Path]:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"rules file not found: {path}")
    if p.stat().st_size > MAX_RULES_BYTES:
        raise InputError("rules file is too large")
    try:
        rules = json.loads(p.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise InputError(f"rules file is not valid JSON: {e}") from None
    if not isinstance(rules, dict) or set(rules) - {"columns", "row_count", "description"}:
        raise InputError("rules must be an object with 'columns' and optional 'row_count', 'description'")
    cols = rules.get("columns")
    if not isinstance(cols, dict) or not cols:
        raise InputError("'columns' must be a non-empty object of column name -> rules")
    for name, spec in cols.items():
        where = f"columns.{name}"
        if not isinstance(spec, dict) or not spec:
            raise InputError(f"{where} must be a non-empty object")
        unknown = set(spec) - RULE_KEYS
        if unknown:
            raise InputError(f"{where}: unknown rule(s) {sorted(unknown)}; allowed: {sorted(RULE_KEYS)}")
        for k in ("not_null", "unique"):
            if k in spec and not isinstance(spec[k], bool):
                raise InputError(f"{where}.{k} must be true or false")
        if "type" in spec and spec["type"] not in TYPES:
            raise InputError(f"{where}.type must be one of {', '.join(TYPES)}")
        for k in ("min", "max"):
            if k in spec:
                _num(spec[k], f"{where}.{k}")
        if "min" in spec and "max" in spec and spec["min"] > spec["max"]:
            raise InputError(f"{where}: min is greater than max")
        for k in ("min_date", "max_date"):
            if k in spec:
                _iso(spec[k], f"{where}.{k}")
        if "max_null_pct" in spec and not 0 <= _num(spec["max_null_pct"], f"{where}.max_null_pct") <= 100:
            raise InputError(f"{where}.max_null_pct must be between 0 and 100")
        if "max_age_days" in spec and _num(spec["max_age_days"], f"{where}.max_age_days") < 0:
            raise InputError(f"{where}.max_age_days must be >= 0")
        if "allowed" in spec:
            a = spec["allowed"]
            if (not isinstance(a, list) or not a or len(a) > 10_000
                    or not all(isinstance(x, str) for x in a)):
                raise InputError(f"{where}.allowed must be a non-empty list of strings (at most 10000)")
        if "regex" in spec:
            rx = spec["regex"]
            if not isinstance(rx, str) or not rx or len(rx) > MAX_REGEX_LEN:
                raise InputError(f"{where}.regex must be a string of 1-{MAX_REGEX_LEN} characters")
            if NESTED_QUANT_RE.search(rx):
                raise InputError(f"{where}.regex has a nested quantifier such as (a+)+ (catastrophic "
                                 f"backtracking); simplify it")
            try:
                re.compile(rx)
            except re.error as e:
                raise InputError(f"{where}.regex does not compile: {e}") from None
        if "references" in spec:
            ref = spec["references"]
            if (not isinstance(ref, dict) or set(ref) != {"file", "column"}
                    or not all(isinstance(ref[k], str) and ref[k] for k in ref)):
                raise InputError(f"{where}.references must be {{\"file\": \"other.csv\", \"column\": \"id\"}}")
    rc = rules.get("row_count")
    if rc is not None:
        if not isinstance(rc, dict) or not rc or set(rc) - {"min", "max"}:
            raise InputError("row_count must be an object with 'min' and/or 'max'")
        for k in rc:
            if _num(rc[k], f"row_count.{k}") < 0:
                raise InputError(f"row_count.{k} must be >= 0")
    return rules, p.parent


def check(data: dict, rules: dict, base: Path, now: date, examples: bool) -> dict:
    results = []
    names, rows = data["names"], data["rows"]

    def res(column, rule, failed_rows, detail="", examples_=None):
        r = {"column": column, "rule": rule, "passed": not failed_rows, "failed": len(failed_rows),
             "rows": failed_rows[:5], "detail": detail}
        if examples and examples_:
            r["examples"] = examples_[:5]
        results.append(r)

    def agg(column, rule, ok, detail):
        results.append({"column": column, "rule": rule, "passed": ok, "failed": 0 if ok else 1, "rows": [],
                        "detail": detail})

    rc = rules.get("row_count")
    if rc:
        bad = ("min" in rc and len(rows) < rc["min"]) or ("max" in rc and len(rows) > rc["max"])
        agg(None, "row_count", not bad, f"{len(rows)} rows; expected {rc}")
    for name, spec in rules["columns"].items():
        if name not in names:
            agg(name, "column_exists", False, "column missing from file")
            continue
        idx = names.index(name)
        vals = [(i + 2, r[idx]) for i, r in enumerate(rows)]
        present = [(ln, v.strip()) for ln, v in vals if not is_null(v) and v.strip().lower() not in TEXT_SENTINELS]
        if spec.get("not_null"):
            res(name, "not_null", [ln for ln, v in vals if is_null(v) or v.strip().lower() in TEXT_SENTINELS],
                "empty, NULL-like or N/A-like values")
        if "max_null_pct" in spec:
            pct = 100 * (len(vals) - len(present)) / len(vals) if vals else 0.0
            agg(name, "max_null_pct", pct <= spec["max_null_pct"],
                f"null or N/A-like {pct:.2f}% (max {spec['max_null_pct']}%)")
        if spec.get("unique"):
            seen, dups = {}, []
            for ln, v in present:
                if v in seen:
                    dups.append(ln)
                seen.setdefault(v, ln)
            res(name, "unique", dups, "duplicate values (first occurrence not counted)")
        if "type" in spec:
            want = spec["type"]
            ok = {"integer": lambda s: bool(INT_RE.fullmatch(s)), "number": lambda s: parse_number(s) is not None,
                  "date": lambda s: bool(DATE_RE.fullmatch(s)) and parse_date(s) is not None,
                  "datetime": lambda s: parse_date(s) is not None,
                  "boolean": lambda s: s.lower() in BOOLS | {"0", "1"}, "string": lambda s: True}[want]
            bad = [(ln, v) for ln, v in present if not ok(v)]
            res(name, "type", [ln for ln, _ in bad], f"values that are not {want}", [short(v) for _, v in bad])
        if "min" in spec or "max" in spec:
            bad = []
            for ln, v in present:
                x = parse_number(v)
                if x is None or ("min" in spec and x < spec["min"]) or ("max" in spec and x > spec["max"]):
                    bad.append(ln)
            res(name, "range", bad, f"outside [{spec.get('min', '-inf')}, {spec.get('max', 'inf')}] or not numeric")
        if "min_date" in spec or "max_date" in spec:
            lo = _iso(spec["min_date"], "min_date") if "min_date" in spec else None
            hi = _iso(spec["max_date"], "max_date") if "max_date" in spec else None
            bad = []
            for ln, v in present:
                d = parse_date(v)
                if d is None or (lo and d < lo) or (hi and d > hi):
                    bad.append(ln)
            res(name, "date_range", bad, f"outside [{lo or '-'}, {hi or '-'}] or not an ISO date")
        if "allowed" in spec:
            allowed = set(spec["allowed"])
            bad = [(ln, v) for ln, v in vals if not is_null(v) and v not in allowed]
            res(name, "allowed", [ln for ln, _ in bad], "values outside the allowed set (exact match, spaces count)",
                sorted({short(v) for _, v in bad}))
        if "regex" in spec:
            rx = re.compile(spec["regex"])
            bad = [ln for ln, v in present if len(v) > MAX_MATCH_LEN or not rx.fullmatch(v)]
            res(name, "regex", bad, f"values not matching {spec['regex']!r} in full")
        if "max_age_days" in spec:
            ds = [d for _, v in present if (d := parse_date(v)) is not None]
            if not ds:
                agg(name, "max_age_days", False, "no parseable ISO dates")
            else:
                newest = max(ds)
                age = (now - newest).days
                agg(name, "max_age_days", age <= spec["max_age_days"],
                    f"newest {newest.isoformat()} is {age} day(s) old on {now.isoformat()} "
                    f"(max {spec['max_age_days']})")
        if "references" in spec:
            ref = spec["references"]
            other = read_csv(str((base / ref["file"]).resolve()))
            if ref["column"] not in other["names"]:
                raise InputError(f"references: column {ref['column']!r} not in {ref['file']}")
            j = other["names"].index(ref["column"])
            keys = {r[j].strip() for r in other["rows"]}
            bad = [ln for ln, v in present if v not in keys]
            res(name, "references", bad, f"values missing from {ref['file']}:{ref['column']}")
    failed = [r for r in results if not r["passed"]]
    return {"file": data["path"], "rows": len(rows), "checks": len(results), "failed": len(failed),
            "results": results}


def render_check(r: dict) -> str:
    lines = [f"{r['file']}: {r['checks']} checks, {r['failed']} failed"]
    for x in r["results"]:
        col = x["column"] or "(table)"
        if x["passed"]:
            lines.append(f"  ok    {col}.{x['rule']}" + (f": {x['detail']}" if x["rule"] in
                                                         ("max_age_days", "row_count") else ""))
        else:
            rows = f" rows {x['rows']}" if x["rows"] else ""
            ex = f" e.g. {quoted(x['examples'])}" if x.get("examples") else ""
            lines.append(f"  FAIL  {col}.{x['rule']}: {x['failed']} - {x['detail']}{rows}{ex}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- drift

EPS = 1e-4


def psi(expected: list[float], actual: list[float]) -> float:
    total = 0.0
    for e, a in zip(expected, actual):
        e, a = max(e, EPS), max(a, EPS)
        total += (a - e) * math.log(a / e)
    return total


def quantile_edges(xs: list[float], bins: int) -> list[float]:
    s = sorted(xs)
    edges = []
    for k in range(1, bins):
        pos = k * (len(s) - 1) / bins
        lo = int(math.floor(pos))
        val = s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (pos - lo)
        if not edges or val > edges[-1]:
            edges.append(val)
    return edges


def bin_shares(xs: list[float], edges: list[float]) -> list[float]:
    counts = [0] * (len(edges) + 1)
    for x in xs:
        lo, hi = 0, len(edges)
        while lo < hi:  # first edge >= x
            mid = (lo + hi) // 2
            if edges[mid] < x:
                lo = mid + 1
            else:
                hi = mid
        counts[lo] += 1
    return [c / len(xs) for c in counts]


def numeric_values(vals: list[str]) -> tuple[list[float], int]:
    nums, other = [], 0
    for v in vals:
        s = v.strip()
        if is_null(v) or sentinel(s):
            continue
        x = parse_number(s)
        if x is None:
            other += 1
        else:
            nums.append(x)
    return nums, other


def drift(base: dict, cur: dict, bins: int, threshold: float, null_delta: float, examples: bool) -> dict:
    added = [c for c in cur["names"] if c not in base["names"]]
    removed = [c for c in base["names"] if c not in cur["names"]]
    cols, warnings = [], []
    if min(len(base["rows"]), len(cur["rows"])) < 100:
        warnings.append("fewer than 100 rows in a snapshot: PSI is noisy on small samples")
    for name in [c for c in base["names"] if c in cur["names"]]:
        bv = [r[base["names"].index(name)] for r in base["rows"]]
        cv = [r[cur["names"].index(name)] for r in cur["rows"]]
        bnull = sum(is_null(v) for v in bv) / len(bv) if bv else 0.0
        cnull = sum(is_null(v) for v in cv) / len(cv) if cv else 0.0
        col = {"column": name, "null_rate_baseline": round(bnull, 4), "null_rate_current": round(cnull, 4)}
        bn, bother = numeric_values(bv)
        cn, cother = numeric_values(cv)
        numeric = (bn and cn and bother <= 0.05 * (len(bn) + bother) and cother <= 0.05 * (len(cn) + cother)
                   and len({*bn}) > 10)
        if numeric:
            edges = quantile_edges(bn, bins)
            col.update({"kind": "numeric", "psi": round(psi(bin_shares(bn, edges), bin_shares(cn, edges)), 4),
                        "mean_baseline": round(math.fsum(bn) / len(bn), 6),
                        "mean_current": round(math.fsum(cn) / len(cn), 6), "bins": len(edges) + 1})
        else:
            bc = Counter(v.strip() for v in bv if not is_null(v))
            cc = Counter(v.strip() for v in cv if not is_null(v))
            nb, nc = sum(bc.values()), sum(cc.values())
            if not nb or not nc:
                col.update({"kind": "empty", "psi": None})
                cols.append(col)
                continue
            keep = [k for k, _ in bc.most_common(20)]
            keep += [k for k, _ in cc.most_common(20) if k not in keep][: max(0, 30 - len(keep))]
            def shares(c, n):
                s = [c.get(k, 0) / n for k in keep]
                return s + [max(0.0, 1 - math.fsum(s))]
            es, as_ = shares(bc, nb), shares(cc, nc)
            changes = sorted(((k, es[i], as_[i]) for i, k in enumerate(keep)), key=lambda t: -abs(t[2] - t[1]))
            col.update({"kind": "categorical", "psi": round(psi(es, as_), 4),
                        "new_categories": len([k for k in cc if k not in bc]),
                        "missing_categories": len([k for k in bc if k not in cc])})
            if examples:
                col["top_share_changes"] = [{"value": short(k), "baseline": round(e, 4), "current": round(a, 4)}
                                            for k, e, a in changes[:5]]
        p = col["psi"]
        col["status"] = "stable" if p < 0.1 else ("moderate" if p < threshold else "major")
        col["null_shift"] = abs(cnull - bnull) > null_delta
        cols.append(col)
    drifted = [c["column"] for c in cols if c.get("psi") is not None and (c["psi"] >= threshold or c["null_shift"])]
    return {"baseline": base["path"], "current": cur["path"], "rows_baseline": len(base["rows"]),
            "rows_current": len(cur["rows"]), "added_columns": added, "removed_columns": removed,
            "threshold": threshold, "columns": cols, "drifted": drifted, "warnings": warnings,
            "failed": bool(drifted or added or removed)}


def render_drift(r: dict) -> str:
    lines = [f"baseline {r['baseline']} ({r['rows_baseline']} rows) -> current {r['current']} "
             f"({r['rows_current']} rows)"]
    if r["added_columns"] or r["removed_columns"]:
        lines.append(f"  SCHEMA added {r['added_columns']} removed {r['removed_columns']}")
    for c in r["columns"]:
        if c.get("psi") is None:
            lines.append(f"  {c['column']}: no values to compare")
            continue
        extra = ""
        if c["kind"] == "numeric":
            extra = f" mean {c['mean_baseline']:.4g} -> {c['mean_current']:.4g}"
        else:
            extra = f" new categories {c['new_categories']}, missing {c['missing_categories']}"
            if c.get("top_share_changes"):
                extra += "; " + ", ".join(f"{t['value']!r} {t['baseline']:.1%}->{t['current']:.1%}"
                                          for t in c["top_share_changes"][:3])
        null = (f" null {c['null_rate_baseline']:.1%}->{c['null_rate_current']:.1%}"
                + (" SHIFT" if c["null_shift"] else ""))
        lines.append(f"  {c['column']}: {c['kind']} PSI {c['psi']:.3f} {c['status'].upper()}{null}{extra}")
    lines += [f"  WARNING: {w}" for w in r["warnings"]]
    lines.append(f"drifted: {', '.join(r['drifted']) or 'none'}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- cli

def _delim(text: str) -> str:
    text = {"\\t": "\t", "tab": "\t"}.get(text, text)
    if len(text) != 1 or text in "\"\r\n":
        raise InputError("--delimiter must be one character (use '\\t' or 'tab' for tabs)")
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Profile a CSV, check data-quality rules, measure drift.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("profile", help="per-column profile and issues")
    pr.add_argument("csv")
    pr.add_argument("--top", type=int, default=5, help="top values per column (0-50)")
    pr.add_argument("--fail-on-issues", action="store_true", help="exit 1 when any issue is found")
    ck = sub.add_parser("check", help="check rules from a JSON file")
    ck.add_argument("csv")
    ck.add_argument("--rules", required=True)
    ck.add_argument("--now", help="reference date for max_age_days, YYYY-MM-DD (default: today, UTC)")
    dr = sub.add_parser("drift", help="compare two snapshots")
    dr.add_argument("baseline")
    dr.add_argument("current")
    dr.add_argument("--bins", type=int, default=10, help="quantile bins for numeric columns (2-50)")
    dr.add_argument("--threshold", type=float, default=0.25, help="PSI at or above this fails (default 0.25)")
    dr.add_argument("--null-delta", type=float, default=0.05, help="max absolute null-rate change (default 0.05)")
    for p in (pr, ck, dr):
        p.add_argument("--delimiter", default=",")
        p.add_argument("--no-examples", action="store_true", help="do not print cell values")
        p.add_argument("--json", action="store_true")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")  # Cyrillic etc. on legacy Windows consoles
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        delim = _delim(a.delimiter)
        examples = not a.no_examples
        if a.cmd == "profile":
            if not 0 <= a.top <= 50:
                raise InputError("--top must be between 0 and 50")
            r = profile(read_csv(a.csv, delim), a.top, examples)
            print(json.dumps(r, indent=2) if a.json else render_profile(r))
            return 1 if a.fail_on_issues and r["issue_count"] else 0
        if a.cmd == "check":
            rules, base = load_rules(a.rules)
            now = _iso(a.now, "--now") if a.now else datetime.now(timezone.utc).date()
            r = check(read_csv(a.csv, delim), rules, base, now, examples)
            print(json.dumps(r, indent=2) if a.json else render_check(r))
            return 1 if r["failed"] else 0
        if not 2 <= a.bins <= 50:
            raise InputError("--bins must be between 2 and 50")
        if not (math.isfinite(a.threshold) and a.threshold > 0):
            raise InputError("--threshold must be a positive number")
        if not (math.isfinite(a.null_delta) and 0 <= a.null_delta <= 1):
            raise InputError("--null-delta must be between 0 and 1")
        r = drift(read_csv(a.baseline, delim), read_csv(a.current, delim), a.bins, a.threshold, a.null_delta,
                  examples)
        print(json.dumps(r, indent=2) if a.json else render_drift(r))
        return 1 if r["failed"] else 0
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
