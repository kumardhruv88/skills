---
name: dashboard-design
description: Design dashboards people trust and actually read - one question per dashboard, 3-5 headline KPIs each with a comparison and a target, drill-down instead of clutter, honest axes, consistent and labelled time windows, metric definitions next to the numbers, owners, freshness timestamps, accessibility (contrast, never colour alone) and load performance. Covers free tools (Evidence, Metabase OSS, Apache Superset, Streamlit, Grafana OSS) and includes a standard-library linter for a JSON dashboard spec that fails on too many headline KPIs, missing definitions/owners/freshness, unlabelled mixed time windows, KPIs without comparisons and unsupported chart types. Use when building or reviewing a dashboard or KPI report, when stakeholders ask for "one dashboard with everything", when numbers on two dashboards disagree, or when nobody uses an existing dashboard.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/dashboard_lint.py. Tool-agnostic; describe any BI dashboard (Evidence, Metabase, Superset, Streamlit, Grafana) in the JSON spec format.
metadata:
  domain: 01-data-analytics
  type: playbook
  tier: bronze
  hardware: cpu
  tags: dashboards,kpi,bi,metabase,superset,evidence,streamlit,grafana,analytics,accessibility
  verified: "2026-12-19"
  version: "0.1.0"
  requires: chart-selection
---

# Dashboard Design

A dashboard is a decision tool for one recurring question. It fails when it tries to answer every question,
when numbers have no context (good or bad compared with what?), or when nobody can say what a number means,
how fresh it is or who owns it.

## When to use
- Building a new dashboard or KPI report, or migrating one to a new BI tool.
- Reviewing an existing dashboard that people distrust or ignore.
- "Put everything on one dashboard", or two dashboards show different numbers for the same metric.

## When not to use
- Picking the chart for a single tile: use [chart-selection](../chart-selection/SKILL.md).
- One-off analysis for a single decision: write a short report or notebook, not a dashboard.
- Real-time operations alerting: alert rules (Grafana alerting, Prometheus) page people; dashboards do not.

## Inputs to gather first
1. **The decision and the audience:** who looks, how often, and what they do differently depending on the
   numbers. No decision means no dashboard.
2. **The metric definitions** from the source of truth (a metrics layer or dbt semantic models if there is
   one): formula, filters, grain, source table, owner.
3. **Data freshness:** how often each source loads, and the latency the audience needs.

## Procedure
1. **Write the one question** at the top ("Is self-serve revenue on track this quarter, and which channel
   drives the change?"). A second question gets a second dashboard or a drill-down page.
2. **Choose 3-5 headline KPIs** that answer it (never more than 7). Each one needs:
   - a **comparison** (previous period, same period last year) so the reader can tell if it moved;
   - a **target** or threshold so "good" is explicit;
   - a **definition** next to the number (tooltip or info icon): formula, filters, source;
   - an **owner** and a **refresh** schedule, shown as a "data as of" timestamp.
3. **Lay out by hierarchy:** headline KPIs on the top row, then trends explaining them, then breakdowns
   (channel, region, segment), then detail tables on drill-down pages. Read order is top-left to
   bottom-right.
4. **Keep time windows consistent.** Use one window (e.g. last 28 days) for the page. When a tile must
   differ (a 12-month trend), put the window in its title. Prefer complete periods; label partial ones.
5. **Make every chart honest** (chart-selection rules): bars start at zero, no dual axes, no 3D, no pies with
   more than 5 slices, sequential colour for magnitude, at most 8 colours.
6. **Make it accessible:** text contrast of at least 4.5:1 and 3:1 for chart elements (WCAG 2.2 SC 1.4.3,
   1.4.11); never show status by colour alone (SC 1.4.1): add text, arrows or icons; colour-blind-safe
   palettes; readable at 100% zoom.
7. **Make it fast:** under ~20 tiles per page; pre-aggregate (materialised views, dbt models, extracts);
   cache queries; filter by date by default; check page load time.
8. **Pick a free tool that fits:**

   | Tool | Licence | Best for |
   |---|---|---|
   | Evidence | MIT | Version-controlled SQL + Markdown reports built as static sites |
   | Metabase (OSS edition) | AGPL-3.0 | Self-serve questions and dashboards for non-SQL users |
   | Apache Superset | Apache-2.0 | Large SQL-backed BI with many chart types and role-based access |
   | Streamlit | Apache-2.0 | Python apps with custom logic or ML outputs |
   | Grafana OSS | AGPL-3.0 | Time-series and operational metrics, alerting |

9. **Describe the dashboard as a spec and lint it** (format in the script's docstring):
   ```bash
   python scripts/dashboard_lint.py assets/good.dashboard.json     # OK, exit 0
   python scripts/dashboard_lint.py assets/bad.dashboard.json      # 30 errors, exit 1
   python scripts/dashboard_lint.py assets/bad.dashboard.json --json
   ```
   The bad example has 8 headline KPIs, no question, missing definitions and comparisons, three unlabelled
   time windows (MTD, QTD, last 7 days), a truncated bar, a 9-slice pie and a dual-axis chart.
10. **Review with a real user:** ask them to answer the question from the dashboard in under a minute,
    then check usage after a month and retire tiles nobody opens.

## Verification
- `dashboard_lint.py` exits 0 on the spec (warnings justified in writing).
- Each headline number matches the source-of-truth query for the same window (reconcile one by hand).
- A target user answers the dashboard question correctly in under a minute.
- The "data as of" timestamp is visible and matches the last successful load.

## Common mistakes
- "Everything" dashboards with 30 tiles and no question; nobody knows which number matters.
- Bare KPIs without comparison or target ("Revenue: 1.2M" - is that good?).
- The same metric defined differently on two dashboards; no definition on either.
- Mixing MTD, QTD and rolling 7 days on one page without labels.
- Partial current periods plotted as if complete, showing a fake drop at the end.
- Red/green status only, unreadable for about 1 in 12 men with colour-vision deficiency.
- No freshness shown, so a broken pipeline displays yesterday's numbers as today's.

## Security notes
- Dashboards are a data-exposure surface: apply row-level security and least-privilege roles; do not embed
  dashboards publicly with service credentials; check that public/shared links do not expose personal data.
- Keep database credentials in the BI tool's secret store or environment variables, never in specs or
  notebooks committed to git.
- The linter only reads the JSON you pass it (2 MB limit); it executes nothing and makes no network calls.

## References
- Few, S. (2006), *Information Dashboard Design*, O'Reilly (2nd edition 2013, Analytics Press).
- W3C (2023), *Web Content Accessibility Guidelines (WCAG) 2.2*: https://www.w3.org/TR/WCAG22/
- Evidence: https://evidence.dev - Metabase: https://www.metabase.com - Apache Superset:
  https://superset.apache.org - Streamlit: https://streamlit.io - Grafana: https://grafana.com/oss/grafana/
- Grafana relicensing to AGPLv3 (2021): https://grafana.com/blog/2021/04/20/grafana-loki-tempo-relicensing-to-agplv3/
