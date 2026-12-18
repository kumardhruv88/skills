# ADR-0002: Free and local-first tooling only

- Status: Accepted
- Date: 2026-12-18

## Context
Many existing skills assume paid clouds, paid APIs or managed services. That excludes students and
independent developers, and makes evals impossible to reproduce.

## Decision
Every skill must be completable with free/open-source tools on a laptop, free Colab/Kaggle GPUs, or free CI
for public repos. Paid options may be mentioned only as optional alternatives. Evals default to local models
via Ollama.

## Consequences
- Some topics (always-on GPU serving, real phone numbers, managed vector DBs) are taught with free local
  equivalents and a clear note about production differences.
- Skills must state a `hardware` tier.
- Reproducibility improves: anyone can re-run any eval.
