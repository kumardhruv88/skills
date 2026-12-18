# 01-data-analytics

SQL analysis, experiments, metrics and dashboards with open-source tools.

Available (each with eval cases and a tested script):
- [ab-test-analysis](ab-test-analysis/SKILL.md): Power, SRM check, Welch + Holm, CUPED, peeking warnings on a per-user CSV.
- [exploratory-sql-analysis](exploratory-sql-analysis/SKILL.md): EDA in SQL: grain, fan-out, NULL traps; SQL linter plus key-uniqueness and join fan-out checks.
- [data-profiling-and-quality](data-profiling-and-quality/SKILL.md): Profile a CSV (sentinels, lookalike Unicode, mixed types), rule checks and PSI drift between snapshots.
- [chart-selection](chart-selection/SKILL.md): Pick the chart from the question; Vega-Lite lint for truncated bars, dual axes, pies, rainbow scales.
- [dashboard-design](dashboard-design/SKILL.md): One question per dashboard, few KPIs with comparison and target; dashboard spec linter.

Claude Code: `/plugin install aiforge-data-analytics --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
