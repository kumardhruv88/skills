---
name: skill-evaluation
description: Measure whether an agent skill actually helps - write discriminating eval cases, run them with and without the skill on more than one model, and read the result as a paired uplift with a confidence interval instead of two pass rates; also measure whether the description triggers the skill on the right prompts and not on the wrong ones. Includes a script that reads this repo's eval reports (cluster bootstrap over cases, sign test, diagnosis of cases that pass or fail in both conditions) and scores trigger precision and recall. Use when the user asks if a skill works, wants to compare two versions of a skill, before publishing or promoting a skill, when a skill seems to be ignored or loads for unrelated prompts, or when eval results look too good.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/uplift_report.py. Producing reports uses this repo's tools/skillctl/eval.py (needs PyYAML) with free Ollama models or any CLI agent.
metadata:
  domain: 00-meta
  type: playbook
  tier: bronze
  hardware: cpu
  tags: skills,evals,uplift,triggering,bootstrap,meta
  verified: "2026-12-19"
  version: "0.1.0"
  requires: skill-authoring
---

# Skill Evaluation

A skill is worth installing only if an agent does better with it than without it. Measure that directly:
the same cases, with and without the skill, several runs each, compared case by case. Then check the other
half of a skill's job: loading when it should, and staying out of the way when it should not.

## When to use
- Deciding whether a new or changed skill is ready to publish.
- Comparing two versions of a skill, or a skill across models.
- A skill seems to be ignored, or loads for unrelated prompts.
- Results look too good (for example 100% with and without the skill).

## When not to use
- Writing the skill itself: start with [skill-authoring](../skill-authoring/SKILL.md), then come back.
- Checking a third-party skill for malicious content: use [skill-security-review](../skill-security-review/SKILL.md).
- Evaluating an LLM product rather than a skill: use the eval skills in `09-evals`.

## Procedure
1. **Write discriminating cases** in `evals/cases.yaml` (at least 10, ideally 20+). Each case is a realistic
   user prompt where a capable model *without* the skill tends to get something wrong that the skill
   fixes: a decision rule, an ordering, a verification step, a current fact. Prefer code checks
   (`contains_any`, `regex`, `json_schema`, `command_succeeds`) over `rubric`. Include 2-3 cases where the
   skill must *not* change behaviour, to catch skills that make answers worse.
2. **Keep a holdout.** Write some cases before reading the skill closely, or have someone else write them.
   Cases tuned to the skill's wording measure memorisation, not help.
3. **Validate:** `python tools/skillctl/eval.py --validate`.
4. **Run both conditions, several times, on more than one model:**
   ```bash
   python tools/skillctl/eval.py --skill my-skill --adapter ollama --model llama3.2 --runs 3
   python tools/skillctl/eval.py --skill my-skill --adapter ollama --model qwen3:8b --runs 3
   python tools/skillctl/eval.py --skill my-skill --adapter command --command "claude -p {prompt_file}" --runs 3
   ```
   A small local model shows whether the skill carries the knowledge; a strong agent shows whether the
   skill still adds anything.
5. **Read the result as a paired uplift:**
   ```bash
   python skills/00-meta/skill-evaluation/scripts/uplift_report.py uplift reports/evals/my-skill-*.json
   python skills/00-meta/skill-evaluation/scripts/uplift_report.py uplift skills/00-meta/skill-evaluation/assets/report.example.json  # demo
   ```
   Runs of the same case are not independent, so the script resamples whole cases (cluster bootstrap)
   for the 95% CI of the mean per-case uplift, and runs a sign test on cases that differ. Verdict: `helps`
   (CI above `--min-uplift`), `hurts` (CI below 0), or `inconclusive`. Use `--require-uplift` as a CI gate.
6. **Fix the case set from the diagnosis**, not the skill first:
   - *passes without the skill*: the model already knows this; replace the case with a harder one.
   - *fails in both*: read the transcript; usually the check is wrong (too strict a regex, wrong file path).
   - *flips between runs*: add runs or make the check less sensitive to wording.
   - errored trials: fix the adapter (timeouts, quoting) before reading any number.
7. **Measure triggering.** Collect 20+ prompts, half that should load the skill and half near-misses that
   should not. Run them through the agent with the skill installed and record whether it loaded (from the
   transcript or the agent's skill log) as `{"prompt", "should_trigger", "triggered"}` JSONL:
   ```bash
   python skills/00-meta/skill-evaluation/scripts/uplift_report.py trigger skills/00-meta/skill-evaluation/assets/triggers.example.jsonl --min-recall 0.9
   ```
   Missed prompts go into the description's "Use when"; false triggers need a narrower description or a
   "When not to use" line.
8. **Record and repeat.** Keep the reports with the skill version and model names. Re-run after each
   change to the skill, and when the models you support change.

## Verification
- The uplift CI excludes zero (`helps`) on at least one model you target, and the skill does not `hurt` on
  any.
- Fewer than half of the cases pass without the skill; no case fails in both conditions unexplained.
- Trigger recall and precision are both at or above your bar (for example 0.9) on prompts not used to
  write the description.

## Common mistakes
- Reporting two pass rates with overlapping intervals and calling the difference uplift; compare case by case.
- Treating runs as independent samples: 10 cases x 5 runs is still 10 cases of evidence.
- Cases that every model passes without the skill, so the skill looks useless (or "100% with skill" looks great).
- Writing cases from the skill text, so the eval rewards copying the skill's phrasing.
- Testing only one strong model: skills often help small models a lot and frontier agents a little.
- Never testing triggering: a perfect skill that never loads does nothing.

## Security notes
- `command_succeeds` checks and the `command` adapter execute commands from `cases.yaml`: run evals only on
  a checkout you trust, and review third-party skills' cases before running them.
- Agent runs may read and write the temp workspace; do not point the command adapter at a real project or
  pass it credentials it does not need.
- Transcripts and reports can contain prompt content; keep them out of public repositories if prompts hold
  private data.

## References
- Agent Skills specification: https://agentskills.io
- This repo's harness: `tools/skillctl/eval.py` (with/without runs, Wilson intervals, report format).
- Efron, B. & Tibshirani, R. (1993), *An Introduction to the Bootstrap*, Chapman & Hall (cluster resampling).
- Wilson, E. B. (1927), *Probable inference, the law of succession, and statistical inference*, JASA 22(158).
- Anthropic `anthropics/skills` repository (skill-creator: eval and benchmark workflow):
  https://github.com/anthropics/skills
