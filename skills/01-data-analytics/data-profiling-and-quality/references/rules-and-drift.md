# Rules file and drift reference

## Rules file (`check --rules rules.json`)
```json
{
  "description": "free text, ignored",
  "row_count": {"min": 10, "max": 1000000},
  "columns": {
    "order_id":    {"not_null": true, "unique": true, "regex": "ORD-[0-9]{6}"},
    "customer_id": {"not_null": true, "references": {"file": "customers.csv", "column": "customer_id"}},
    "order_date":  {"type": "date", "min_date": "2020-01-01", "max_age_days": 3},
    "status":      {"allowed": ["paid", "refunded", "cancelled"]},
    "amount":      {"type": "number", "min": -500, "max": 5000},
    "country":     {"max_null_pct": 1}
  }
}
```

| Rule | Value | Fails when |
|---|---|---|
| `not_null` | `true` | a value is empty, a textual null (`NULL`, `None`, `NaN`, `nil`) or an N/A-like token (`N/A`, `NA`, `-`, `?`, `unknown`, `missing`, `tbd`) |
| `max_null_pct` | 0-100 | the share of null or N/A-like values is above the limit |
| `unique` | `true` | a non-null value repeats (each repeat after the first is reported) |
| `type` | `integer`, `number`, `date`, `datetime`, `boolean`, `string` | a non-null value does not parse as the type (dates must be ISO 8601) |
| `min`, `max` | finite number | a non-null value is outside the range or is not numeric |
| `min_date`, `max_date` | `YYYY-MM-DD` | a non-null value is outside the range or is not an ISO date |
| `allowed` | list of strings | a non-null value is not in the list; exact match, so `Paid` and `paid ` fail |
| `regex` | pattern, at most 200 characters | a non-null value does not match in full (`fullmatch`); values over 1000 characters fail |
| `max_age_days` | number >= 0 | the newest date in the column is older than this many days before `--now` |
| `references` | `{"file": ..., "column": ...}` | a non-null value is missing from that column of the other CSV (path relative to the rules file) |
| `row_count` | `{"min", "max"}` | the row count is outside the range |

Values are stripped of surrounding whitespace for every rule except `allowed`, which compares the raw
value so stray spaces surface. Unknown rule names, wrong value types (`true` is not a number) and
regexes with nested quantifiers are input errors (exit 2), not silent passes. A column named in the rules
but missing from the file is a failure.

## Profile issue names
| Issue | Meaning | Usual fix |
|---|---|---|
| `bom`, `not_utf8` | encoding problems at file level | re-export as UTF-8 without BOM, or read with `utf-8-sig` |
| `duplicate_header`, `blank_header`, `header_whitespace` | header problems | rename at the source |
| `ragged_rows` | rows with a different field count (often an unquoted delimiter) | fix quoting in the export |
| `duplicate_rows` | exact copies of earlier rows | deduplicate on the key, find the double load |
| `mixed_types` | e.g. numbers and text in one column | parse explicitly, map the odd values |
| `sentinel_value` | -999, 9999, `N/A`, `unknown`, 1900-01-01, 1970-01-01, 9999-12-31 ... | convert to NULL with a documented rule |
| `textual_null` | the strings `NULL`, `None`, `NaN` | convert to real NULLs |
| `leading_trailing_space`, `invisible_character` | spaces, NBSP, zero-width characters, stray BOM | strip and normalise (NFKC) |
| `mixed_script_lookalike` | Latin mixed with Cyrillic or Greek letters in one value | fix at the source; never match on it |
| `inconsistent_variants` | values equal after case, space and NFKC normalisation | map to one canonical value |
| `leading_zeros` | integer-looking values with leading zeros | keep as text |
| `non_iso_date` | dates like `03/12/2026` (ambiguous day/month) | parse with an explicit format |
| `constant`, `all_null` | a column with one value or none | check the extract; drop if truly unused |

## Drift (`drift BASE CURRENT`)
Population stability index over the bins (or categories) `i`, with baseline share `e_i` and current
share `a_i`:

    PSI = sum_i (a_i - e_i) * ln(a_i / e_i)

Shares are floored at 0.0001 so empty bins do not divide by zero (a category that appears from nothing
still adds a large term, which is the point).

- **Numeric columns** (at most 5% non-numeric values and more than 10 distinct values): bin edges at the
  baseline's deciles (`--bins 10`), with open-ended first and last bins; both snapshots are counted on the
  same edges. Sentinels and nulls are excluded.
- **Categorical columns**: the 20 most frequent baseline categories plus up to 10 further frequent ones from the
  current snapshot, the rest pooled as "other". The report lists the largest share changes and counts
  of new and missing categories.
- **Null rate**: flagged when it moves by more than `--null-delta` (default 0.05, i.e. 5 points).
- **Schema**: added or removed columns always fail.

PSI grows with sample noise: with a few hundred rows per snapshot, values around 0.1 can appear between
two samples of the same distribution. Compare like with like (same weekday mix, same filters), and
check the drift of a snapshot against itself (PSI 0) when wiring it up.
