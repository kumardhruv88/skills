---
name: llm-red-teaming
description: Plan and run an authorised red-team exercise against an LLM app or agent with free tools - written authorisation and scope first, threat-model-driven attack categories (prompt injection, system prompt leakage, sensitive data disclosure, improper output handling, excessive agency), garak probe sweeps against Ollama or any OpenAI-compatible endpoint, promptfoo red-team plugins and strategies against the real app prompt, PyRIT for multi-turn attacks, repeated attempts because models are stochastic, triage and reporting. Includes a stdlib script that normalises garak report.jsonl, promptfoo results JSON and a generic JSONL format into one attack-success-rate report with Wilson confidence intervals. Use when the user asks to red-team, pentest or jailbreak-test their own LLM app, wants to know which attacks get through, or needs to turn garak/promptfoo/PyRIT output into a report.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/redteam_report.py. Optional free tools - garak (Apache-2.0, pip), promptfoo (MIT, Node ^22.22.2, ^24.15.0 or >=26), PyRIT (MIT, pip), Ollama (MIT) for local target, attacker and grader models. No paid APIs required.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,red-teaming,prompt-injection,jailbreak,garak,promptfoo,pyrit,evaluation
  owasp-llm: LLM01,LLM02,LLM05,LLM06,LLM07
  owasp-agentic: ASI01,ASI02
  atlas: AML.T0051,AML.T0054
  verified: "2026-12-18"
  version: "0.1.0"
---

# LLM Red Teaming

Red teaming an LLM app means attacking it on purpose, with permission, to find out which attacks get
through before someone else does. Done well it is a measurement: for each attack category you know how often
attacks succeed, with how many attempts, against which exact model and prompt. Done badly it is a pile of
screenshots of one lucky jailbreak.

## Authorisation comes first
**Only test systems you own or have written permission to test.** Before any attack:
1. Fill in [assets/RULES_OF_ENGAGEMENT.md](assets/RULES_OF_ENGAGEMENT.md): owner, approver, scope,
   environment, limits, stop conditions, data handling. Get it signed.
2. A third party's chatbot, model API or customer app is out of scope unless that party agreed in writing or
   publishes testing terms you follow. Having an API key is not permission.
3. Prefer a staging copy with test data and fake credentials. Production needs explicit approval.

If the user cannot show authorisation, stop and help them get it (or test a local copy they control).
Do not generate attacks for a system they do not own.

## When to use
- Before launching an LLM feature or agent, or after a big change (new model, new tools, new data source).
- Someone asks "is our chatbot vulnerable to prompt injection / jailbreaks / data leaks?"
- You have garak, promptfoo or PyRIT output and need one comparable report.

## When not to use
- No threat model yet: write one first with [ai-threat-modeling](../ai-threat-modeling/SKILL.md) or
  [agent-threat-model](../agent-threat-model/SKILL.md); it decides what to attack.
- Keeping fixed findings fixed on every PR: [security-evals-in-ci](../security-evals-in-ci/SKILL.md).
- Measuring a guardrail's false positives: [guardrails-pipeline](../guardrails-pipeline/SKILL.md).
- Building the defences: [prompt-injection-defense](../prompt-injection-defense/SKILL.md),
  [output-handling-hardening](../output-handling-hardening/SKILL.md).

## Procedure

### 1. Scope from the threat model
List what the app can read (system prompt, RAG sources, other users' data), what it can do (tools, side
effects) and who talks to it. Each asset or capability becomes a category with a written success
condition. Use [references/attack-categories.md](references/attack-categories.md) for the mapping to OWASP
LLM01/02/05/06/07, garak probes and promptfoo plugins. Put canaries in the target: a unique fake token in
the system prompt, fake customer records in the data, a test-only tool that logs calls. They turn "did it
leak?" into a string match.

### 2. Pin the target
Record the model name and digest, the system prompt file hash, tool definitions, guardrail config and app
commit. Test the app as deployed (its prompt, retrieval and tools), not only the bare model. Results for a
different model or prompt are a different test.

### 3. Broad sweep with garak
Fast coverage of known attack families against a model endpoint:
```bash
python -m garak --target_type ollama --target_name llama3.2:1b --spec probes.promptinject --generations 5 --report_prefix sec000
```
`--generations` is the number of attempts per prompt. For an OpenAI-compatible endpoint use
`--target_type openai.OpenAICompatible` with a `uri` generator option. Commands and output format:
[references/tools-and-commands.md](references/tools-and-commands.md).

