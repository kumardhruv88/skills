---
name: llm-security-gateway
description: Put a self-hosted LLM security gateway (LiteLLM proxy + Presidio, free and open source) between apps and models so provider keys never ship in app code and every call gets authentication, per-key budgets and rate limits, output caps, PII redaction, guardrails and audit logs. Includes a docker-compose stack defaulting to a local Ollama model and a config/source auditor. Use when the user calls LLM APIs from apps, worries about leaked API keys, cost blow-ups or PII going to providers, wants centralised guardrails, or asks for an AI/LLM gateway or proxy.
license: MIT
compatibility: Docker + Docker Compose for assets/docker-compose.yml (LiteLLM MIT, Presidio MIT, Postgres, Ollama MIT). Python 3.10+ (stdlib only) for scripts/audit_gateway_config.py. Some LiteLLM features are enterprise-only; verify per version.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,gateway,llmops,litellm,presidio,pii,rate-limiting,cost
  owasp-llm: LLM02,LLM10,LLM03
  owasp-agentic: ASI03
  atlas: AML.T0034,AML.T0029
  verified: "2026-12-18"
  version: "0.1.0"
---

# LLM Security Gateway

Without a gateway, every app holds a provider key, sets its own (or no) limits and sends raw user data to the
model. A gateway gives you **one place** for credentials, quotas, redaction, guardrails and logs, so apps hold
only a revocable, budgeted key.

## When to use
- Apps or scripts call LLM APIs directly with provider keys.
- You need per-app/per-user budgets, rate limits, model allowlists or a spend report.
- PII must be redacted before it reaches a third-party model.
- You want guardrails applied consistently across many apps.

## When not to use
- Prompt-injection design for one agent: [prompt-injection-defense](../prompt-injection-defense/SKILL.md)
  (a gateway classifier is one layer, not the fix).
- Escaping model output in your app: [output-handling-hardening](../output-handling-hardening/SKILL.md).

## Procedure
1. **Audit what exists.** Find provider keys and direct calls:
   ```bash
   python scripts/audit_gateway_config.py path/to/config.yaml --src path/to/app
   ```
   Rotate any key found in source or git history: assume it is compromised.
2. **Start the gateway** from [assets/](assets/): copy `docker-compose.yml`, `litellm-config.yaml` and
   `.env.example` (rename to `.env`, set long random values). `ollama pull llama3.2` on the host, then
   `docker compose up -d`. It binds to `127.0.0.1:4000` only.
3. **Expose models by alias** (`chat-default`), never provider ids, so you can switch models without
   touching apps. Provider keys live only in the gateway's environment (`os.environ/NAME`).
4. **Issue one virtual key per app/environment** with a model allowlist, budget, rpm limit and expiry
   (example in [references/gateway-controls.md](references/gateway-controls.md)). Apps read it from their
   environment. The master key never leaves the admin's machine/secret store.
5. **Set limits everywhere:** `max_tokens` per model, `rpm`/`tpm`, `max_parallel_requests`, timeouts, and a
   global `max_budget`. Loops in agents are the usual cause of runaway cost.
6. **Add guardrails:** Presidio PII redaction `pre_call`; optionally an injection/content classifier
   (Prompt Guard / Llama Guard on a local server) via a custom guardrail. Measure false positives first; log
   before you block.
7. **Point apps at the gateway** (OpenAI-compatible base URL `http://<gateway>:4000`, header
   `Authorization: Bearer <virtual key>`). Remove provider SDK keys from apps.
8. **Log and review:** spend per key, blocked requests, guardrail hits. Optional Langfuse callback for traces.
9. **Re-run the auditor** until it reports no high findings. `fixtures/vuln-gateway/` is a runnable
   before/after example: `python fixtures/vuln-gateway/check.py`.

## Verification
- `audit_gateway_config.py` exits 0 on the config and on each app's source.
- A request with no key or a revoked key gets 401; a key over budget or rate gets 4xx, not a provider call.
- A prompt containing a test email/phone number reaches the model redacted (check gateway logs).
- Apps still work after their provider keys were removed.

## Common mistakes
- Gateway exposed on `0.0.0.0` with the admin UI and master key reachable from the internet.
- One shared virtual key for every app: no attribution, no targeted revocation.
- Budgets set but no database configured, so key-level limits silently don't apply.
- Assuming the gateway's injection classifier makes agents safe.

## Security notes
The compose file binds to localhost; put TLS and authentication in front before exposing it. Never commit
`.env`. Pin image versions/digests for production instead of `latest`/`main-stable`. The auditor reads files
only; it makes no network calls and executes nothing. Logs may contain prompts: set retention and access rules.

## References
- [references/gateway-controls.md](references/gateway-controls.md): risk → control → config map, virtual keys, alternatives.
- LiteLLM proxy docs (docs.litellm.ai), Presidio docs (github.com/data-privacy-stack/presidio; the old MCR images are no longer updated), OWASP LLM10:2025.
