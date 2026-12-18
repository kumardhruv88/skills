# Gating and flakiness

## Why paired comparison
Run baseline and candidate on the **same** cases. Only cases that flip carry information:
- b = pass → fail (regressions), c = fail → pass (fixes).
- Exact McNemar: under "no real change", each flip is a coin toss, so p = P(Binomial(b + c, 0.5) ≤ min(b, c)) × 2.
- 1 regression and 1 fix: p = 1.0 (noise). 8 regressions and 1 fix: p ≈ 0.04 (real).

This is far more sensitive than comparing two pass rates as if they were independent samples.

## Default gate (compare_runs.py)
| Rule | Default | Why |
|---|---|---|
| Any `critical` case regressed | always fail | Some failures are unacceptable regardless of averages |
| Significant paired drop | alpha 0.05 | Real regressions, even if small |
| Absolute drop | > 5 points | Large drops on small suites that aren't yet significant |
| Minimum pass rate | off (0) | Set once the suite is stable, e.g. 0.85 |

## Flakiness checklist
- Temperature 0 and a fixed seed where the provider supports it; pin model digests (`ollama show --modelfile`).
- `promptfoo eval --repeat 3`; aggregate per case (all-pass or majority) before gating.
- Avoid assertions on exact wording; assert facts, structure, tool calls.
- Separate suites: fast deterministic PR suite vs slower judge-graded nightly suite.
- Record model, prompt hash and dataset version in the results artifact.
