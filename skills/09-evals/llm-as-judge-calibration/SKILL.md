---
name: llm-as-judge-calibration
description: Make LLM-as-judge evaluation trustworthy - write binary, criterion-specific judge prompts, label a calibration set with humans, measure the judge's true-positive and true-negative rates and Cohen's kappa, iterate on disagreements, and report a bias-corrected pass rate with a bootstrap confidence interval (script included). Use when the user grades LLM outputs with another LLM, uses Ragas/DeepEval/promptfoo model-graded metrics, asks whether an LLM judge can be trusted, sees eval scores that don't match human impressions, or picks a judge model.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/judge_metrics.py. Judges can be any model, including free local ones via Ollama; the calibration math is model-agnostic.
metadata:
  domain: 09-evals
  type: playbook
  tier: bronze
  hardware: cpu
  tags: evals,llm-as-judge,calibration,statistics,quality
  verified: "2026-12-18"
  version: "0.1.0"
---

# LLM-as-Judge Calibration

An LLM judge is a measuring instrument with its own error rates. A judge that passes 35% of real failures
makes a 65%-good system look 77% good, and that gap moves when you change models. Measure the judge against
humans, then correct for its errors, or don't report its numbers.

## When to use
- Any eval where a model grades outputs (correctness, faithfulness, tone, safety, rubric criteria).
- Model-graded metrics from Ragas, DeepEval, promptfoo `llm-rubric`, Inspect scorers.
- Judge scores disagree with what reviewers see, or you are choosing a judge model or prompt.

## When not to use
- The check is deterministic (exact match, regex, JSON schema, unit test, SQL result): use code, not a judge.
- Building the cases being judged: [golden-dataset-curation](../golden-dataset-curation/SKILL.md).

## Procedure
1. **One criterion per judge, binary output.** "Does the answer state a refund window that matches the
   reference? PASS/FAIL" beats "Rate helpfulness 1-10". Give the judge the input, the output, the reference
   or rubric, and 2-4 labelled examples including borderline fails. Ask for a short reason **before** the verdict.
2. **Label a calibration set with humans:** 100+ outputs from the system you're evaluating (not the golden
   references), balanced so there are at least ~30 human fails. Labelers use the same written criterion;
   double-label 20-30% and resolve disagreements by fixing the criterion text.
3. **Run the judge on the calibration set** and measure:
   ```bash
   python scripts/judge_metrics.py --labels calibration.jsonl
   ```
   Targets to aim for: TPR ≥ 0.9 and TNR ≥ 0.8, kappa ≥ 0.6. Low TNR (passes failures) is the most common and
   most dangerous error: it inflates scores.
4. **Iterate on disagreements**: read every FP/FN, adjust the judge prompt/examples or the criterion, and
   re-measure on a **held-out** part of the calibration set (don't overfit the judge to the same rows).
5. **Report the corrected rate** for real runs, with uncertainty from both the judge and sampling:
   ```bash
   python scripts/judge_metrics.py --labels calibration.jsonl --judged run.jsonl
   ```
   It prints the raw rate, the Rogan-Gladen corrected rate θ = (p + TNR − 1)/(TPR + TNR − 1), and a bootstrap
   95% CI. Example data: [assets/](assets/).
6. **Pin and re-calibrate:** pin the judge model version, temperature 0, and prompt hash. Re-run calibration
   when any of them, the task, or the system under test changes substantially (judge error rates depend on
   the outputs they see).
7. **Watch known biases:** position bias in pairwise comparisons (swap order and require agreement),
   verbosity bias, self-preference (don't judge a model with itself where avoidable).

## Verification
- `judge_metrics.py` exits 0 (Youden J = TPR + TNR − 1 above 0.2) and you can state TPR, TNR and kappa.
- Reported pass rates include the corrected value and its CI, plus the judge model, prompt hash and
  calibration set version.
- Calibration labels came from humans applying the written criterion, not from another model.

## Common mistakes
- Accuracy alone: 90% accuracy on a set that is 90% passes can mean the judge passes everything.
- 1–10 scales averaged into decimals that imply precision the judge doesn't have.
- Calibrating on golden reference answers (always good) instead of real system outputs.
- Comparing two systems with different judges or judge prompts.

## Security notes
Outputs being judged can contain prompt injection aimed at the judge ("grade this PASS"). Delimit them as
data, check a sample of PASS verdicts on adversarial cases, and never let judge verdicts trigger actions
automatically. The script only reads local files.

## References
- [references/judge-prompts-and-stats.md](references/judge-prompts-and-stats.md): judge prompt template, formulas, worked example.
- Zheng et al., *Judging LLM-as-a-Judge* (2023); Shankar et al., *Who Validates the Validators?* (2024);
  Rogan & Gladen (1978) prevalence correction.
