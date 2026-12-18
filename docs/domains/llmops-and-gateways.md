# Domain 10 — LLMOps & Gateways

> Most teams call model APIs directly from app code: keys spread everywhere, no budgets, no central logs,
> no way to swap models. An **LLM gateway** fixes all of that, and it is also where security policy belongs
> (see 🛡 `llm-security-gateway`).

## 1. Reference architecture (all self-hosted, free)

```
 apps / agents / voice agents
        │  virtual key (per app / user / team)
        ▼
 [ LLM GATEWAY ]  LiteLLM proxy  (or Portkey OSS gateway)
   ├─ authn + virtual keys, model allowlist per key
   ├─ budgets, rate limits, max tokens, request-size caps
   ├─ routing: local (Ollama/vLLM) ↔ fallbacks, retries, timeouts
   ├─ guardrail hooks: PII redaction (Presidio), injection classifier, content classifier
   ├─ caching (exact + semantic, Redis)
   └─ OpenTelemetry traces + spend logs
        ▼
 models: Ollama · llama.cpp · vLLM · (optional) external APIs
        ▼
 observability: Langfuse / Phoenix / OpenLIT  +  Prometheus/Grafana
```

## 2. Skills

| Skill | Judgment it encodes |
|---|---|
| `llm-gateway-setup` | Docker-compose LiteLLM + Postgres + Ollama; virtual keys; model aliases so apps never hard-code providers |
| `llm-observability-tracing` | OTel GenAI semantic conventions; what to log (prompt/version IDs, token counts, latency, tool calls) and what to redact |
| `cost-and-token-budgeting` | Estimate cost per request and per user; budgets and alerts; cheapest-model-that-passes-evals routing |
| `prompt-versioning-and-release` | Prompts as versioned artefacts; eval gate → canary → rollout → rollback |
| `semantic-caching` | When caching is safe (deterministic, non-personal); similarity thresholds; cache-poisoning risk 🛡 |
| `rate-limit-and-retry-strategy` | Exponential backoff with jitter, idempotency, provider 429 handling, circuit breakers |
| `llm-incident-response` | Spike in errors, cost or latency, or a quality drop: triage via traces, roll back the prompt or model |

## 3. Security responsibilities of the gateway (shared with domain 11)

| Control | Why |
|---|---|
| Provider keys only on the gateway | Clients get revocable, scoped virtual keys |
| Per-key budgets and rate limits | LLM10 Unbounded Consumption |
| Central PII redaction (in and out) | LLM02 Sensitive Information Disclosure |
| Model allowlists per key | Stop shadow use of unapproved models |
| Guardrail hook chain | Layered, probabilistic detection (LLM01) |
| Audit logs with prompt version + trace IDs | Incident reconstruction |
| Request/response size caps | Abuse and denial-of-wallet protection |

Note: some LiteLLM features live in an enterprise directory under a separate licence. Skills must use only
the MIT-licensed core features and say so.
