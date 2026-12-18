#!/usr/bin/env python3
"""Turn LLM usage records into a cost report, check budgets and project month-end spend.

Standard library only, Python 3.10+, no network. Prices come only from YOUR price table: this script ships
no vendor prices, because they change.

usage (JSON Lines; '#' lines ignored), either form per line:
  {"ts": "2026-12-03T10:00:00Z", "model": "chat-default", "input_tokens": 900, "output_tokens": 120,
   "cached_input_tokens": 600, "team": "search", "feature": "answer"}
  an OpenTelemetry GenAI flat span: {"attributes": {"gen_ai.response.model": ..., "gen_ai.usage.input_tokens": ...}}
  (priced by gen_ai.response.model, falling back to gen_ai.request.model)

prices (JSON):
  {"currency": "USD", "unit_tokens": 1000000,
   "models": {"chat-default": {"input": "0.20", "output": "0.80", "cached_input": "0.05"}}}
  cached_input is optional (defaults to the input price). Use strings for exact decimals.

budget (JSON, optional):
  {"total": "200", "by": {"team": {"search": "50", "support": "100"}}}

Exit codes: 0 ok, 1 a budget is exceeded (or projected to be, with --fail-on-projection), 2 input error.
"""

from __future__ import annotations

import argparse
import calendar
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

WARN_RATIO = Decimal("0.8")
MAX_FILE_BYTES = 500_000_000


class InputError(ValueError):
    pass


@dataclass
class Record:
    line: int
    model: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    ts: datetime | None
    tags: dict = field(default_factory=dict)
    cost: Decimal = Decimal(0)


