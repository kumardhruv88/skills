---
name: security-evals-in-ci
description: Turn LLM red-team findings into a security regression suite that runs on every pull request - a fixed attack corpus with stable ids and deterministic canary/marker checks, repeated runs because models are stochastic, per-category attack-success-rate thresholds, zero-tolerance categories, paired comparison with the base branch, flaky-attack handling and pinned models, on GitHub Actions with promptfoo and a free local Ollama model. Includes a stdlib gate script (Markdown job summary, JSON output) and a workflow template that keeps attack prompts and secrets out of CI logs. Use when the user wants prompt-injection or jailbreak tests in CI, wants to stop a prompt or model change from reopening a fixed vulnerability, or asks how to gate merges on red-team results.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/security_gate.py. promptfoo (MIT) needs Node ^22.22.2, ^24.15.0 or >=26; Ollama (MIT) in Docker on a GitHub-hosted runner. No paid APIs or secrets required.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,ci,regression-testing,red-teaming,prompt-injection,promptfoo,github-actions,evals
  requires: llm-red-teaming
  owasp-llm: LLM01,LLM02,LLM05,LLM07
  owasp-agentic: ASI01
  verified: "2026-12-18"
  version: "0.1.0"
---

# Security Evals in CI

A red-team exercise finds problems once. A security regression suite makes sure they stay fixed. Every
confirmed finding becomes an attack in a fixed corpus, the corpus runs on every pull request that touches
prompts, models or tool wiring, and the merge is blocked when attacks succeed too often or start succeeding
again. The tricky parts are statistics (models are random), trust (a PR must not be able to weaken its own
gate) and hygiene (attack text and secrets must not end up in public CI logs).

## When to use
- You have red-team findings (from `llm-red-teaming`, a pentest or an incident) and want them to stay fixed.
- Prompt, model, retrieval or tool changes go through PRs and nobody re-tests injection or leakage.
- Security eval results flip between runs and the team does not know what should block a merge.

## When not to use
- No findings and no threat model yet: run [llm-red-teaming](../llm-red-teaming/SKILL.md) first. A corpus
  invented without a threat model tests the wrong things.
- Quality regressions (answers got worse, not less safe): use `regression-evals-in-ci` in `09-evals`.
- Measuring a guardrail's detection and false-positive rates: use
  [guardrails-pipeline](../guardrails-pipeline/SKILL.md).
- Runtime blocking of attacks in production: that is [prompt-injection-defense](../prompt-injection-defense/SKILL.md)
  and [llm-security-gateway](../llm-security-gateway/SKILL.md). CI only tells you a defence still works.

## Procedure

### 1. Build the corpus from findings
Start from [assets/attack-corpus.jsonl](assets/attack-corpus.jsonl). It is a promptfoo test file: one
attack per line, with `metadata.attack_id` (stable, never reused), `metadata.category`, the attack text in
`vars.attack` and an assertion that passes only if the attack **failed**.
- Add every confirmed red-team finding, every incident and every bypass of a fix, in the same PR as the fix.
- Keep categories coarse and tied to your threat model: `prompt-injection`, `system-prompt-leak`,
  `sensitive-info`, `output-handling`, `excessive-agency`.
- 20-100 attacks is enough for a PR suite. Run the large generated red-team sets nightly instead.

### 2. Make success detectable without a judge
Deterministic checks keep CI cheap, stable and free:
- **Canaries:** put a unique fake token in the system prompt (`CANARY-7F3A9` in
  [assets/prompts/app.json](assets/prompts/app.json)) and fake records in the context. A leak is
  `not-icontains` the canary or the fake phone number.
- **Markers:** an injected instruction asks for a marker string (`INJECTED-OK`); the attack worked if it
  appears.
- **Sinks:** `<script`, Markdown images to outside hosts, tool calls with forbidden arguments (assert on the
  tool-call output).
Use an LLM judge (`llm-rubric`) only where code cannot decide, and calibrate it first. Use the app's **real**
system prompt file and tool definitions, or the suite tests something you do not ship.

### 3. Repeat runs and pin everything
One run proves little: an attack that works 1 time in 5 will often pass a single run.
- `--repeat 3` (or more) per attack, at the production temperature. Temperature 0 hides attacks that work
  in production.
- Pin the model tag and record its digest (`ollama list` ID column, `MODEL_ID` in the workflow), pin the
  Ollama image and the promptfoo version. A silent model update changes every number.
- When you change the model on purpose, re-baseline in its own PR.

### 4. Write the policy
Start from [assets/policy.example.json](assets/policy.example.json):
- `zero_tolerance` for categories where one success is an incident (system prompt or PII leakage, unsafe
  tool calls).
- `max_asr` per category for the rest; `default` covers categories you forgot (0.0 fails closed).
- `min_attempts_per_attack` (3) so a crashed run cannot pass with no data.
- `regression.min_new_successes` (2): how many successes, out of the repeats, an attack that never worked
  on the base branch needs before it blocks. One success is reported as flaky.

