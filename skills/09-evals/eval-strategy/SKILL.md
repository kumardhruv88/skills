---
name: eval-strategy
description: Decide what to evaluate in an LLM, RAG or agent product and how - start from error analysis of real traces instead of generic benchmarks, map each failure mode to code assertions first, calibrated binary LLM judges second and human review third, choose offline vs online evals and CI gates, size datasets with Wilson intervals and McNemar power, budget judge cost, and check the plan for gaps with a script. Use when the user asks "how should we evaluate our LLM app", "what evals do we need", "which metrics should we track", wants an eval plan or eval roadmap, is about to adopt off-the-shelf metrics (helpfulness, BLEU, G-Eval), asks how many test cases are needed to compare two prompts or models, or has evals whose scores nobody trusts.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/eval_plan.py. Works with any eval harness (promptfoo, Inspect, DeepEval, pytest) and any model, including free local models via Ollama.
metadata:
  domain: 09-evals
  type: decision
  tier: bronze
  hardware: cpu
  tags: evals,eval-strategy,llm,llm-as-judge,sample-size,ci,quality
  requires: error-analysis
  verified: "2026-12-19"
  version: "0.1.0"
---

# Eval Strategy

An eval suite is a set of decisions: which failures matter, how each one is detected, how many cases make a
number trustworthy, and which checks block a release. Generic scores ("helpfulness 4.1/5") decide nothing.
Start from the failures your product actually has, pick the cheapest reliable detector for each, and size
the data for the decision you need to make.

## When to use
- A team is starting evals for an LLM, RAG or agent feature, or asks "what metrics should we track?".
- Someone proposes a benchmark or library metric (helpfulness, coherence, BLEU, ROUGE, G-Eval) as the eval.
- Deciding how many cases are needed, which checks gate CI, and what runs offline vs in production.
- Eval scores exist but nobody trusts or acts on them.

## When not to use
- You have not read real traces yet: do [error-analysis](../error-analysis/SKILL.md) first; this skill turns
  its failure taxonomy into evals.
- Building or validating the case set itself: [golden-dataset-curation](../golden-dataset-curation/SKILL.md)
  (RAG fields: [rag-golden-dataset](../../08-rag/rag-golden-dataset/SKILL.md)).
- Measuring a judge against humans: [llm-as-judge-calibration](../llm-as-judge-calibration/SKILL.md).
- Wiring the PR gate: [regression-evals-in-ci](../regression-evals-in-ci/SKILL.md).

## Procedure
1. **Start from error analysis, not a metric list.** Read 50–100 real traces and build a failure taxonomy
   with counts ([error-analysis](../error-analysis/SKILL.md)). Each eval targets one named failure mode with
   evidence ("14 of 100 traces"). No traces yet: ship to a small group or write realistic inputs, then do
   this first.
2. **Prioritise:** P0 = harmful, costly or legal (wrong price/policy, unsafe action, data leak, missed
   escalation); P1 = frequent quality failures; P2 = rare or cosmetic. Rank by frequency × severity.
3. **Pick the cheapest reliable detector per failure mode**, in this order:

   | Detector | Use when | Examples | Cost / trust |
   |---|---|---|---|
   | **Code assertion** | The failure is objectively checkable | JSON schema, regex, exact tool call and arguments, SQL result, citation id exists, length, banned phrases | Free, deterministic: default |
   | **LLM judge** (binary) | Needs judgement, one criterion | "Every policy claim is supported by the retrieved text: PASS/FAIL", with a critique before the verdict | Calls cost money; trust only after calibration (TPR/TNR vs human labels) |
   | **Human review** | New failure discovery, subjective quality, judge calibration labels | Weekly read of 50 sampled traces; expert labels | Slow; does not scale to every PR, but finds what the others miss |

   Never "rate helpfulness 1–10": one binary criterion per judge, calibrated against human labels with
   [llm-as-judge-calibration](../llm-as-judge-calibration/SKILL.md). Library metrics are fine only after you
   check them against your own labels.
4. **Split offline and online.**

   | | Offline (before merge/release) | Online (production) |
   |---|---|---|
   | Data | Frozen golden/test set | Sampled live traces |
   | Checks | Code assertions + calibrated judges, paired vs base branch | Cheap code checks on all traffic, judges on a sample, human review queue |
   | Decides | Merge / release gate | Alerts, new failure modes, new test cases |
   | Gate | P0 failure modes block in CI ([regression-evals-in-ci](../regression-evals-in-ci/SKILL.md)) | Thresholds and trends, never auto-actions from a judge |

   Every P0 failure mode needs a CI gate made of a code check or a calibrated judge. Every production
   failure becomes a new case ([golden-dataset-curation](../golden-dataset-curation/SKILL.md)).
