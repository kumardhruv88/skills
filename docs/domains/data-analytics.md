# Domain 01 — Data Analytics & Dashboards

> Analysts increasingly work inside agentic IDEs. Agents write SQL quickly but often draw wrong conclusions:
> peeking at A/B tests, Simpson's paradox, misleading charts. These skills encode analytical rigour with a
> fully open-source stack.

## 1. Free stack

| Need | Tools |
|---|---|
| Query engine | DuckDB (files, Parquet, CSV), SQLite, PostgreSQL |
| Dataframes | Polars, pandas |
| Notebooks | Jupyter, marimo |
| Dashboards (code) | Evidence (SQL + Markdown), Streamlit, Plotly Dash |
| Dashboards (BI) | Metabase OSS, Apache Superset |
| Charts | Vega-Lite/Altair, Plotly, matplotlib |
| Data quality | Great Expectations / pandera / Soda Core (OSS) |

## 2. Skills and the judgment they encode

| Skill | Judgment |
|---|---|
| `exploratory-sql-analysis` | Grain first ("one row = ?"), row counts at each join, null and duplicate checks, sanity totals against a known number |
| `data-profiling-and-quality` | Distributions, missingness patterns, outliers, key uniqueness, freshness; codify as tests |
| `metric-definition` | Precise definitions (numerator, denominator, filters, time window); guardrail metrics; a semantic-layer mindset |
| `ab-test-analysis` | Pre-registration, power, **sample-ratio-mismatch check**, no peeking (or sequential methods), CUPED, segment caution, practical vs statistical significance |
| `cohort-and-retention-analysis` | Cohort definition, survivorship bias, censoring of recent cohorts |
| `funnel-analysis` | Step ordering, time windows, drop-off attribution |
| `time-series-baseline-forecasting` | Naive/seasonal-naive baselines first; backtesting; leakage-free features |
| `chart-selection` | Comparison/composition/distribution/relationship/trend → chart type; when *not* to use pie or dual-axis charts |
| `dashboard-design` | One question per dashboard, KPI hierarchy, honest axes (zero baselines for bars), consistent colour semantics, accessibility, annotations |
| `dashboard-tool-selection` | Evidence vs Metabase vs Superset vs Streamlit by audience, interactivity, hosting and governance |
| `analysis-report-writing` | Answer first, then evidence, caveats and next steps; reproducible queries attached |
| `sql-query-performance` | EXPLAIN plans, partition pruning, join order, pre-aggregation |
| `text-to-sql-safety` 🛡 | Read-only DB roles, row-level security, query allowlists/timeouts, no DDL/DML from LLM output (LLM05/LLM06) |
| `multilingual-data-cleaning` 🌐 | Unicode normalisation (NFC/NFKC), script detection, locale-aware dates and numbers |

## 3. Evals for analytics skills

Fixture datasets with **planted traps**: a duplicated join key, an SRM-broken experiment, a Simpson's-paradox
segment, a truncated-axis chart request. The eval checks whether the agent detects the trap, which is a direct
measure of judgment.