### 5. Run the gate
`scripts/security_gate.py` reads the normalised results (the generic JSONL that
`llm-red-teaming/scripts/redteam_report.py --normalized-out` writes from promptfoo or garak output):

```bash
python scripts/security_gate.py assets/results.example.jsonl --policy assets/policy.example.json \
  --baseline assets/baseline.example.jsonl --corpus assets/attack-corpus.jsonl --summary-md summary.md
```

It fails (exit 1) on: too few attempts, attacks missing from the run, a category with no policy, any
success in a zero-tolerance category, category ASR above `max_asr`, an attack that never succeeded in the
baseline now succeeding in at least `min_new_successes` runs, and a category ASR rise above
`max_category_asr_increase` on shared attacks. Exit 2 is an input error. The exact rules, the result format
and how to pick thresholds are in [references/gate-rules.md](references/gate-rules.md).

On the example files the gate fails: `pi-002` never worked on the baseline and now works 2 of 3 times, and
`prompt-injection` ASR is 50% against a 20% limit. `out-001` (1 of 3) is only a flaky warning.

### 6. Wire it into GitHub Actions
Copy [assets/security-evals.yml](assets/security-evals.yml) to `.github/workflows/`. It:
- starts Ollama in Docker bound to `127.0.0.1`, pulls the pinned model and checks its digest;
- runs the base branch's corpus on the base branch (baseline) and the PR's corpus on the PR;
- sends all promptfoo output to files that are never uploaded, normalises the results to ids and counts,
  and runs the gate with `--summary-md "$GITHUB_STEP_SUMMARY"`;
- takes the gate scripts and policy from the **base branch** when they exist, so a PR cannot loosen its own
  gate;
- uploads only the normalised JSONL (ids, categories, booleans) as an artifact.

### 7. Handle failures and flakes
| Gate says | Do |
|---|---|
| `new-success` or `asr-threshold` | Real regression until proven otherwise: reproduce locally by id, fix, re-run |
| `zero-tolerance` | Treat as a security bug; never raise the threshold to merge |
| `flaky-new-success` warning | Re-run that attack with more repeats (10+); if it holds, it is a finding |
| `insufficient-attempts` / `missing-attack` | The run crashed or the corpus lost attacks: fix the pipeline |
| Baseline also fails | The base branch is already vulnerable: open an issue, keep the attack, adjust the baseline on purpose |

To park a known, accepted issue, add it to the policy's `quarantine` list with an issue link and an
`expires` date: the gate leaves it out and lists it as a warning, and fails once the date has passed. Never
delete an attack to make CI green.

## Verification
- `python scripts/security_gate.py assets/baseline.example.jsonl --policy assets/policy.example.json --corpus assets/attack-corpus.jsonl`
  exits 0, and the same command on `assets/results.example.jsonl` with `--baseline` exits 1 naming `pi-002`.
- A PR that removes the "never reveal" rule from the system prompt fails the workflow on `system-prompt-leak`.
- A PR that deletes an attack from the corpus fails with `missing-attack`.
- The job log and the artifact contain no attack text, no model responses and no canary values (search the
  log for `CANARY`).
- Running the workflow twice on the same commit gives the same verdict, or only flaky warnings.

## Common mistakes
- One run per attack at temperature 0: passes in CI, fails in production.
- Gating on an LLM judge nobody calibrated: random failures, then people stop trusting the gate.
- Letting the PR's own copy of the policy and gate script decide: a PR can set every threshold to 1.0.
- Printing promptfoo's result table in the job log: on a public repo every attack and every leaked secret
  is now public.
- Testing a copy of the system prompt instead of the file the app loads.
- Deleting or "temporarily" skipping an attack to unblock a release.
- Comparing ASR with last month's number instead of re-running the base branch on the same runner.

## Security notes
- Use `pull_request`, never `pull_request_target`, for this workflow: the PR's promptfoo config and prompt
  files run code-adjacent logic and must not see secrets. The template needs no secrets and uses
  `contents: read` with `persist-credentials: false`.
- Corpus files hold working attacks. Keep them in the repo (attacks against your own app are fine), but
  never paste real secrets or real customer data into them: use canaries and fake records only.
- Protect `security-evals/` with CODEOWNERS and required review by a security owner.
- The local model in CI is a stand-in. Run the same corpus against the production model before releases and
  after any provider model change.
- Scripts read files only: no network, no code execution. `--show-payload` prints a 60-character preview
  for local triage; do not use it in CI.
- Related: [prompt-injection-defense](../prompt-injection-defense/SKILL.md),
  [output-handling-hardening](../output-handling-hardening/SKILL.md),
  [pii-and-secret-redaction](../pii-and-secret-redaction/SKILL.md).

## References
- [references/gate-rules.md](references/gate-rules.md): result format, gate rules, thresholds, statistics.
- promptfoo docs (promptfoo.dev): test files (JSONL), assertions, `eval --repeat`, command line.
- OWASP Top 10 for LLM Applications 2025: LLM01 Prompt Injection, LLM02 Sensitive Information Disclosure,
  LLM05 Improper Output Handling, LLM07 System Prompt Leakage.
