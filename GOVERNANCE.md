# Governance

## Roles
| Role | Responsibilities |
|---|---|
| **Lead maintainer** | Vision, scope decisions, releases, final say on disputes — @kumardhruv88 |
| **Domain maintainers** | Review skills in a domain, keep `verified` dates fresh, triage issues |
| **Security maintainer** | Reviews all security-relevant skills and fixtures; handles vulnerability reports |
| **Contributors** | Propose, write, test and review skills |

Domain maintainer seats (open, apply via an issue): data-analytics · ml/deep-learning · llm-training/gpu ·
serving/llmops · rag/evals · ai-security · agents/mcp · voice-agents · frontend/3d.

## Decisions
- Day-to-day: lazy consensus in PRs and issues.
- Scope or format changes: a new ADR in `docs/adr/`, open for comment for at least 7 days.
- Disputes: domain maintainer → lead maintainer.

## Becoming a maintainer
Sustained, high-quality contributions (e.g. 5+ merged skills or significant tooling) and good review
behaviour. Nominated by an existing maintainer.

## Releases
Semantic versioning. Each release publishes `registry/index.json`, eval reports and a changelog.
