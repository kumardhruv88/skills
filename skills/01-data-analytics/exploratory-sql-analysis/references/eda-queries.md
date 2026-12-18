# EDA query templates

Portable SQL for each step of the procedure. Replace `t`, `key_col`, `date_col`, `amount` and `cat` with
real names. Shapes for DuckDB, SQLite and PostgreSQL; dialect differences are noted.

## 1. Schema
```sql
DESCRIBE t;                                   -- DuckDB
PRAGMA table_info(t);                         -- SQLite
SELECT column_name, data_type, is_nullable    -- PostgreSQL (and DuckDB)
FROM information_schema.columns
WHERE table_name = 't'
ORDER BY ordinal_position;
```

## 2. Grain: is the key unique and non-NULL?
```sql
SELECT COUNT(*) AS rows_total,
       COUNT(DISTINCT key_col) AS distinct_keys,
       SUM(CASE WHEN key_col IS NULL THEN 1 ELSE 0 END) AS null_keys
FROM t;

-- the duplicates themselves
SELECT key_col, COUNT(*) AS n
FROM t
GROUP BY key_col
HAVING COUNT(*) > 1
ORDER BY n DESC
LIMIT 20;
```
For a composite key, count the rows of `SELECT 1 FROM t GROUP BY a, b` (portable) and compare with
`COUNT(*)`.

## 3. Column profile
```sql
SUMMARIZE t;                                  -- DuckDB: min, max, approx_unique, avg, std, quartiles, null %

SELECT COUNT(*) AS rows_total,                -- any engine, one column at a time
       COUNT(col) AS non_null,
       COUNT(DISTINCT col) AS distinct_values,
       MIN(col) AS min_value,
       MAX(col) AS max_value
FROM t;

SELECT cat, COUNT(*) AS n                     -- category frequencies, NULL included
FROM t
GROUP BY cat
ORDER BY n DESC
LIMIT 20;
```

## 4. Date coverage
```sql
SELECT MIN(date_col) AS first_day, MAX(date_col) AS last_day, COUNT(DISTINCT date_col) AS days_present
FROM t;

SELECT date_col, COUNT(*) AS n                -- daily volume: look for gaps and spikes
FROM t
GROUP BY date_col
ORDER BY date_col;

SELECT COUNT(*) AS placeholder_or_future      -- sentinels and impossible dates
FROM t
WHERE date_col < '1990-01-01' OR date_col > CURRENT_DATE;
```
Missing days: compare `days_present` with the calendar span. DuckDB and PostgreSQL can generate the
calendar with `generate_series`; in SQLite use a recursive CTE.

## 5. Join fan-out
```sql
SELECT (SELECT COUNT(*) FROM f) AS rows_before,
       (SELECT COUNT(*) FROM f LEFT JOIN d ON d.key_col = f.key_col) AS rows_after;

SELECT key_col, COUNT(*) AS n                 -- which right-side keys repeat
FROM d
GROUP BY key_col
HAVING COUNT(*) > 1;

SELECT COUNT(*) AS unmatched                  -- rows an inner join would drop
FROM f
WHERE NOT EXISTS (SELECT 1 FROM d WHERE d.key_col = f.key_col);
```
Fix: reduce the right side to one row per key first (filter, or aggregate in a CTE), then join.

## 6. Tails and outliers
```sql
SELECT key_col, amount FROM t ORDER BY amount DESC LIMIT 10;
SELECT key_col, amount FROM t ORDER BY amount ASC LIMIT 10;
SELECT SUM(CASE WHEN amount < 0 THEN 1 ELSE 0 END) AS negatives,
       SUM(CASE WHEN amount = 0 THEN 1 ELSE 0 END) AS zeros
FROM t;
-- quartiles: quantile_cont(amount, 0.25) in DuckDB,
--            percentile_cont(0.25) WITHIN GROUP (ORDER BY amount) in PostgreSQL;
-- SQLite: percentile functions are not available in every build; use ORDER BY with LIMIT/OFFSET,
--         or export and profile the column (see the data-profiling-and-quality skill).
```

## 8. Reconcile
```sql
SELECT seg, COUNT(*) AS n, SUM(amount) AS total     -- parts
FROM t
GROUP BY seg
ORDER BY seg;
SELECT COUNT(*) AS n, SUM(amount) AS total FROM t;  -- whole: must equal the sum of the parts
```
