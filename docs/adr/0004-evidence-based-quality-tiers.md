# ADR-0004: Evidence-based quality tiers

- Status: Accepted
- Date: 2026-12-18

## Context
Skill collections compete on count, not quality. Users can't tell which skills help.

## Decision
Bronze/Silver/Gold tiers based on lint/scan status, eval coverage, measured uplift across agents, review
and freshness (see QUALITY.md). Tiers decay when `verified` dates expire or referenced tools are archived.

## Consequences
- Contributors must write eval cases; this raises the bar for a PR.
- Reports (including negative results) are committed and public.
- The README advertises tiers and uplift, not skill counts.
