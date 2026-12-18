---
name: regression-evals-in-ci
description: Run LLM evals as regression tests on every pull request that touches prompts, models, retrieval or tools - promptfoo suite against a free local Ollama model on GitHub Actions, baseline vs candidate on the same cases, a paired statistical gate (McNemar) that blocks real regressions and any failing critical case while ignoring noise, and a Markdown summary on the PR. Use when the user wants CI for prompts or LLM features, asks how to stop prompt changes from breaking things, sets up promptfoo/DeepEval in CI, or gets flaky eval results.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/compare_runs.py. Node 22.22+ or 24+ for promptfoo (MIT) via npx; Docker for Ollama (MIT) in CI. GitHub Actions free minutes for public repos. No paid APIs required.
metadata:
  domain: 09-evals
  type: workflow
  tier: bronze
  hardware: cpu
  tags: evals,ci,regression-testing,promptfoo,github-actions,llmops
  requires: golden-dataset-curation
  verified: "2026-12-18"
  version: "0.1.0"
---

# Regression Evals in CI

Prompt and model changes break things silently: a fix for one question quietly breaks three others. Treat
evals like tests: run them on every change, compare against the base branch **on the same cases**, and
block only on changes that are real, not on sampling noise.

## When to use
- A repo has prompts, model configs, retrieval or tool definitions that change through PRs.
- The team has been "vibe checking" prompt edits by hand.
- Eval results flip from run to run and nobody knows which changes matter.

## When not to use
- You don't have cases yet: build them first with [golden-dataset-curation](../golden-dataset-curation/SKILL.md).
- Grading needs an LLM judge: calibrate it first with [llm-as-judge-calibration](../llm-as-judge-calibration/SKILL.md),
  then use it inside the suite.

## Procedure
1. **Pick the cases:** start with 20-50 from the golden set's `test` split, including every past production
   bug. Tag must-never-break cases `critical` (safety, refusals, legal/price facts, injection cases).
2. **Prefer deterministic assertions:** `icontains`, `regex`, `is-json`/JSON schema, `javascript` checks,
   exact tool calls. Use `llm-rubric` only for criteria code can't check, with a calibrated judge.
3. **Write the suite** from [assets/promptfooconfig.yaml](assets/promptfooconfig.yaml) and
   [assets/prompts/support.txt](assets/prompts/support.txt). Give every test a stable `vars.id`.
   Pin the model tag and set temperature 0.
4. **Run locally** (free): install Ollama, `ollama pull llama3.2:1b`, then
   `npx promptfoo@latest eval -c promptfooconfig.yaml --output candidate.json`.
5. **Add the workflow** from [assets/github-workflow-evals.yml](assets/github-workflow-evals.yml): it starts
   Ollama in Docker, evaluates the base branch and the PR on the same cases, and runs the gate:
   ```bash
   python scripts/compare_runs.py baseline.json candidate.json --max-drop 0.05 --markdown "$GITHUB_STEP_SUMMARY"
   ```
   The gate fails on any critical regression, a statistically significant paired drop (exact McNemar), a pass
   rate drop larger than `--max-drop`, or a rate below `--min-pass-rate`. Details:
   [references/gating-and-flakiness.md](references/gating-and-flakiness.md).
6. **Tame flakiness:** temperature 0, pinned model digest, `--repeat 3` for borderline suites (a case passes
   only if it passes in every repeat or a majority, your choice, documented), and cache off in CI.
7. **Keep it fast and cheap:** run the PR suite (≤ 50 cases, small model) on every PR; run the full golden set
   nightly or before releases, with the production model if it differs.
8. **Close the loop:** every incident or bug report becomes a new case in the same PR as its fix.

## Verification
- A PR that deliberately breaks a critical case fails the workflow; a whitespace-only prompt change passes.
- The PR summary shows baseline vs candidate pass rate, flipped cases and the McNemar p-value.
- Running the suite twice on the same commit gives the same verdict.

## Common mistakes
- Comparing the PR's score with a number from last month instead of re-running the base branch.
- Blocking on any single flipped case in a non-critical suite: that is noise, and people learn to ignore CI.
- Only LLM-judge assertions, so CI cost and flakiness explode.
- Evaluating on the same cases used as few-shot examples in the prompt.

## Security notes
Run evals with least-privilege credentials; never give CI access to production data or tools with side
effects. Workflows triggered by PRs from forks must not receive secrets (the template needs none). The gate
script only reads result files. Treat injection test cases as data; keep them clearly labelled.

## References
- [references/gating-and-flakiness.md](references/gating-and-flakiness.md): McNemar gating, thresholds, repeats.
- promptfoo docs (promptfoo.dev): configuration, assertions, CI integration.