def _dec(value, where: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise InputError(f"{where}: expected a number")
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise InputError(f"{where}: {value!r} is not a number") from None
    if not d.is_finite() or d < 0:
        raise InputError(f"{where}: must be a finite non-negative number")
    return d


def _count(value, where: str, default=None) -> int:
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InputError(f"{where}: must be a non-negative integer")
    return value


def _ts(value, where: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InputError(f"{where}: ts must be an ISO 8601 string")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise InputError(f"{where}: ts {value!r} is not ISO 8601") from None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_prices(doc) -> tuple[str, Decimal, dict]:
    if not isinstance(doc, dict) or not isinstance(doc.get("models"), dict) or not doc["models"]:
        raise InputError("prices: need a non-empty 'models' object")
    unit = _dec(doc.get("unit_tokens", 1_000_000), "prices.unit_tokens")
    if unit == 0:
        raise InputError("prices.unit_tokens must be positive")
    table = {}
    for name, p in doc["models"].items():
        if not isinstance(p, dict) or "input" not in p or "output" not in p:
            raise InputError(f"prices.models.{name}: need 'input' and 'output'")
        inp = _dec(p["input"], f"prices.models.{name}.input")
        table[name] = {"input": inp, "output": _dec(p["output"], f"prices.models.{name}.output"),
                       "cached_input": _dec(p.get("cached_input", inp), f"prices.models.{name}.cached_input")}
    return str(doc.get("currency", "USD")), unit, table


def parse_usage(text: str) -> list[Record]:
    records = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        where = f"usage line {lineno}"
        try:
            doc = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InputError(f"{where}: invalid JSON ({exc.msg})") from None
        if not isinstance(doc, dict):
            raise InputError(f"{where}: expected a JSON object")
        if isinstance(doc.get("attributes"), dict):  # GenAI span
            a = doc["attributes"]
            model = a.get("gen_ai.response.model") or a.get("gen_ai.request.model")
            inp = a.get("gen_ai.usage.input_tokens", a.get("gen_ai.usage.prompt_tokens"))
            out = a.get("gen_ai.usage.output_tokens", a.get("gen_ai.usage.completion_tokens", 0))
            cached = a.get("gen_ai.usage.cache_read.input_tokens", 0)
            if inp is None:
                continue  # not a priced inference span (tool span, error without usage)
            ts = doc.get("ts") or doc.get("start_time")
            tags = {k: v for k, v in doc.items() if k not in ("attributes", "ts", "start_time", "name", "status")}
        else:
            model, inp, out = doc.get("model"), doc.get("input_tokens"), doc.get("output_tokens")
            cached, ts = doc.get("cached_input_tokens", 0), doc.get("ts")
            tags = {k: v for k, v in doc.items()
                    if k not in ("model", "input_tokens", "output_tokens", "cached_input_tokens", "ts")}
        if not isinstance(model, str) or not model:
            raise InputError(f"{where}: missing model")
        rec = Record(lineno, model, _count(inp, f"{where}: input_tokens"),
                     _count(out, f"{where}: output_tokens"),
                     _count(cached, f"{where}: cached_input_tokens", default=0), _ts(ts, where),
                     {k: str(v) for k, v in tags.items() if isinstance(v, (str, int)) and not isinstance(v, bool)})
        if rec.cached_input_tokens > rec.input_tokens:
            raise InputError(f"{where}: cached_input_tokens exceeds input_tokens")
        records.append(rec)
    return records


def price(records: list[Record], unit: Decimal, table: dict, allow_unpriced: bool) -> list[str]:
    unpriced = sorted({r.model for r in records if r.model not in table})
    if unpriced and not allow_unpriced:
        raise InputError("no price for model(s): " + ", ".join(unpriced) + " (add them or pass --allow-unpriced)")
    for r in records:
        p = table.get(r.model)
        if p is None:
            r.cost = Decimal(0)
            continue
        fresh = r.input_tokens - r.cached_input_tokens
        r.cost = (fresh * p["input"] + r.cached_input_tokens * p["cached_input"]
                  + r.output_tokens * p["output"]) / unit
    return unpriced


def _pct(sorted_vals: list[Decimal], q: float) -> Decimal:
    if not sorted_vals:
        return Decimal(0)
    pos = (len(sorted_vals) - 1) * Decimal(str(q))
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def projection_factor(records: list[Record], as_of: date | None) -> tuple[Decimal | None, str]:
    stamps = [r.ts for r in records if r.ts]
    if not stamps or len(stamps) != len(records):
        return None, "projection needs a ts on every record"
    months = {(t.year, t.month) for t in stamps}
    if len(months) != 1:
        return None, "projection needs records from a single calendar month (use --month)"
    year, month = months.pop()
    days = calendar.monthrange(year, month)[1]
    last = as_of or max(stamps).date()
    if (last.year, last.month) != (year, month):
        return None, "--as-of is outside the records' month"
    return Decimal(days) / Decimal(last.day), f"{year:04d}-{month:02d}, day {last.day} of {days}"


def build_report(records, currency, unpriced, group_by, budget, as_of, top):
    total = sum((r.cost for r in records), Decimal(0))
    costs = sorted(r.cost for r in records)
    factor, proj_note = projection_factor(records, as_of)

    def agg(key_fn):
        out = defaultdict(lambda: {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost": Decimal(0)})
        for r in records:
            row = out[key_fn(r)]
            row["requests"] += 1
            row["input_tokens"] += r.input_tokens
            row["output_tokens"] += r.output_tokens
            row["cost"] += r.cost
        return dict(sorted(out.items(), key=lambda kv: -kv[1]["cost"]))

    report = {
        "currency": currency,
        "requests": len(records),
        "input_tokens": sum(r.input_tokens for r in records),
        "cached_input_tokens": sum(r.cached_input_tokens for r in records),
        "output_tokens": sum(r.output_tokens for r in records),
        "total": total,
        "cost_per_request": {"p50": _pct(costs, 0.5), "p95": _pct(costs, 0.95), "max": costs[-1] if costs else 0},
        "projection": {"factor": factor, "note": proj_note,
                       "month_end_total": total * factor if factor else None},
        "unpriced_models": unpriced,
        "by_model": agg(lambda r: r.model),
        "by": {g: agg(lambda r, g=g: r.tags.get(g, "(none)")) for g in group_by},
        "top_requests": [{"line": r.line, "model": r.model, "cost": r.cost, **r.tags}
                         for r in sorted(records, key=lambda r: -r.cost)[:top]],
        "budgets": [],
    }
    if budget:
        lines = []
        if "total" in budget:
            lines.append(("total", "*", _dec(budget["total"], "budget.total"), total))
        for dim, limits in (budget.get("by") or {}).items():
            if not isinstance(limits, dict):
                raise InputError(f"budget.by.{dim}: expected an object")
            spent_by = agg(lambda r, d=dim: r.tags.get(d, "(none)"))
            for value, limit in limits.items():
                spent = spent_by.get(value, {"cost": Decimal(0)})["cost"]
                lines.append((dim, value, _dec(limit, f"budget.by.{dim}.{value}"), spent))
        for dim, value, limit, spent in lines:
            projected = spent * factor if factor else None
            if spent > limit:
                status = "OVER"
            elif projected is not None and projected > limit:
                status = "PROJECTED-OVER"
            elif limit and spent >= limit * WARN_RATIO:
                status = "WARN"
            else:
                status = "OK"
            report["budgets"].append({"scope": dim, "value": value, "limit": limit, "spent": spent,
                                      "used_pct": (spent / limit * 100) if limit else None,
                                      "projected": projected, "status": status})
    return report


def _fmt(d) -> str:
    if d is None:
        return "-"
    return f"{Decimal(d).quantize(Decimal('0.0001')):,}"


def _jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj.quantize(Decimal("0.000001")))
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj


def print_text(rep: dict) -> None:
    cur = rep["currency"]
    print(f"{rep['requests']} request(s), {rep['input_tokens']:,} input tokens "
          f"({rep['cached_input_tokens']:,} cached), {rep['output_tokens']:,} output tokens")
    print(f"total: {_fmt(rep['total'])} {cur}   per request p50 {_fmt(rep['cost_per_request']['p50'])} "
          f"p95 {_fmt(rep['cost_per_request']['p95'])} max {_fmt(rep['cost_per_request']['max'])}")
    proj = rep["projection"]
    if proj["month_end_total"] is not None:
        print(f"projected month-end: {_fmt(proj['month_end_total'])} {cur} ({proj['note']})")
    else:
        print(f"projected month-end: - ({proj['note']})")
    if rep["unpriced_models"]:
        print("WARNING unpriced models counted as 0: " + ", ".join(rep["unpriced_models"]))
    sections = [("model", rep["by_model"])] + list(rep["by"].items())
    for title, rows in sections:
        print(f"\nby {title}:")
        for key, row in rows.items():
            share = (row["cost"] / rep["total"] * 100) if rep["total"] else Decimal(0)
            print(f"  {str(key)[:30]:30} {row['requests']:>7} req  {_fmt(row['cost']):>14} {cur}  {share:5.1f}%")
    if rep["top_requests"]:
        print("\nmost expensive requests:")
        for t in rep["top_requests"]:
            print(f"  line {t['line']:>6}  {t['model'][:24]:24} {_fmt(t['cost']):>12} {cur}")
    if rep["budgets"]:
        print("\nbudgets:")
        for b in rep["budgets"]:
            used = f"{b['used_pct']:.0f}%" if b["used_pct"] is not None else "-"
            print(f"  {b['status']:15} {b['scope']}={b['value']:20} spent {_fmt(b['spent'])} / {_fmt(b['limit'])} "
                  f"{cur} ({used}), projected {_fmt(b['projected'])}")


def _read_json(path: str, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read {what} {path}: {exc}") from None
    except json.JSONDecodeError as exc:
        raise InputError(f"{what} {path}: invalid JSON ({exc.msg})") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("usage", help="usage JSON Lines (records or GenAI spans)")
    parser.add_argument("--prices", required=True, help="price table JSON")
    parser.add_argument("--budget", help="budget JSON")
    parser.add_argument("--group-by", action="append", default=[], help="tag to break costs down by (repeatable)")
    parser.add_argument("--month", help="only records in YYYY-MM")
    parser.add_argument("--as-of", help="YYYY-MM-DD: day used for the month-end projection (default: last record)")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--allow-unpriced", action="store_true", help="count models without a price as 0")
    parser.add_argument("--fail-on-projection", action="store_true", help="also fail when projected over budget")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.top < 0:
            raise InputError("--top must be >= 0")
        currency, unit, table = load_prices(_read_json(args.prices, "prices"))
        budget = _read_json(args.budget, "budget") if args.budget else None
        if budget is not None and not isinstance(budget, dict):
            raise InputError("budget must be a JSON object")
        path = Path(args.usage)
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise InputError(f"{path} is larger than {MAX_FILE_BYTES} bytes; split it")
            records = parse_usage(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise InputError(f"cannot read usage {path}: {exc}") from None
        if args.month:
            try:
                y, m = (int(x) for x in args.month.split("-"))
                date(y, m, 1)
            except ValueError:
                raise InputError("--month must be YYYY-MM") from None
            if any(r.ts is None for r in records):
                raise InputError("--month needs a ts on every record")
            records = [r for r in records if (r.ts.year, r.ts.month) == (y, m)]
        as_of = None
        if args.as_of:
            try:
                as_of = date.fromisoformat(args.as_of)
            except ValueError:
                raise InputError("--as-of must be YYYY-MM-DD") from None
        if not records:
            raise InputError("no usage records")
        unpriced = price(records, unit, table, args.allow_unpriced)
        rep = build_report(records, currency, unpriced, args.group_by, budget, as_of, args.top)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(_jsonable(rep), indent=2))
    else:
        print_text(rep)
    bad = {"OVER"} | ({"PROJECTED-OVER"} if args.fail_on_projection else set())
    return 1 if any(b["status"] in bad for b in rep["budgets"]) else 0


if __name__ == "__main__":
    sys.exit(main())
