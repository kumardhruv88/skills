# ADR-0003: Encode judgment, not library documentation

- Status: Accepted
- Date: 2026-12-18

## Context
The largest AI skill repo is mostly library how-tos. Frontier models already know library APIs, and
documentation-style skills go stale quickly. Agents fail mainly at diagnosis, trade-offs, ordering and
verification.

## Decision
Skills are typed as playbook, diagnostic, decision, review or workflow. A skill whose value is only "how to
call API X" is rejected. Version-sensitive API facts are allowed when they correct known model mistakes
(e.g. outdated three.js patterns), and must carry a `verified` date.

## Consequences
- Skills age more slowly.
- Each skill must show uplift against a no-skill baseline, which is only achievable if it adds judgment.
