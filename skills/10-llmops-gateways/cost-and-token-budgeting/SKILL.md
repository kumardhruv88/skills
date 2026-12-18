---
name: cost-and-token-budgeting
description: Measure, attribute, budget and cut LLM token spend - per model, team, feature and request - using your own price table (no hard-coded vendor prices), with gateway-enforced limits and month-end projection. Includes a cost report that reads usage logs or OpenTelemetry GenAI spans, handles cached-input pricing, finds the most expensive requests and fails CI when a budget is exceeded or projected to be. Use when the LLM bill surprised you, before launch to set budgets, when choosing where to cut tokens, or to defend against runaway agents and denial-of-wallet.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/cost_report.py. Works with any provider or local model that reports token usage.
metadata:
  domain: 10-llmops-gateways
  type: playbook
  tier: bronze
  hardware: cpu
  tags: llmops,cost,tokens,budgets,finops,rate-limits,caching,security
  owasp-llm: LLM10
  verified: "2026-12-18"
  version: "0.1.0"
---

# Cost and Token Budgeting

LLM cost is `tokens x price`, summed over every call, including the calls nobody planned: retries,
agent loops, fallbacks, long histories. This skill measures where the tokens go, attributes them to teams
and features, enforces budgets before the bill arrives, and cuts the biggest items first.

## When to use
- The bill was higher than expected and nobody knows which feature or team caused it.
- Before launch, to set per-team and per-feature budgets and alerts.
- Choosing between optimisations (smaller model, caching, shorter context, batching).
- Agents or public endpoints could run up unbounded spend (denial-of-wallet).

## When not to use
- Fully local models with fixed hardware cost: the cost is GPU time, not tokens. Use this skill with an
  amortised per-token rate only if you need to compare against hosted options, or to allocate capacity.
- Latency problems: see `voice-latency-budget` or the tracing skill.

## Procedure

### 1. Measure tokens from the source of truth
Use the **usage fields returned by the provider or gateway** (`usage.prompt_tokens`/`completion_tokens`, or
`input_tokens`/`output_tokens`), or the GenAI trace attributes `gen_ai.usage.input_tokens` /
`output_tokens` (see `llm-observability-tracing`). Do not estimate from characters. Tokenizers differ by
model, and "~4 characters per token" holds only for English with some tokenizers. Estimate *before* a call
only for guards (rejecting huge inputs), with the model's own tokenizer.

Log one record per model call with `ts`, `model` (the one that served it), `input_tokens`, `output_tokens`,
`cached_input_tokens` if the provider reports it, and attribution tags: `team`, `feature`, `key` or
`tenant`. Do **not** log the prompt to get cost. A hashed user id is enough for per-user limits.

### 2. Build the price table yourself
Prices change often and differ for cached input, batch jobs and long contexts, so this skill ships none.
Copy the current prices from each provider's pricing page into
[assets/prices.example.json](assets/prices.example.json) format, with the date you checked. Put prices
in strings, per 1M tokens. For local models, use an amortised rate if you need comparisons: (server or GPU
cost per hour) / (tokens per hour at realistic utilisation). Reasoning or "thinking" tokens are usually
billed as output tokens. Check the provider's usage fields to confirm they are included.

### 3. Report

```bash
python scripts/cost_report.py usage.jsonl --prices prices.json --group-by team --group-by feature
python scripts/cost_report.py usage.jsonl --prices prices.json --budget budget.json --month 2026-12
```

The report gives:
- total, per-request p50/p95/max, the cost by model and by each tag, and the most expensive requests (by line
  number);
- a linear month-end projection;
- a status for each line of [assets/budget.example.json](assets/budget.example.json): `OK`, `WARN` (≥80%),
  `PROJECTED-OVER` or `OVER`.

Cached input tokens are charged at `cached_input`. Models missing from the price table are an error, not a
silent zero (`--allow-unpriced` to override and list them). It reads plain records or GenAI spans, which it
prices by `gen_ai.response.model`.

