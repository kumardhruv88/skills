---
name: data-profiling-and-quality
description: Profile a dataset and enforce data-quality rules before it feeds analysis, dashboards or models - schema and inferred types, null rates, uniqueness, ranges, allowed values, freshness, referential integrity, and distribution drift between two snapshots (PSI). Catches the problems that pass a schema check - sentinel values like -999, N/A or 1900-01-01, mixed types, trailing or non-breaking spaces, Unicode lookalikes, BOMs, case variants, leading zeros lost to numeric parsing. Includes a standard-library script with profile, check (JSON rules file, exit 1 on failure for CI) and drift subcommands. Use when receiving a new CSV or table export, before trusting a dataset, when adding data tests to a pipeline, when a metric shifts and the data may have changed, or when asked about nulls, duplicates, freshness or data drift. Mentions pandas, Polars, DuckDB SUMMARIZE, Great Expectations, Soda Core and pandera.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/profile_csv.py. Optional, not required - pandas or Polars, DuckDB, Great Expectations (GX Core), pandera, Soda Core.
metadata:
  domain: 01-data-analytics
  type: playbook
  tier: bronze
  hardware: cpu
  tags: data-quality,profiling,data-validation,drift,psi,csv,duckdb,great-expectations
  verified: "2026-12-19"
  version: "0.1.0"
---

# Data Profiling and Quality

A dataset can match its schema and still be wrong: `-999` in an amount column, `paid` and `Paid ` as two
statuses, an ID column whose leading zeros vanished, a feed that stopped three days ago. Profile first to
learn what is there, write the expectations down as rules, and run them on every new load.

## When to use
- A new CSV, export or table arrives and will feed analysis, a dashboard or a model.
- Adding data tests to a pipeline or CI job (fail the run when the data breaks its contract).
- A metric moved and you need to know whether the data changed (drift, nulls, new categories).
- Questions about nulls, duplicates, freshness, allowed values or referential integrity.

## When not to use
- Writing and checking analysis queries (grain, join fan-out): use
  [exploratory-sql-analysis](../exploratory-sql-analysis/SKILL.md).
- Leakage between training and evaluation data, or label quality for ML: this skill checks the data's
  shape and values, not its fitness as a training set.
- Data larger than a few hundred MB: profile in DuckDB or Polars (or a sample) instead of the script.

## Inputs to gather first
1. What one row represents and which columns form the key.
2. The producer's contract, if any: types, allowed values, units, time zone, delivery schedule.
3. A previous snapshot that was known to be good (for drift), and the reference tables for foreign keys.

## Procedure
1. **Profile before writing any rule.**
   ```bash
   python scripts/profile_csv.py profile assets/orders_messy.csv
   ```
   On the example it reports a BOM, an exact duplicate row, `customer_id` stored with leading zeros, a
   `03/12/2026` date among ISO dates, the sentinel date `1900-01-01`, `paid`/`Paid`/`PAID`/`paid `
   variants, a `pаid` spelled with a Cyrillic `а`, `N/A`, `NULL` and `-999` in `amount`, `12.5O` and
   `1,250.00` as text, and a non-breaking space after `DE`. Sentinels are kept out of type inference and
   min/max, so the reported range is the real one. Use `--json` for machine-readable output and
   `--no-examples` when cell values must not be printed.
   For tables already in a database, `SUMMARIZE tbl;` in DuckDB gives types, min/max, approximate distinct
   counts, quartiles and null percentage per column; `df.describe()` in pandas or Polars covers numerics.
2. **Decide each finding with the data owner:** fix at the source, clean in the pipeline (strip, map
   variants, convert sentinels to NULL, parse dates with an explicit format), or accept and document.
   Keep IDs and codes (postcodes, `00042`) as text.
3. **Write the rules as a contract.** One JSON file per dataset; see
   [assets/orders.rules.json](assets/orders.rules.json) and the rule list in
   [references/rules-and-drift.md](references/rules-and-drift.md). Cover, at minimum: the key
   (`not_null`, `unique`), every column used in a metric (`type`, `min`/`max` or `allowed`), the event date
   (`max_age_days` for freshness), and foreign keys (`references`).
