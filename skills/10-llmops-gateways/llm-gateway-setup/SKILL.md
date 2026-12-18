---
name: llm-gateway-setup
description: Stand up a self-hosted LLM gateway with the LiteLLM proxy (free, open source) in front of local or hosted models - one OpenAI-compatible endpoint, per-team virtual keys with budgets and rate limits, retries, timeouts and model fallbacks - and verify it is locked down. Includes a config linter (hard-coded keys, default master key, missing fallbacks, prompt logging) and a smoke test that proves unauthenticated and bad-key requests are rejected. Use when several apps or teams call LLMs directly with shared provider keys, when you need fallbacks or spend limits, or when setting up or auditing a LiteLLM proxy.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/gateway_check.py. The gateway itself runs in Docker (Docker Desktop, Docker Engine or Podman) on Windows, macOS or Linux; Ollama for free local models.
metadata:
  domain: 10-llmops-gateways
  type: playbook
  tier: bronze
  hardware: cpu
  tags: llmops,gateway,litellm,routing,fallbacks,rate-limits,budgets,security
  network: "true"
  owasp-llm: LLM02,LLM10
  verified: "2026-12-18"
  version: "0.1.0"
---

# LLM Gateway Setup (LiteLLM proxy)

A gateway is the one place every LLM call goes through. Apps get a per-team key from the gateway instead of
the real provider key, and the gateway applies the rules: which models a key may use, how much it may spend,
how fast it may call, what to do when a model fails. This skill sets one up with the open-source
[LiteLLM proxy](https://github.com/BerriAI/litellm) (MIT for the open-source core) and Ollama for free local
models, then checks it.

## When to use
- Several apps or teams share one provider API key, or keys are pasted into app configs.
- You need fallbacks (model A is down or slow, use model B), retries and timeouts in one place.
- You need per-team spend caps, requests-per-minute limits or model allow-lists.
- You are reviewing an existing LiteLLM deployment.

## When not to use
- A single script calling one local model: call Ollama directly.
- PII redaction, guardrails and a security audit of the gateway: see `llm-security-gateway`, which builds
  on the same LiteLLM proxy.
- Tracing or cost reports on their own: see `llm-observability-tracing` and `cost-and-token-budgeting`.

## Procedure

### 1. Decide the model aliases
Apps should call stable aliases (`chat-default`, `chat-small`, `embed`), never provider model ids. Then you
can swap the model behind an alias without touching apps. Write down for each alias: the primary model, the
fallback, the timeout, and who may use it.

### 2. Pin the gateway version and check its supply chain
LiteLLM versions **1.82.7 and 1.82.8 on PyPI were malicious** (credential stealer, published on 2026-03-24
through a compromised CI dependency, removed within hours). So:
- Pin an exact image tag or, better, a digest (`image: ghcr.io/berriai/litellm@sha256:...`). Never use `latest`
  or `main-latest` in production.
- If any machine ever installed `litellm==1.82.7` or `1.82.8`, treat it as compromised: rotate every credential
  it could read and rebuild it.
- Upgrade on purpose: read the release notes, upgrade staging first, run step 6 again.

### 3. Write the config
Start from [assets/litellm-config.yaml](assets/litellm-config.yaml). It routes two local Ollama models
behind aliases, with a fallback, retries and timeouts. The rules that matter:
- **Every secret comes from the environment**, written as `os.environ/NAME`: `master_key`, `database_url`
  and every provider `api_key`. No literal keys in the file.
- **Fallbacks** in `router_settings.fallbacks`: a list of `{alias: [backup aliases]}`. A fallback model must
  be acceptable for the same data. Do not fall back from a local model to a hosted one for data that may not
  leave your network.
- **Timeouts and retries**: `timeout` per model and `num_retries` in `router_settings`. Without a timeout,
  one hung provider holds your app's worker threads.
- **No wildcard passthrough** (`model_name: "*"`) unless you mean "any key may call any model".
- Prompt and response bodies are not stored in spend logs by default. Keep it that way unless you have
  a retention policy (see Security notes).

Lint it before you start anything:

```bash
python scripts/gateway_check.py lint assets/litellm-config.yaml
```

The linter fails (exit 1) on high findings: literal secrets, the documented example master key `sk-1234`,
no `master_key` at all. It warns on missing fallbacks, timeouts and retries, wildcard models and prompt
logging. `--json` prints machine-readable output.

### 4. Run it
[assets/docker-compose.yml](assets/docker-compose.yml) starts the gateway and Postgres (needed for virtual
keys and spend tracking). It publishes port 4000 on `127.0.0.1` only. Copy
[assets/env.example](assets/env.example) to `.env`, fill in long random values, and keep `.env` out of git.

```bash
# long random values (any OS with Python):
python -c "import secrets; print('sk-' + secrets.token_urlsafe(32))"
docker compose --env-file .env -f assets/docker-compose.yml up -d
```

`LITELLM_SALT_KEY` encrypts provider credentials stored in the database. Set it once and never change it,
or stored credentials can no longer be decrypted. Ollama runs on the host. The compose file reaches it at
`host.docker.internal:11434` (Docker Desktop; on Linux the `extra_hosts` entry provides the same name).

### 5. Issue virtual keys, never the master key
The master key is for administrators only. Each app or team gets its own key, restricted to its models,
with a budget and rate limits:

```bash
curl -s http://127.0.0.1:4000/key/generate \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
  -d '{"models": ["chat-default", "chat-small"], "max_budget": 5, "budget_duration": "30d",
       "rpm_limit": 60, "tpm_limit": 100000, "metadata": {"team": "search"}}'
```

On Windows PowerShell use `curl.exe` (not the `curl` alias) or `Invoke-RestMethod`. Store the returned key in
the app's secret store. With local models the dollar budget is 0, so `rpm_limit` and `tpm_limit` are the
limits that matter. Put real prices in the config's `model_info` if you want spend numbers (see
`cost-and-token-budgeting`).

