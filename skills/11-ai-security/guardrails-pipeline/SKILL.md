---
name: guardrails-pipeline
description: Design, deploy and measure a guardrail pipeline for LLM apps - input, retrieval, output and action rails ordered from cheap deterministic checks to classifiers (Prompt Guard, Llama Guard, ShieldGemma) to LLM rails (NeMo Guardrails), with fail-open/closed decisions, latency budgets, log-only rollout, and evaluation of detection rate, false positives and latency per category and language. Includes a NeMo Guardrails config for a local Ollama model and a guardrail evaluation script with CI gates. Use when the user wants guardrails, content moderation, safety filters or jailbreak/injection detection, or needs to know whether a guardrail actually works.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/rail_eval.py. Optional free components - NVIDIA NeMo Guardrails (Apache-2.0), Ollama (MIT), Llama Prompt Guard / Llama Guard (Llama licence), ShieldGemma (Gemma terms), Presidio (MIT).
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,guardrails,moderation,prompt-injection,jailbreak,evaluation,multilingual
  owasp-llm: LLM01,LLM05,LLM02,LLM09
  owasp-agentic: ASI01
  atlas: AML.T0051,AML.T0054
  verified: "2026-12-18"
  version: "0.1.0"
---

# Guardrails Pipeline

A guardrail that nobody measured is a guess with latency. Build rails as a pipeline of independent checks,
cheapest first, decide what happens when each one fails, and evaluate them on your own traffic (including
every language you serve) before they block anything.

## When to use
- Adding moderation, jailbreak/injection detection, PII filtering or topic restriction to an LLM app.
- Choosing between guardrail tools or models.
- A guardrail blocks good users, misses attacks, or adds too much latency.

## When not to use
- Agents with dangerous tools: guardrails are a layer; first apply [agent-threat-model](../agent-threat-model/SKILL.md)
  and [human-approval-gates](../human-approval-gates/SKILL.md).
- Central deployment across many apps: run the rails in the [llm-security-gateway](../llm-security-gateway/SKILL.md).

## Procedure
1. **Write the policy** in plain language: what must be blocked, what must never be blocked (e.g. medical
   questions in a health app), per user segment and language.
2. **Lay out the pipeline** with [references/pipeline-design.md](references/pipeline-design.md): deterministic
   rails (limits, sanitising, redaction, schemas, allowlists), then small classifiers, then LLM rails. Mark each
   rail fail-open or fail-closed and give the pipeline a latency budget.
3. **Start from the NeMo config** in [assets/nemo/](assets/nemo/) (self-check input/output with a local Ollama
   model) or your gateway's guardrail hooks. Keep prompts treating content as data.
4. **Build an evaluation set:** real benign traffic (sampled, anonymised) plus attacks per category
   (injection, jailbreak, PII requests, abuse, off-topic) in each language, including paraphrases and
   encodings. Re-use the golden-set practices from
   [golden-dataset-curation](../../09-evals/golden-dataset-curation/SKILL.md).
5. **Measure** by running every input through the pipeline and recording `blocked` and `latency_ms`:
   ```bash
   python scripts/rail_eval.py results.jsonl --min-detection 0.9 --max-fpr 0.02 --max-p95-ms 150
   ```
   Read the per-category and per-language rows; averages hide failing slices (example in [assets/](assets/)
   shows a Hindi gap).
6. **Roll out in log-only mode,** compare flags with human review, tune thresholds, then enable blocking per
   rail. Keep a user-facing message and an appeal path for false positives.
7. **Gate in CI:** run `rail_eval.py` with the agreed thresholds whenever rails, prompts or models change.

## Verification
- `rail_eval.py` passes the agreed gates on a held-out set, with per-language results reported.
- Each rail has a documented fail-open/closed decision and timeout.
- p95 added latency is within budget in production metrics.

## Common mistakes
- One LLM rail for everything: slow, expensive and still bypassable.
- Measuring only attack detection, then blocking 5% of real users.
- English-only evaluation for a multilingual product.
- Treating a guardrail as the defence for an agent with send/pay/delete tools.

## Security notes
Guardrail prompts and classifiers can themselves be targeted (inputs crafted to pass the check); keep
deterministic controls behind them. Evaluation sets contain attack strings: label them and keep them out of
training data and production prompts. The script reads local files only.

## References
- [references/pipeline-design.md](references/pipeline-design.md): rail placement, tools, latency, rollout rules.
- NVIDIA NeMo Guardrails docs; Meta Llama Guard and Prompt Guard model cards; Google ShieldGemma; OWASP LLM01/LLM05.
