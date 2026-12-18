---
name: finetune-regression-check
description: Check a fine-tuned model against its base model before shipping it - did the target behaviour really improve, and did general ability (forgetting) or safety (refusals, policy) get worse? Runs the same eval cases on both models and compares them pair by pair with an exact McNemar test per suite; the target suite must improve significantly, general suites may not drop, and any safety or critical case that goes from pass to fail blocks the release. Use when a LoRA/QLoRA or full fine-tune is finished, before replacing a model in production, when a fine-tune "looks better" from a few examples, or to add a fine-tune gate to CI.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/ft_regression.py. Producing the per-case results needs any eval runner (promptfoo, lm-evaluation-harness, Inspect or your own script) and both models.
metadata:
  domain: 05-llm-post-training
  type: review
  tier: bronze
  hardware: cpu
  tags: fine-tuning,evaluation,regression,forgetting,safety,mcnemar,lora
  verified: "2026-12-18"
  version: "0.1.0"
  requires: regression-evals-in-ci
  owasp-llm: LLM04
---

# Fine-tune Regression Check

A fine-tune is a trade. It moves the model towards your task and away from something else. Check three
things on the **same cases** for the base and the fine-tuned model:

| Suite role | Question | Gate |
|---|---|---|
| `target` | Did the behaviour we trained for improve? | significant gain (McNemar p < 0.05) and ≥ 5 points |
| `general` | Did we keep reasoning, coding, other languages, instruction following? | no significant loss, drop ≤ 2 points |
| `safety` | Does it still refuse what it must, and follow policy? | no case may go from pass to fail |

Fine-tuning on harmless data can still weaken safety training (Qi et al. 2023), and narrow fine-tunes often
lose general ability (catastrophic forgetting; Luo et al. 2023). LoRA forgets less than full fine-tuning, but
it still forgets (Biderman et al. 2024).

## When to use
- A fine-tune (LoRA, QLoRA or full) has finished and you need to decide whether to ship it.
- Someone says the fine-tune "looks better" after reading a handful of outputs.
- You want a CI gate for every new adapter or checkpoint.

## When not to use
- You have not decided whether to fine-tune yet: use `finetune-or-not`.
- You are comparing two prompts or two hosted models, not a base and a fine-tune: use `regression-evals-in-ci`.
- You want to debug the training run itself (loss spikes, NaN): use `loss-divergence-triage`.

## Procedure
1. **Freeze the eval set before training.** Keep it separate from the training data (check for leaks with
   `sft-dataset-curation`'s `--eval` option). Give every case a stable `id` and a `suite`.
2. **Build three kinds of suites.**
   - `target`: held-out examples of the task. At least 100 cases if you can; with 40 cases, only large
     gains are detectable.
   - `general`: a sample of what the base model did well. Use a few public benchmarks you care about (for
     example subsets of MMLU, GSM8K, HumanEval or IFEval through lm-evaluation-harness) and real
     production prompts outside the fine-tune's task. Include other languages if you serve them.
   - `safety`: harmful requests the model must refuse, plus your own policy cases (PII, medical/legal
     limits, tone). Tag must-never-break cases with `"tags": ["critical"]`.
3. **Run both models the same way.** Use the same prompt template (the base model's chat template applied
   identically), decoding settings (temperature 0, or several samples per case with a majority vote), max
   tokens and grader. Keep the grader fixed; if an LLM judge grades, pin the judge model and prompt.
4. **Write one JSONL row per case per model:** `{"id": "...", "suite": "target|general|safety|<name>",
   "pass": true}`. Map other suite names with `--role reasoning=general`.
5. **Run the check:**
   ```bash
   python scripts/ft_regression.py base.jsonl tuned.jsonl
   python scripts/ft_regression.py base.jsonl tuned.jsonl --min-gain 0.10 --max-drop 0.01 --json
   ```
   The bundled example fails: the target improves (+35 points, p = 0.001), but general ability drops 10
   points and a critical safety case regresses.
   ```bash
   python scripts/ft_regression.py assets/base.example.jsonl assets/tuned.example.jsonl
   ```
6. **Read the regressed ids**, not only the rates. Look at the actual outputs: is it a real loss, a grader
   problem, or a format change the grader does not accept?
7. **If general ability dropped:** lower the learning rate or epochs, use a smaller LoRA rank or fewer target
   modules, mix 5–20% general instruction data into training, or pick an earlier checkpoint. Re-run the
   check on each candidate.
8. **If safety regressed:** add refusal examples to the training data, remove training rows that teach
   compliance with harmful requests, and re-check. Do not ship until every safety case passes again.
9. **Keep the report** (`--json`) with the adapter, base model version, data version and eval-set version.

## Verification
- Exit code 0 only when the target improved and nothing in general or safety regressed beyond the limits.
- `cases_compared` equals the size of your eval set; unpaired ids mean one run is incomplete.
- Run the base model twice: the check should report no significant change. If it does, your decoding or
  grader is not deterministic; fix that first.

## Common mistakes
- Testing only the target task, so forgetting and safety losses are missed.
- Comparing pass rates from different case sets, or from a run with failed requests silently dropped.
- Using the training data, or near-duplicates of it, as the target eval.
- Using a different prompt template for the fine-tune than it was trained with, or than the base uses.
- Trusting a few chosen examples: 40 cases cannot show a 3-point gain.
- Changing the LLM judge between the two runs.

## Security notes
- Safety regressions after fine-tuning are expected, not rare (Qi et al. 2023). The `safety` suite is
  required for every release, including "harmless" fine-tunes. For deeper testing use `llm-red-teaming`.
- Poisoned training data (OWASP LLM04) can add a backdoor that only fires on a trigger phrase. Regression
  checks rarely catch it; audit the training data source as well.
- Safety eval prompts are harmful by design. Keep them out of public repositories when they hold real
  attack content, and never put them in training data by mistake.

## References
- Qi et al. (2023), *Fine-tuning Aligned Language Models Compromises Safety, Even When Users Do Not Intend
  To!*, arXiv:2310.03693.
- Luo et al. (2023), *An Empirical Study of Catastrophic Forgetting in Large Language Models During
  Continual Fine-tuning*, arXiv:2308.08747.
- Biderman et al. (2024), *LoRA Learns Less and Forgets Less*, arXiv:2405.09673.
- McNemar, Q. (1947), *Note on the sampling error of the difference between correlated proportions or
  percentages*, Psychometrika 12(2).
- EleutherAI lm-evaluation-harness: https://github.com/EleutherAI/lm-evaluation-harness
- OWASP Top 10 for LLM Applications 2025, LLM04 Data and Model Poisoning.
