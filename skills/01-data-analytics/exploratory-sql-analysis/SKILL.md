---
name: exploratory-sql-analysis
description: Explore an unfamiliar table or answer a question in SQL without the classic silent errors - confirm the grain (what one row means) and the key before aggregating, profile row counts, NULLs, distinct values and date coverage, check every join for fan-out (rows before and after), look at outliers and sentinel dates, and reconcile totals against a trusted number. Works on DuckDB, SQLite and PostgreSQL. Includes a standard-library script that lints .sql files for pitfalls (joins without keys, NOT IN with NULLs, = NULL, division without NULLIF, LIMIT without ORDER BY, SELECT *, unfiltered partitioned tables) and checks key uniqueness and join fan-out on SQLite. Use when exploring a new dataset or warehouse table, writing analysis SQL, when totals look too high after a join, when counts disagree between two queries, or when asked to review a SQL query before its numbers are reported.
license: MIT
compatibility: Python 3.10+ (standard library only, uses sqlite3) for scripts/sql_guard.py. The procedure's SQL runs on DuckDB, SQLite and PostgreSQL with small dialect changes noted inline.
metadata:
  domain: 01-data-analytics
  type: playbook
  tier: bronze
  hardware: cpu
  tags: sql,eda,duckdb,sqlite,postgresql,joins,data-quality,analytics
  verified: "2026-12-19"
  version: "0.1.0"
  requires: data-profiling-and-quality
---

# Exploratory SQL Analysis

SQL rarely fails loudly. A join on a non-unique key doubles revenue, `NOT IN` against a column with one
NULL returns nothing, and `LIMIT 10` without `ORDER BY` returns different rows tomorrow. Each query still
runs and returns a plausible number. This procedure makes every step prove itself before the next one
builds on it.

## When to use
- First look at an unfamiliar table, schema or warehouse.
- Writing analysis SQL whose numbers will be reported or used for a decision.
- A total looks too high (or too low) after a join, or two queries disagree on a count.
- Reviewing someone else's query before trusting its output.

## When not to use
- Recurring data-quality checks on a pipeline (not-null, ranges, freshness, drift): use
  [data-profiling-and-quality](../data-profiling-and-quality/SKILL.md).
- Experiment readouts: use [ab-test-analysis](../ab-test-analysis/SKILL.md) after the data is checked.
- Query performance tuning (indexes, plans): this skill is about correctness, not speed.

## Inputs to gather first
1. The question in one sentence, and the unit of the answer (orders, customers, revenue per day).
2. The engine (DuckDB, SQLite, PostgreSQL, other) and whether tables are partitioned by date.
3. A trusted reference number to reconcile against (finance total, dashboard figure, row count from source).

## Procedure
Run each step and write down its result. Query templates for every step are in
[references/eda-queries.md](references/eda-queries.md).

1. **Read the schema.** List columns and types (`DESCRIBE t` in DuckDB, `PRAGMA table_info(t)` in SQLite,
   `\d t` or `information_schema.columns` in PostgreSQL). Note which columns look like keys, dates,
   amounts and categories.
2. **Confirm the grain.** State what one row means ("one order", "one order line"), then prove the
   candidate key is unique and non-NULL:
   ```bash
   python scripts/sql_guard.py grain --seed assets/shop.seed.sql --table orders --key order_id
   # orders key (order_id): NOT UNIQUE ... duplicate key groups 1 ... e.g. key [1007] x2   -> exit 1
   ```
   In another engine run the `GROUP BY key HAVING COUNT(*) > 1` template. A non-unique key is either a
   wrong grain assumption or duplicated loading: find out which before aggregating anything.
3. **Count and profile.** Total rows; per column NULL count, distinct count, min and max. In DuckDB,
   `SUMMARIZE t;` returns this in one statement (its quantiles and distinct counts are approximate).
   For deeper column checks (sentinels, mixed types, whitespace) export a sample and use
   [data-profiling-and-quality](../data-profiling-and-quality/SKILL.md).
