# Gateway control map

| Risk | Gateway control | LiteLLM mechanism (verify for your version) | OWASP |
|---|---|---|---|
| Leaked provider keys | Provider keys only on the gateway; apps hold revocable virtual keys | `api_key: os.environ/...`, `/key/generate` | LLM02, LLM10 |
| Runaway spend | Per-key and global budgets, budget reset windows | `max_budget`, `budget_duration`, key-level `max_budget` | LLM10 |
| Abuse/DoS | Requests/tokens per minute per key, parallel limits, timeouts | `rpm`/`tpm`, key `rpm_limit`/`tpm_limit`, `max_parallel_requests`, `timeout` | LLM10 |
| Unbounded output | Output token caps per model | `max_tokens` in `litellm_params` | LLM10 |
| PII to third parties | Redact/mask before the provider sees it | Presidio guardrail `mode: pre_call` | LLM02 |
| Unapproved models | Model allowlist per key/team; aliases hide provider ids | key `models: [...]`, `model_name` aliases | LLM03 |
| Injection / harmful content | Classifier guardrails (pre_call) and output checks (post_call) | guardrails list; custom guardrail hooks for Llama Guard / Prompt Guard via a local server | LLM01, LLM05 |
| No audit trail | Spend + request logs with key/user ids; retention policy | DB spend logs, callbacks to Langfuse (MIT) | LLM10 (detection and forensics) |
| Admin takeover | Master key from env, rotated, never given to apps; UI not exposed publicly | `master_key`, network bind to localhost / private | ASI03 |

## Virtual key example (admin, from a trusted machine)
```bash
curl -s http://localhost:4000/key/generate \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
  -d '{"models": ["chat-default"], "max_budget": 5, "budget_duration": "30d", "rpm_limit": 30, "duration": "90d", "metadata": {"app": "support-bot"}}'
```

## Alternatives (all free/open source)
- Agent Router, formerly Envoy AI Gateway (Apache-2.0), Kong AI Gateway OSS plugins, Portkey gateway (MIT). Same principles apply:
  credentials at the edge, per-caller limits, guardrail hooks, logs.
- Guardrail engines that plug into a gateway: NVIDIA NeMo Guardrails (Apache-2.0), Llama Guard / Prompt Guard
  served by a local inference server.
- LLM Guard (ProtectAI) was archived in 2026; prefer maintained alternatives for new deployments.