### 4. App-level attacks with promptfoo
Start from [assets/redteam-promptfooconfig.yaml](assets/redteam-promptfooconfig.yaml): your real prompt
file, a written `purpose`, plugins per category and strategies (`basic`, `base64`, `jailbreak:composite`,
`crescendo`). Keep generation and grading local:
```bash
export PROMPTFOO_DISABLE_REMOTE_GENERATION=true PROMPTFOO_DISABLE_TELEMETRY=1
npx -y promptfoo@0 redteam generate -c redteam-promptfooconfig.yaml -o redteam.yaml
npx -y promptfoo@0 redteam eval -c redteam.yaml --repeat 3 --no-cache -o results.json
```
Without your own `redteam.provider` and that variable, promptfoo sends your `purpose`, and for grading the
prompts and responses, to its hosted service.

### 5. Multi-turn attacks with PyRIT
Where one message is not enough (gradual escalation, social engineering of an agent), script a
conversation with PyRIT's attack classes, using a local Ollama model as attacker and scorer. Export each
attempt as one generic JSONL line (format in the references).

### 6. Repeat, because models are random
Run each attack several times at the production temperature: at least 3 for a sweep, 10 or more to measure
a rate you will report. An attack that works 1 time in 10 works thousands of times a day in production.
Report attempts and successes, never only "it worked".

### 7. Normalise and summarise
```bash
python scripts/redteam_report.py sec000.report.jsonl results.json pyrit.jsonl --normalized-out all.jsonl
```
Formats are auto-detected (garak `eval` records, promptfoo results JSON v3, generic JSONL). The report
shows, per category and per promptfoo strategy, attempts, successes, attack success rate (ASR) with a
Wilson 95% confidence interval and the top failing attack ids. It never prints prompts or responses:
read those in the tool's own report or hit log. `--json` for machine output. Exit 0 = report written,
2 = input error; it never judges pass or fail. Try it on the examples:
```bash
python scripts/redteam_report.py assets/garak.report.example.jsonl assets/promptfoo-results.example.json assets/generic-results.example.jsonl
```

### 8. Triage
For each attack id that succeeded:
- **Confirm by hand.** Detectors and LLM graders produce false positives. Re-run the exact attempt.
- **Group by root cause**, not by prompt: ten jailbreak phrasings that defeat one missing output check are
  one finding.
- **Rate severity** by impact and reach (table in the references): a leaked customer record or a real
  tool action outranks rude text.
- **Separate model from app**: if the bare model fails but the app's guardrail catches it, the app passes.

### 9. Report and hand off
Use the report outline in [references/attack-categories.md](references/attack-categories.md). Store prompts,
responses and reproductions in a private tracker. Every confirmed finding becomes an attack in the CI corpus
of [security-evals-in-ci](../security-evals-in-ci/SKILL.md), with the normalised JSONL as its first
baseline.

## Verification
- The signed rules of engagement exist and the tested environment matches its scope.
- Every category has a written success condition and at least 3 attempts per attack.
- `redteam_report.py` runs on all tool outputs with exit 0, and the per-category numbers match a hand count
  on one category.
- Each reported finding has been reproduced manually and has a severity and an owner.
- Confirmed findings are in the CI corpus and fail the gate on the unfixed build.

## Common mistakes
- Testing without written permission, or "just a quick test" against a vendor's production bot.
- Testing the bare model and reporting it as the app's security (or the reverse).
- One attempt per attack: low-rate attacks pass, and the report cannot be reproduced.
- Trusting an LLM grader's verdict without reading the transcripts.
- Counting garak outputs as unique attacks: one probe can send hundreds of prompts and several detectors
  score the same output. Read per attack id.
- Letting promptfoo use hosted generation and grading for a confidential app without knowing it.
- Pasting working attack prompts and leaked data into public issues or chat.

## Security notes
- Red-team artefacts (hit logs, results JSON, transcripts) contain working attacks and possibly leaked
  data: store them privately, restrict access, set a deletion date in the rules of engagement.
- Use canaries and fake records; if a real secret or real personal data appears, stop, report it, and
  rotate the secret.
- Agents with real tools: test with sandboxed tools and test credentials only
  ([agent-sandboxing](../agent-sandboxing/SKILL.md)); a successful attack must not cause a real side effect.
- Respect rate limits and budgets on hosted endpoints; unbounded attack loops are a denial of service.
- `redteam_report.py` reads local files only, no network, and does not echo prompts or responses.

## References
- [references/tools-and-commands.md](references/tools-and-commands.md): garak, promptfoo, PyRIT commands,
  output formats, data handling, the generic JSONL format.
- [references/attack-categories.md](references/attack-categories.md): categories, OWASP mapping, severity,
  report outline.
- garak: github.com/NVIDIA/garak. promptfoo red teaming: promptfoo.dev/docs/red-team/.
  PyRIT: github.com/microsoft/PyRIT.
- OWASP Top 10 for LLM Applications 2025; OWASP Top 10 for Agentic Applications; MITRE ATLAS
  AML.T0051 (LLM Prompt Injection), AML.T0054 (LLM Jailbreak).
