# Gateway hardening checklist

Use this list when reviewing a LiteLLM (or any) LLM gateway deployment. Each line is a yes/no question.

## Supply chain
- [ ] The image is pinned to an exact release tag or a digest, not `latest` / `main-latest`.
- [ ] Python installs pin `litellm==X.Y.Z` with hashes (`pip install --require-hashes`), and 1.82.7 / 1.82.8
      appear nowhere in lock files or image history (malicious releases, March 2026).
- [ ] Upgrades go to staging first, then `gateway_check.py smoke` runs, then production.

## Network
- [ ] The gateway listens on a private network or `127.0.0.1`; public access only through a TLS reverse proxy.
- [ ] Admin routes (`/key/*`, `/user/*`, `/team/*`, the admin UI) are reachable by administrators only.
- [ ] The database is not reachable from outside the gateway's network.
- [ ] Outbound traffic from the gateway is limited to the model endpoints it needs.

## Keys
- [ ] `master_key`, `database_url`, `LITELLM_SALT_KEY` and provider keys come from the environment or a secret
      manager, never from the YAML file or the image.
- [ ] No app holds the master key or a provider key; each app or team has its own virtual key.
- [ ] Every virtual key has a model allow-list, `rpm_limit`/`tpm_limit`, and a `max_budget` with
      `budget_duration` where models cost money.
- [ ] There is a written rotation procedure, and someone has run it once.

## Routing
- [ ] Every alias has a timeout; `num_retries` is small (1-3), so retries cannot multiply load during an outage.
- [ ] Fallbacks stay inside the same data boundary (local to local, approved provider to approved provider).
- [ ] No wildcard model passthrough unless it is intended and documented.

## Data
- [ ] Prompt and response bodies are not stored in spend logs or sent to callbacks, or there is a retention
      limit, redaction and an owner.
- [ ] Gateway logs are not shipped to third-party services without review.

## Observability
- [ ] Health endpoints (`/health/liveliness`, `/health/readiness`) are monitored.
- [ ] 429 and 5xx rates per key and per model are on a dashboard, with an alert.
- [ ] Traces follow the OpenTelemetry GenAI conventions (see `llm-observability-tracing`).