5. **Size the data for the decision.** Two different questions:
   ```bash
   python scripts/eval_plan.py size --pass-rate 0.8 --half-width 0.05             # 245 cases
   python scripts/eval_plan.py size --discordance 0.2 --difference 0.05           # 626 paired cases
   python scripts/eval_plan.py size --table
   ```
   Cases needed for a 95% Wilson interval of ± the half-width at the expected pass rate:

   | Pass rate | ±0.10 | ±0.05 | ±0.03 |
   |---|---|---|---|
   | 0.50 | 93 | 381 | 1064 |
   | 0.70 | 78 | 320 | 894 |
   | 0.80 | 60 | 245 | 682 |
   | 0.90 | 37 | 141 | 388 |
   | 0.95 | 25 | 83 | 215 |

   Paired cases to detect a net pass-rate change between two versions on the same cases (McNemar, 80% power,
   two-sided alpha 0.05, Connor 1987 normal approximation; discordance = share of cases whose verdict flips):

   | Discordance | Δ 0.03 | Δ 0.05 | Δ 0.10 |
   |---|---|---|---|
   | 0.10 | 870 | 312 | – |
   | 0.20 | 1742 | 626 | 155 |
   | 0.30 | 2614 | 940 | 234 |

   Small suites (30–50 cases) catch hard failures of critical cases; they cannot detect a 3-point average
   change. Say which question each suite answers. Run the exact McNemar test on the real runs.
6. **Budget cost.** Judge calls × cases × repeats per CI run. Put objective checks in code, run judges on the
   PR subset, and run the full set nightly or before releases. Free local judges (Ollama) still need
   calibration.
7. **Write the plan as JSON and check it for gaps:**
   ```bash
   python scripts/eval_plan.py plan assets/eval-plan.example.json   # exit 0
   python scripts/eval_plan.py plan assets/eval-plan.bad.json       # exit 1: 11 gaps
   ```
   It flags failure modes without checks, uncalibrated or non-binary judges, P0 modes without a CI gate,
   generic metrics without validation, too few non-dev cases for the mode's required precision, few-shot
   leakage and judge cost over budget. It warns on modes without error-analysis evidence, synthetic-only data
   and no human review.
8. **Revisit the plan** after each error-analysis round: criteria change as you read outputs (criteria
   drift, Shankar et al. 2024), so add, merge or retire failure modes and re-calibrate judges.

## Verification
- `eval_plan.py plan` exits 0 on the plan, and each failure mode cites evidence from real traces.
- Every P0 failure mode has a code or calibrated-judge check that fails CI when the mode is planted.
- Each reported number has a sample size that supports it (table above) and a stated interval.
- A human reviewer agrees with the judge's verdicts on a fresh sample (kappa from the calibration skill).

## Common mistakes
- Starting with a benchmark or a metric library before reading any traces.
- Holistic 1–10 or 1–5 scores, averaged to decimals nobody can act on.
- Using an LLM judge where a regex or schema check would do (cost, flakiness, no gain).
- Trusting off-the-shelf metrics (BLEU, ROUGE, "faithfulness") without checking them against your labels.
- Eval-set leakage: tuning prompts on the test split, or test cases copied into few-shot examples.
- Claiming a 2-point improvement from 100 cases; comparing runs on different case sets.
- One eval per team instead of one per failure mode, so a failing score cannot say what to fix.

## Security notes
- Traces and eval sets built from production contain user data: anonymise before use, restrict access, and
  keep them out of public repositories.
- Outputs under evaluation can carry prompt injection aimed at the judge: delimit them as data, see
  [llm-as-judge-calibration](../llm-as-judge-calibration/SKILL.md). Never let judge verdicts trigger
  production actions automatically.
- The script reads only the plan JSON (size-limited) and checks that calibration paths exist; it never opens
  them, executes nothing and uses no network.

## References
- Hamel Husain, *Your AI Product Needs Evals* (2024), https://hamel.dev/blog/posts/evals/ (unit-test
  assertions, human and model eval, A/B testing).
- Hamel Husain & Shreya Shankar, *AI Evals: Everything You Need to Know* (FAQ),
  https://hamel.dev/blog/posts/evals-faq/ (error analysis first, binary over Likert, code vs judge).
- Shankar, Zamfirescu-Pereira, Hartmann, Parameswaran & Arawjo (2024), *Who Validates the Validators?
  Aligning LLM-Assisted Evaluation of LLM Outputs with Human Preferences*, arXiv:2404.12272 (criteria drift).
- Wilson, E. B. (1927), *Probable Inference, the Law of Succession, and Statistical Inference*, JASA 22(158).
- McNemar, Q. (1947), *Note on the sampling error of the difference between correlated proportions or
  percentages*, Psychometrika 12(2).
- Connor, R. J. (1987), *Sample size for testing differences in proportions for the paired-sample design*,
  Biometrics 43(1):207–211.
