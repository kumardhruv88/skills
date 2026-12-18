#!/usr/bin/env python3
"""Guard rails for exploratory SQL: a pitfall linter plus grain and join fan-out checks on SQLite.

Subcommands
  lint FILE.sql      flag analysis pitfalls in SELECT statements (comments and string literals are ignored):
                       join-without-key    JOIN with no ON/USING (silent cross join)                 error
                       null-comparison     "= NULL" / "<> NULL" (always unknown; use IS NULL)        error
                       not-in-subquery     NOT IN (SELECT ...) returns no rows if the subquery
                                           yields a NULL; use NOT EXISTS                              warn
                       implicit-join       comma join in FROM (easy to drop the join condition)      warn
                       division-no-nullif  "/ expr" without NULLIF(expr, 0) (division by zero)       warn
                       limit-no-order      LIMIT without ORDER BY (arbitrary, unstable rows)         warn
                       missing-filter      a table given with --require-filter TABLE=COLUMN is
                                           read without that column in the statement's WHERE         warn
                       select-star         SELECT * / t.* (schema drift, wide scans)                 warn
                       count-column        COUNT(col) counts non-NULL values only, not rows          info
                       aggregate-over-join SUM/AVG/COUNT over a JOIN: check the join with fanout     info
  grain   --table T --key a,b      is the candidate key unique? rows, distinct keys, duplicate groups,
                                   NULL keys and example duplicate keys.
  fanout  --left T --right U --on l=r[,l2=r2] [--how left|inner]
                                   rows of T before and after the join, duplicate join keys on U,
                                   unmatched T rows.
  grain and fanout read a database given as --db FILE.sqlite (opened read-only) or --seed FILE.sql
  (loaded into an in-memory database, ATTACH and extensions refused).

Exit codes: 0 = clean / key unique / no fan-out, 1 = findings at or above --fail-on, duplicate or NULL key,
or fan-out, 2 = usage or input error. Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

MAX_SQL_BYTES = 2_000_000
MAX_SEED_BYTES = 20_000_000
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|<>|!=|<=|>=|\|\||\"[^\"\n]{0,256}\"|\S")
SEVERITY = {"info": 0, "warn": 1, "error": 2}
CLAUSE_END = {"WHERE", "GROUP", "ORDER", "HAVING", "LIMIT", "UNION", "EXCEPT", "INTERSECT", "WINDOW", "QUALIFY",
              "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL", "OUTER", "OFFSET", "RETURNING"}
AGGS = {"SUM", "AVG", "COUNT"}


class InputError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- lint

def mask(sql: str) -> str:
    """Blank out comments and string literals (keeping newlines and length) so rules only see code."""
    out, i, n = [], 0, len(sql)
    while i < n:
        c = sql[i]
        if c == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif c == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", sql[i:j]))
            i = j
        elif c == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            seg = sql[i + 1:j]
            out.append("'" + re.sub(r"[^\n]", " ", seg) + "'")
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def statements(masked: str) -> list[tuple[int, str]]:
    """Split on ';' and return (first line number, text) for non-empty statements."""
    res, line = [], 1
    for part in masked.split(";"):
        stripped = part.lstrip()
        if stripped:
            res.append((line + part[: len(part) - len(stripped)].count("\n"), part))
        line += part.count("\n")
    return res


def tokenize(stmt: str) -> list[tuple[str, int]]:
    """Tokens (upper-cased words) with their parenthesis depth."""
    toks, depth = [], 0
    for m in TOKEN_RE.finditer(stmt):
        t = m.group(0)
        if t == "(":
            toks.append((t, depth))
            depth += 1
        elif t == ")":
            depth = max(0, depth - 1)
            toks.append((t, depth))
        else:
            toks.append((t.upper() if t[0].isalpha() or t[0] == "_" else t, depth))
    return toks


def _next(toks, i, k=1):
    j = i + k
    return toks[j][0] if 0 <= j < len(toks) else ""


def lint_statement(stmt: str, require: dict[str, str]) -> list[tuple[str, str, str]]:
    toks = tokenize(stmt)
    words = [t for t, _ in toks]
    if "SELECT" not in words:
        return []
    found: list[tuple[str, str, str]] = []

    def add(rule, sev, msg):
        if not any(f[0] == rule and f[2] == msg for f in found):
            found.append((rule, sev, msg))

    has_join = False
    for i, (t, d) in enumerate(toks):
        prev = _next(toks, i, -1)
        if t == "JOIN":
            has_join = True
            if prev in ("CROSS", "NATURAL"):
                continue
            ok = False
            for t2, d2 in toks[i + 1:]:
                if d2 < d or (d2 == d and t2 == ")"):
                    break
                if d2 == d and t2 in ("ON", "USING"):
                    ok = True
                    break
                if d2 == d and t2 in CLAUSE_END:
                    break
            if not ok:
                add("join-without-key", "error", "JOIN without ON/USING produces a cross join; add the join key")
        elif t == "NULL" and prev in ("=", "<>", "!="):
            add("null-comparison", "error", f"'{prev} NULL' is never true; use IS NULL / IS NOT NULL")
        elif t == "IN" and prev == "NOT" and _next(toks, i) == "(" and _next(toks, i, 2) == "SELECT":
            add("not-in-subquery", "warn", "NOT IN (SELECT ...) returns no rows when the subquery yields a NULL; "
                                           "use NOT EXISTS or filter NULLs in the subquery")
        elif t == "/":
            nxt = _next(toks, i)
            if nxt == "(" and _next(toks, i, 2) == "NULLIF":
                continue
            if nxt == "NULLIF":
                continue
            if re.fullmatch(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", nxt) and float(nxt) != 0:
                continue
            add("division-no-nullif", "warn", "division by an expression without NULLIF(..., 0): a zero divisor "
                                              "errors or yields NULL depending on the engine; integer / integer "
                                              "also truncates in SQLite and PostgreSQL")
        elif t == "LIMIT":
            if not any(t2 == "ORDER" and d2 == d for t2, d2 in toks[:i]):
                add("limit-no-order", "warn", "LIMIT without ORDER BY returns arbitrary rows that can change "
                                              "between runs")
        elif t == "*" and prev in ("SELECT", "DISTINCT", "."):
            if prev == "SELECT" and _next(toks, i, -2) == "(" and _next(toks, i, -3) == "EXISTS":
                continue
            add("select-star", "warn", "SELECT * reads every column and breaks when the schema changes; "
                                       "name the columns")
        elif t == "COUNT" and _next(toks, i) == "(":
            arg = _next(toks, i, 2)
            if arg not in ("*", "DISTINCT", ")") and not arg.isdigit():
                add("count-column", "info", f"COUNT({arg.lower()}) counts non-NULL values, not rows; "
                                            f"use COUNT(*) for rows")
        elif t == "FROM":
            # comma join: a ',' at the same depth before the clause ends
            for t2, d2 in toks[i + 1:]:
                if d2 < d or (d2 == d and (t2 in CLAUSE_END or t2 in ("ON", "SELECT", ")"))):
                    break
                if d2 == d and t2 == ",":
                    add("implicit-join", "warn", "comma join in FROM; use explicit JOIN ... ON so a missing join "
                                                 "condition is visible")
                    break
    if has_join and any(t in AGGS and _next(toks, i) == "(" for i, (t, _) in enumerate(toks)):
        add("aggregate-over-join", "info", "aggregates over a JOIN: a non-unique join key multiplies rows; "
                                           "verify with 'sql_guard.py fanout' before trusting totals")
    for table, col in require.items():
        tables = set()
        for i, (t, _) in enumerate(toks):
            if t in ("FROM", "JOIN"):
                name = _next(toks, i, 3) if _next(toks, i, 2) == "." else _next(toks, i)  # schema.table
                tables.add(name)
        if table not in tables:
            continue
        where_idx = [i for i, (t, _) in enumerate(toks) if t == "WHERE"]
        if not any(col in words[w:] for w in where_idx):
            add("missing-filter", "warn", f"{table.lower()} is partitioned/large: filter on {col.lower()} in WHERE "
                                          f"(full scan otherwise)")
    return found


def lint_text(sql: str, require: dict[str, str]) -> list[dict]:
    findings = []
    for line, stmt in statements(mask(sql)):
        for rule, sev, msg in lint_statement(stmt, require):
            findings.append({"statement_line": line, "rule": rule, "severity": sev, "message": msg})
    return findings


def parse_require(items: list[str] | None) -> dict[str, str]:
    req = {}
    for it in items or []:
        parts = it.split("=")
        if len(parts) != 2 or not all(IDENT_RE.fullmatch(p.strip()) for p in parts):
            raise InputError(f"--require-filter must be TABLE=COLUMN with plain identifiers: {it!r}")
        req[parts[0].strip().upper()] = parts[1].strip().upper()
    return req


def read_text(path: str, limit: int) -> str:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"file not found: {path}")
    if p.stat().st_size > limit:
        raise InputError(f"{path} is larger than {limit} bytes")
    try:
        return p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"{path} is not valid UTF-8") from None


# ---------------------------------------------------------------------------------------------- db

def _authorizer(action, *_):
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def open_db(db: str | None, seed: str | None) -> sqlite3.Connection:
    if (db is None) == (seed is None):
        raise InputError("give exactly one of --db FILE.sqlite or --seed FILE.sql")
    if seed is not None:
        text = read_text(seed, MAX_SEED_BYTES)
        conn = sqlite3.connect(":memory:")
        conn.set_authorizer(_authorizer)
        try:
            conn.executescript(text)
        except sqlite3.Error as e:
            raise InputError(f"seed failed to load: {e}") from None
        return conn
    p = Path(db)
    if not p.is_file():
        raise InputError(f"database not found: {db}")
    try:
        conn = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)
        conn.set_authorizer(_authorizer)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.Error as e:
        raise InputError(f"cannot open {db} read-only: {e}") from None
    return conn


def q(name: str) -> str:
    return '"' + name + '"'


def columns_of(conn: sqlite3.Connection, table: str) -> list[str]:
    if not IDENT_RE.fullmatch(table):
        raise InputError(f"table name must be a plain identifier: {table!r}")
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({q(table)})")]
    if not cols:
        raise InputError(f"table not found: {table}")
    return cols


def check_cols(conn, table: str, names: list[str]) -> None:
    have = columns_of(conn, table)
    for c in names:
        if not IDENT_RE.fullmatch(c) or c not in have:
            raise InputError(f"column {c!r} not in {table} (columns: {', '.join(have)})")


def parse_list(text: str, flag: str) -> list[str]:
    items = [x.strip() for x in text.split(",")]
    if not items or any(not x for x in items) or len(set(items)) != len(items):
        raise InputError(f"{flag} must be a comma-separated list of distinct column names")
    return items


def grain(conn, table: str, key: list[str]) -> dict:
    check_cols(conn, table, key)
    k = ", ".join(q(c) for c in key)
    any_null = " OR ".join(f"{q(c)} IS NULL" for c in key)
    rows = conn.execute(f"SELECT COUNT(*) FROM {q(table)}").fetchone()[0]
    null_keys = conn.execute(f"SELECT COUNT(*) FROM {q(table)} WHERE {any_null}").fetchone()[0]
    dup = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM {q(table)} "
                       f"WHERE NOT ({any_null}) GROUP BY {k} HAVING COUNT(*) > 1)").fetchone()
    distinct = conn.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM {q(table)} WHERE NOT ({any_null}) "
                            f"GROUP BY {k})").fetchone()[0]
    examples = conn.execute(f"SELECT {k}, COUNT(*) AS n FROM {q(table)} WHERE NOT ({any_null}) GROUP BY {k} "
                            f"HAVING COUNT(*) > 1 ORDER BY n DESC, {k} LIMIT 5").fetchall()
    exact_dups = conn.execute(f"SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) AS n FROM {q(table)} "
                              f"GROUP BY {', '.join(q(c) for c in columns_of(conn, table))} HAVING COUNT(*) > 1)"
                              ).fetchone()[0]
    return {"table": table, "key": key, "rows": rows, "distinct_keys": distinct, "null_key_rows": null_keys,
            "duplicate_key_groups": dup[0], "rows_in_duplicate_groups": dup[1], "exact_duplicate_rows": exact_dups,
            "unique": dup[0] == 0 and null_keys == 0,
            "examples": [{"key": list(r[:-1]), "count": r[-1]} for r in examples]}


def parse_on(text: str) -> list[tuple[str, str]]:
    pairs = []
    for part in text.split(","):
        lr = [x.strip() for x in part.split("=")]
        if len(lr) != 2 or not all(IDENT_RE.fullmatch(x) for x in lr):
            raise InputError(f"--on must look like left_col=right_col[,l2=r2]: {text!r}")
        pairs.append((lr[0], lr[1]))
    return pairs


def fanout(conn, left: str, right: str, on: list[tuple[str, str]], how: str) -> dict:
    check_cols(conn, left, [a for a, _ in on])
    check_cols(conn, right, [b for _, b in on])
    cond = " AND ".join(f"l.{q(a)} = r.{q(b)}" for a, b in on)
    rk = ", ".join(q(b) for _, b in on)
    jt = "LEFT JOIN" if how == "left" else "JOIN"
    before = conn.execute(f"SELECT COUNT(*) FROM {q(left)}").fetchone()[0]
    after = conn.execute(f"SELECT COUNT(*) FROM {q(left)} AS l {jt} {q(right)} AS r ON {cond}").fetchone()[0]
    unmatched = conn.execute(f"SELECT COUNT(*) FROM {q(left)} AS l WHERE NOT EXISTS (SELECT 1 FROM {q(right)} AS r "
                             f"WHERE {cond})").fetchone()[0]
    dup_keys = conn.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM {q(right)} GROUP BY {rk} HAVING COUNT(*) > 1)"
                            ).fetchone()[0]
    left_rows_fanned = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT l.rowid FROM {q(left)} AS l JOIN {q(right)} AS r ON {cond} "
        f"GROUP BY l.rowid HAVING COUNT(*) > 1)").fetchone()[0] if _has_rowid(conn, left) else None
    return {"left": left, "right": right, "on": [f"{a}={b}" for a, b in on], "how": how,
            "rows_before": before, "rows_after": after, "extra_rows": max(0, after - before),
            "dropped_rows": max(0, before - after) if how == "inner" else 0,
            "unmatched_left_rows": unmatched, "duplicate_right_keys": dup_keys,
            "left_rows_multiplied": left_rows_fanned, "fanout": after > before or bool(left_rows_fanned)}


def _has_rowid(conn, table: str) -> bool:
    try:
        conn.execute(f"SELECT rowid FROM {q(table)} LIMIT 1").fetchall()
        return True
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------------------------------------- cli

def render_lint(path: str, findings: list[dict]) -> str:
    if not findings:
        return f"{path}: no pitfalls found"
    return "\n".join(f"{path}: statement at line {f['statement_line']}: {f['severity'].upper():5} {f['rule']}: "
                     f"{f['message']}" for f in findings)


def render_grain(r: dict) -> str:
    lines = [f"{r['table']} key ({', '.join(r['key'])}): {'UNIQUE' if r['unique'] else 'NOT UNIQUE'}",
             f"  rows {r['rows']}, distinct non-NULL keys {r['distinct_keys']}, rows with a NULL key "
             f"{r['null_key_rows']}",
             f"  duplicate key groups {r['duplicate_key_groups']} covering {r['rows_in_duplicate_groups']} rows; "
             f"exact duplicate rows {r['exact_duplicate_rows']}"]
    lines += [f"  e.g. key {e['key']} x{e['count']}" for e in r["examples"]]
    return "\n".join(lines)


def render_fanout(r: dict) -> str:
    verdict = "FAN-OUT" if r["fanout"] else "no fan-out"
    s = (f"{r['left']} {r['how'].upper()} JOIN {r['right']} ON {', '.join(r['on'])}: {verdict}\n"
         f"  rows before {r['rows_before']}, after {r['rows_after']} (+{r['extra_rows']})")
    if r["how"] == "inner":
        s += f", dropped {r['dropped_rows']}"
    s += (f"\n  {r['right']} keys appearing more than once: {r['duplicate_right_keys']}; "
          f"{r['left']} rows without a match: {r['unmatched_left_rows']}")
    if r["left_rows_multiplied"]:
        s += f"\n  {r['left']} rows matched more than once: {r['left_rows_multiplied']}"
    return s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Lint exploratory SQL and check grain / join fan-out on SQLite.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    li = sub.add_parser("lint", help="lint a .sql file for analysis pitfalls")
    li.add_argument("sql")
    li.add_argument("--require-filter", action="append", metavar="TABLE=COLUMN",
                    help="table that must be filtered on COLUMN in WHERE (repeatable)")
    li.add_argument("--fail-on", choices=("info", "warn", "error"), default="warn")
    li.add_argument("--json", action="store_true")
    for name, hlp in (("grain", "check that a candidate key is unique"), ("fanout", "measure join fan-out")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--db", help="SQLite database file (opened read-only)")
        p.add_argument("--seed", help=".sql file loaded into an in-memory database")
        p.add_argument("--json", action="store_true")
        if name == "grain":
            p.add_argument("--table", required=True)
            p.add_argument("--key", required=True, help="comma-separated key columns")
        else:
            p.add_argument("--left", required=True)
            p.add_argument("--right", required=True)
            p.add_argument("--on", required=True, help="left_col=right_col[,l2=r2]")
            p.add_argument("--how", choices=("left", "inner"), default="left")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.cmd == "lint":
            findings = lint_text(read_text(a.sql, MAX_SQL_BYTES), parse_require(a.require_filter))
            fail = any(SEVERITY[f["severity"]] >= SEVERITY[a.fail_on] for f in findings)
            print(json.dumps({"file": a.sql, "findings": findings, "failed": fail}, indent=2) if a.json
                  else render_lint(a.sql, findings))
            return 1 if fail else 0
        conn = open_db(a.db, a.seed)
        try:
            if a.cmd == "grain":
                r = grain(conn, a.table, parse_list(a.key, "--key"))
                print(json.dumps(r, indent=2, default=str) if a.json else render_grain(r))
                return 0 if r["unique"] else 1
            r = fanout(conn, a.left, a.right, parse_on(a.on), a.how)
            print(json.dumps(r, indent=2) if a.json else render_fanout(r))
            return 1 if r["fanout"] else 0
        finally:
            conn.close()
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except sqlite3.Error as e:
        print(f"error: SQLite: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