Exit codes: 1 when a budget is over (add `--fail-on-projection` to also fail on projected overruns), 2 on bad
input, 0 otherwise. `--json` for dashboards.

### 4. Enforce limits where they cannot be skipped
Reports find problems after the fact; limits stop them. In order of importance:
1. **`max_tokens` on every call**, sized to the task: output tokens are usually the expensive ones.
2. **Caps on loops**: maximum agent steps, tool calls and retries per request; a wall-clock limit per task.
3. **Input caps**: maximum input length per request, maximum conversation history, RAG top-k.
4. **Gateway limits per key**: `max_budget` + `budget_duration`, `rpm_limit`, `tpm_limit`, model allow-list
   (see `llm-gateway-setup`). These hold even when the app has a bug.
5. **Per-user or per-tenant quotas** for anything public, behind authentication.
6. **Alerts** at 50/80/100% of each budget, and on anomalies (a key using >3x its usual tokens per hour).

### 5. Cut the biggest line first
Look at the report, then apply the levers that move that line:

| Lever | Typical effect | Check before shipping |
|---|---|---|
| Cap / shorten outputs (`max_tokens`, "answer in ≤3 sentences", structured output) | large when outputs dominate | quality evals |
| Trim context: fewer RAG chunks, summarise old turns, drop unused tool schemas | large for chat/RAG | retrieval recall, answer quality |
| Prompt caching: stable prefix first (system prompt, tools, documents), variable parts last | large for repeated prefixes | provider's cache rules and minimum length |
| Route easy requests to a smaller model (cascade), escalate on low confidence | large at scale | per-route evals, escalation rate |
| Batch APIs for offline jobs | provider discount | latency is acceptable |
| Semantic cache for repeated questions | depends on repetition | stale or cross-user answers (see Security notes) |
| Fix retries and loops (one retry, with backoff; agent step caps) | removes spikes | error rate |

Re-run the report after each change with the same window to confirm the saving.

## Verification
- `cost_report.py` on last month's usage is within a few percent of the provider invoice. If not, find the
  missing calls (retries, fallbacks, background jobs, embeddings).
- Every team and feature has a budget line, and the CI or cron job fails or alerts on `OVER`.
- A test key with a tiny `max_budget` is refused by the gateway once it is spent.
- A synthetic runaway agent (a loop that keeps calling the model) is stopped by the step cap, not by the
  budget alert.

## Common mistakes
- Estimating tokens from characters instead of using usage fields.
- Hard-coding prices in code, which go stale silently.
- Counting only chat calls and forgetting embeddings, retries, fallbacks, evals and background jobs.
- Optimising the system prompt (small) while ten RAG chunks per call (large) go unnoticed.
- Budgets with alerts but no enforcement, so the alert arrives after the money is gone.
- A semantic cache shared across users, which leaks one user's answer to another.

## Security notes
- **Denial-of-wallet is an attack** (OWASP LLM10 Unbounded Consumption): unauthenticated endpoints, huge
  inputs, prompts that trigger long outputs or agent loops. Use authentication, input caps, `max_tokens`,
  step caps and per-key limits, not just alerts.
- Usage logs are personal data when they carry user ids. Hash or pseudonymise ids, limit retention, and do
  not log prompt text for cost purposes.
- Cache keys must include the tenant/user and the permission scope. Never serve a cached answer across
  access boundaries.
- Price tables and budgets are configuration: review changes like code. A wrong unit (per 1K vs per 1M)
  changes cost by 1000x.

## References
- OWASP Top 10 for LLM Applications 2025: LLM10 Unbounded Consumption.
- OpenTelemetry GenAI semantic conventions (usage attributes): opentelemetry.io/docs/specs/semconv/gen-ai/.
- LiteLLM budgets and rate limits per virtual key: docs.litellm.ai (virtual keys, budgets).
- Your providers' pricing pages, with the date checked recorded in the price table.