### 6. Smoke-test the running gateway

```bash
export GATEWAY_KEY=<a virtual key from step 5>        # PowerShell: $env:GATEWAY_KEY = "..."
python scripts/gateway_check.py smoke --base-url http://127.0.0.1:4000 --model chat-default
```

The smoke test checks that:
- `/health/liveliness` answers;
- a request **without a key** and one **with a wrong key** are both rejected (401/403);
- the key can list models and the alias is in the list;
- one tiny chat completion succeeds, and the test reports its latency.

It reads the key from the `GATEWAY_KEY` environment variable (`--key-env` to change the name) and never
prints it. Exit codes: 0 all passed, 1 a check failed, 2 usage error.

### 7. Point apps at the gateway
Any OpenAI-compatible client works: base URL `http://<gateway>:4000/v1` (or `/v1` behind your reverse
proxy), API key = the app's virtual key, model = the alias. Remove the provider keys from the apps.

## Verification
- `gateway_check.py lint` exits 0 on the deployed config.
- `gateway_check.py smoke` exits 0, including the two rejection checks.
- Fallback works: stop the primary model (for Ollama, use an alias pointing at a model that is not pulled),
  send a request to the alias and confirm the response comes from the fallback (the `x-litellm-model-id`
  or model field in the response, or the gateway logs).
- Rate limit works: send more than `rpm_limit` requests in a minute with a test key and get 429s.
- No app config or repository contains a provider key or the master key (`git grep -n "sk-"` and your secret
  scanner).

## Common mistakes
- Using `latest`/`main-latest` images or unpinned `pip install litellm`: you get whatever was published last.
- Handing the master key to apps because "it's internal".
- Falling back from a private local model to a hosted provider, so sensitive data leaves the network exactly
  when the local model is down.
- No timeout: a stuck upstream ties up every worker.
- Publishing port 4000 on `0.0.0.0` on a laptop or VM with a public IP.
- Turning on prompt storage in spend logs for debugging and forgetting it.

## Security notes
- **The gateway holds every provider key**: it is a high-value target. Run it on a private network, behind
  TLS, with the admin UI and `/key/*` routes reachable only by administrators. Keep the database private too.
- **Logs contain prompts if you let them.** Keep request and response bodies out of spend logs and of
  callbacks, unless there is a documented retention limit and redaction. Prompts often carry PII
  (OWASP LLM02).
- **Budgets and rate limits are your unbounded-consumption control** (OWASP LLM10): every key gets them,
  including internal ones.
- Rotate the master key and provider keys on any suspicion. Revoke virtual keys when an app is retired.
- The gateway does not make model output safe. Output handling and prompt-injection controls still apply in
  the app (see `output-handling-hardening`, `prompt-injection-defense`).

## References
- LiteLLM proxy docs: docs.litellm.ai (config settings, virtual keys, reliability and fallbacks, health checks).
- LiteLLM security update, March 2026 supply-chain incident: docs.litellm.ai/blog/security-update-march-2026.
- OWASP Top 10 for LLM Applications 2025 (LLM02 Sensitive Information Disclosure, LLM10 Unbounded Consumption).
- [references/gateway-hardening.md](references/gateway-hardening.md)