4. **Check date coverage.** Min and max date, rows per day or month, and missing days. Look for
   placeholder dates (`1900-01-01`, `1970-01-01`, `9999-12-31`) and future dates. A gap or a spike usually
   means a pipeline incident, not a business event.
5. **Check every join before you aggregate over it.** Count rows before and after; a left join on a key
   that is unique on the right side keeps the row count unchanged:
   ```bash
   python scripts/sql_guard.py fanout --seed assets/shop.seed.sql --left orders --right customer_addresses --on customer_id=customer_id
   # FAN-OUT: rows before 12, after 14 (+2) -> exit 1 (customer 3 has two addresses)
   ```
   Fix fan-out by joining at the right grain: filter the right side to one row per key, or aggregate it
   first, then join. Also report unmatched rows: an inner join silently drops them.
6. **Look at the tails.** Top and bottom 10 by each amount, negative values, zeros, and values far
   outside the interquartile range. Decide for each whether it is real (refund, bulk order) or an error
   (test order, unit mistake). Filter with an explicit, documented condition, never silently.
7. **Lint the final query:**
   ```bash
   python scripts/sql_guard.py lint assets/bad_queries.sql --require-filter events=event_date   # exit 1
   python scripts/sql_guard.py lint assets/good_queries.sql --require-filter events=event_date  # exit 0
   ```
   Fix every `error` and `warn`. `info` findings are prompts to check, such as aggregates over a join.
8. **Reconcile totals.** Compare the final number with the reference from the inputs, and check that
   the parts add up to the whole (sum of per-segment rows = total rows, including a NULL segment).
   Explain any difference before reporting.
9. **Report** the number with its grain, filters, date range, exclusions (with counts) and the known
   data issues found above.

## Verification
- `grain` exits 0 for the key of every table you aggregate, or the duplicates are explained and handled.
- `fanout` exits 0 for every join feeding a SUM or COUNT, or the query aggregates before joining.
- `lint` exits 0 on the final query.
- Segment totals add up to the overall total, and the overall total matches the reference number.

## Common mistakes
- Aggregating before confirming the grain, so duplicated loads inflate every metric.
- Joining a fact table to a dimension that has several rows per key (addresses, price history, SCD type 2
  rows without a date condition).
- `NOT IN (subquery)` when the subquery can return NULL: the result is empty. Use `NOT EXISTS`.
- `COUNT(col)` when the question is about rows: it skips NULLs. `COUNT(*)` counts rows.
- `= NULL` instead of `IS NULL`.
- Integer division: `1 / 2` is 0 in SQLite and PostgreSQL. Cast one side (DuckDB's `/` is float division;
  use `//` for integer division there).
- `GROUP BY` that drops the NULL group from a report, so segments no longer add up to the total.
- Treating `LIMIT 10` without `ORDER BY` as "the top 10".
- Filtering on a date stored as text in mixed formats: string comparison then gives wrong ranges.

## Security notes
- Explore on a read-only connection or role. `sql_guard.py` opens `--db` files read-only and refuses
  `ATTACH` in both modes. A `--seed` file is executed as SQL in an in-memory database: load only seed
  files you trust.
- Build SQL with parameters, never by pasting user input into strings. The script accepts only plain
  identifiers for table and column names and checks them against the table schema.
- Query results often contain personal data. Aggregate or pseudonymise before sharing, and see
  [pii-and-secret-redaction](../../11-ai-security/pii-and-secret-redaction/SKILL.md).

## References
- [references/eda-queries.md](references/eda-queries.md): portable query templates for each step.
- DuckDB `SUMMARIZE`: https://duckdb.org/docs/stable/guides/meta/summarize
- SQLite `sqlite3` module (read-only URI connections, `set_authorizer`):
  https://docs.python.org/3/library/sqlite3.html
- PostgreSQL docs, subquery expressions (`NOT IN` and NULL behaviour):
  https://www.postgresql.org/docs/current/functions-subquery.html
