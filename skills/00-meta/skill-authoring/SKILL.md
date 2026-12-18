---
name: skill-authoring
description: Write a new agent skill (SKILL.md folder) that triggers reliably, encodes real judgment and ships with eval cases, following the open Agent Skills spec. Use when the user wants to create, improve or review a skill, turn a workflow or runbook into a skill, fix a skill that never triggers or triggers too often, or contribute a skill to this repo.
license: MIT
compatibility: Any Agent Skills-compatible agent. Optional Python 3.10+ for this repo's lint/scan tools.
metadata:
  domain: 00-meta
  type: playbook
  tier: bronze
  hardware: cpu
  tags: skills,authoring,evals,meta
  verified: "2026-12-18"
  version: "0.1.0"
---

# Skill Authoring

A good skill changes what the agent *does*, not just what it *knows*. The agent already knows most APIs.
Skills earn their place by encoding judgment: ordering, decision rules, diagnosis and verification.

## When to use
- Creating a new skill, or converting a runbook, checklist or post-mortem lesson into one.
- A skill never loads (trigger problem) or loads for unrelated tasks (over-broad trigger).
- Reviewing a skill for quality before merging.

## When not to use
- Security vetting of a third-party skill: use [skill-security-review](../skill-security-review/SKILL.md).
- The knowledge is a one-off fact for one project: put it in project memory (`CLAUDE.md`/`AGENTS.md`).
- The behaviour must *always* happen (formatting, blocking a command): use a hook, not a skill.

## Inputs to gather first
1. **The failure it fixes.** Ask: "What does the agent get wrong today without this skill?" Get 2–3 concrete
   examples. If there are none, the skill is probably not needed.
2. **The trigger phrases.** How do users actually ask for this? Collect their words, symptoms and tool names.
3. **The verification.** How would an expert know the result is right? (A command, a metric, a test.)
4. **Constraints**: hardware, free tools only (this repo), OS differences.

## Procedure
1. **Choose the type.** It decides the body's shape:

   | Type | Use for | Body centres on |
   |---|---|---|
   | playbook | Producing something | Numbered steps with checkpoints |
   | diagnostic | A failure symptom | Ordered triage: cheapest/most likely cause first |
   | decision | Picking between options | Criteria table → recommendation |
   | review | Auditing an artefact | Checklist with pass/fail evidence |
   | workflow | Chaining skills | Sequence of skill invocations and hand-offs |

2. **Name it**: lowercase-hyphenated, ≤ 64 chars, a noun phrase for the job (`gpu-oom-triage`, not `helper`).
   The folder name must equal `name`.
3. **Write the description last, and test it.** It is the only text the agent sees before deciding to
   load. Formula: *what it does* + *Use when* + concrete triggers (symptoms, user phrasings, tool names).
   Stay under 1024 chars. Check it against 3 prompts that **should** trigger and 2 that **should not**.
4. **Write the body** in the house structure: When to use → When not to use → Inputs to gather first →
   Procedure → Verification → Security notes → Common mistakes → References. Rules:
   - Imperative and specific ("Run X; expect Y"), never "consider" or "you may want to".
   - Decisions as tables; triage as ordered lists.
   - Each step should produce an observable result the agent can check.
   - Keep `SKILL.md` lean (target < 500 lines). Move long tables, maths and examples to `references/`.
   - Put deterministic work in `scripts/` (Python stdlib, cross-platform, no undeclared network). Running a
     script costs only its output; reading code costs its full length.
5. **Add security notes** if the skill touches models, data, tools or user input. Link the relevant
   domain-11 skill.
6. **Write eval cases** in `evals/cases.yaml` (≥ 3):
   - a happy path,
   - a **trap** (a planted mistake the skill should catch, which shows the judgment),
   - a **should-not-trigger** prompt (a nearby task that belongs to another skill).
   Prefer deterministic checks (`contains_any`, `regex`, `command_succeeds`); use `rubric` only when needed.
7. **Validate** (in this repo):
   ```bash
   python tools/skillctl/lint.py skills/<domain>/<skill>
   python tools/skillctl/scan.py skills/<domain>/<skill>
   ```
8. **Measure.** Run the eval cases with and without the skill on the same agent and model, N ≥ 5 each.
   If the skill doesn't beat the baseline, rewrite the procedure; don't add more words.

## Verification
- Lint and scan pass.
- The description triggered on all "should" prompts and none of the "should not" prompts.
- At least one eval case fails **without** the skill and passes **with** it.

## Common mistakes
- **Documentation dumps**: pasting API docs. The model knows them; the skill adds tokens, not judgment.
- **Vague descriptions** ("Helps with ML") never trigger. Over-broad ones ("Use for any coding task") always
  trigger.
- **Giant bodies.** Everything loads at once and drowns the important steps. Use `references/`.
- **No verification step**, so the agent declares success without proof.
- **Platform-specific commands** (Bash-only) with no Windows/PowerShell path.
- **Secrets or personal paths** in examples.

## References
- [references/description-patterns.md](references/description-patterns.md): good and bad descriptions.
- This repo: `CONTRIBUTING.md` (format, quality tiers, review checklist) and `templates/skill/`.
- Agent Skills specification: https://agentskills.io/specification