4. **Run the checks and fail on violations:**
   ```bash
   python scripts/profile_csv.py check assets/orders_messy.csv --rules assets/orders.rules.json --now 2026-12-19   # exit 1, 12 failures
   python scripts/profile_csv.py check assets/orders_clean.csv --rules assets/orders.rules.json --now 2026-12-19   # exit 0
   ```
   In CI, omit `--now` (it defaults to today, UTC) so freshness is real. Report the failing rows, not just
   the count.
5. **Compare with the last good snapshot:**
   ```bash
   python scripts/profile_csv.py drift assets/snapshot_2026-11.csv assets/snapshot_2026-12.csv
   # amount PSI 0.42 MAJOR, channel PSI 0.20 MODERATE (new 'partner'), country stable -> exit 1
   ```
   A common rule of thumb reads PSI below 0.1 as stable, 0.1 to 0.25 as a moderate shift worth a look,
   and above 0.25 as a major shift. These cut-offs are heuristics, not significance tests, and small
   samples inflate PSI. Drift is a question, not a verdict: a price increase or a new sales
   channel is real change; a unit switch or a broken join is a bug. Find out which.
6. **Automate.** Run `check` (and `drift` against the previous load) after each load and stop the pipeline
   on exit 1. For larger projects, the same rules map onto GX Core expectations, pandera schemas or
   Soda checks; keep one source of truth for the contract.

## Verification
- `profile` on the dataset shows no unexplained issues, or each one has a decision from step 2.
- `check` exits 0 on a known-good file and exits 1 on a file with a planted violation for each rule you
  rely on (test the test).
- `drift` on a snapshot against itself reports PSI 0 for every column.

## Common mistakes
- Reading a CSV with type inference on and losing leading zeros or turning `NA` (Namibia) into NULL.
  Read IDs and codes as strings.
- Treating `-999`, `0`, `1900-01-01` or `N/A` as real values, so means and minimum dates are wrong.
- Counting `paid` and `Paid ` as different statuses because nobody normalised case and whitespace.
- Comparing two snapshots on means only: a stable mean can hide a changed distribution (use PSI or
  share changes), and a big PSI on a tiny sample can be noise.
- Freshness checked against the load timestamp instead of the newest event date in the data.
- A rules file that only checks types. Most real breakages are in values, keys and freshness.
- Regex rules with nested quantifiers such as `(a+)+`, which can hang on long values (the script refuses
  them and caps pattern and value length).

## Security notes
- Profiles and check reports can contain cell values (top values, examples). Use `--no-examples` for
  personal or confidential data, and see
  [pii-and-secret-redaction](../../11-ai-security/pii-and-secret-redaction/SKILL.md) before sharing.
- The script only reads the files you pass it (and the `references` CSVs named in the rules file,
  resolved relative to that file); it never runs code from the data. Cells starting with `=`, `+`, `-` or
  `@` can be run as formulas by spreadsheet tools: be careful when opening exports.
- Treat rules files from others like code review input: an attacker-written regex is a denial-of-service
  risk, which is why pattern length and nesting are limited.

## References
- [references/rules-and-drift.md](references/rules-and-drift.md): rule reference, PSI formula and binning.
- DuckDB `SUMMARIZE`: https://duckdb.org/docs/stable/guides/meta/summarize
- Great Expectations, GX Core (Apache-2.0): https://github.com/great-expectations/great_expectations
- pandera (MIT, pandas and Polars schemas): https://github.com/unionai-oss/pandera
- Soda Core (source-available under the Elastic License 2.0, free to use): https://github.com/sodadata/soda-core
- Siddiqi, N. (2017), *Intelligent Credit Scoring* (2nd ed.), Wiley: population and characteristic stability
  indices in scorecard monitoring.
- *Statistical Properties of the Population Stability Index* (arXiv:2307.11878): why the 0.1/0.25 cut-offs
  are heuristics and how small samples inflate PSI. https://arxiv.org/abs/2307.11878
