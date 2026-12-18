---
name: unbounded-consumption-controls
description: Design and test the request-admission layer that stops denial-of-service, denial-of-wallet, sponge prompts and high-volume model extraction against LLM apps (OWASP LLM10 Unbounded Consumption) - authentication, per-user/tenant/key/IP token buckets for requests AND tokens, input size caps, max_tokens clamping, concurrency and queue limits, timeouts, daily quotas, agent and ingestion caps, alerts. Includes a stdlib reference limiter you can import, a simulator that replays a request log (or a synthetic attack) through your policy and shows who was throttled and why, and a policy linter. Use when exposing an LLM endpoint or agent to users, after a traffic or bill spike, when choosing rate limits, or when the user asks how to stop abuse, flooding or runaway consumption of an LLM API.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/limits_sim.py. Works with any model, provider, gateway or web framework; no network access.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,rate-limiting,dos,denial-of-wallet,quotas,abuse,llmops,agents
  owasp-llm: LLM10
  owasp-agentic: ASI02
  verified: "2026-12-18"
  version: "0.1.0"
---

# Unbounded Consumption Controls

An LLM call costs compute, money and capacity in proportion to tokens, and the caller chooses most of the
tokens. Without limits at the point where requests enter, one client can flood you, send prompts that make
every call slow and long ("sponge" inputs), keep an agent looping, or query you systematically to copy the
model. This skill designs that admission layer, then tests it against attack traffic before attackers do.

It sits next to these skills; use them for their parts:
- [cost-and-token-budgeting](../../10-llmops-gateways/cost-and-token-budgeting/SKILL.md): money reports,
  budgets and month-end projection (after the fact).
- [llm-gateway-setup](../../10-llmops-gateways/llm-gateway-setup/SKILL.md) and
  [llm-security-gateway](../llm-security-gateway/SKILL.md): per-key `rpm_limit`, `tpm_limit`,
  `max_parallel_requests` and budgets enforced in a LiteLLM proxy.
- [agent-monitoring-and-kill-switch](../agent-monitoring-and-kill-switch/SKILL.md): per-run step, token,
  cost and time caps inside an agent loop, and kill switches.

This skill covers what comes in front of all of them: who may send what, how much, how fast, and proof that
the numbers hold under attack.

## When to use
- Exposing a chat endpoint, API or agent to the public, customers or many internal users.
- Choosing rate limits, quotas, input caps and `max_tokens`, or reviewing someone else's numbers.
- After an incident: a traffic flood, a bill spike, a slow service, one tenant starving the others.
- Worried about model extraction (someone harvesting outputs to train a copy) or scraping.

## When not to use
- Attributing or forecasting spend across teams: use `cost-and-token-budgeting`.
- Bounding one agent run from inside the loop: use `agent-monitoring-and-kill-switch` (and set the
  admission limits here as the outer layer).
- Network-layer DDoS (SYN floods, volumetric attacks): that belongs to your CDN, load balancer or cloud
  provider. This skill handles application-layer abuse by clients that complete requests.

## Procedure

### 1. Identify every caller before spending anything
- Require authentication on every endpoint that reaches a model, embedding model or ingestion job. Anonymous
  access, if you must offer it, gets its own small scope and the tightest limits.
- Pick the scopes you will limit by, from most to least specific: API key, user, tenant/organisation, client
  IP (or IP prefix). Keyed limits stop one identity; IP limits slow account farming; tenant limits keep one
  customer from starving the others.
- Never take the scope from something the client can freely change per request (a header it sets, a
  `user` field in the body). Use the authenticated identity. Trust `X-Forwarded-For` only as set by your own
  proxy.

### 2. Cap each request before it costs anything
Check in this order, cheapest first, and reject with an error the client can act on:
1. **Body size** in bytes/characters at the web server or framework, before parsing JSON.
2. **Input tokens**, counted with the model's own tokenizer (or estimated from characters, then labelled as
   an estimate). Include conversation history, tool results and retrieved chunks, not only the new message.
3. **Output tokens**: always send `max_tokens` (or the provider's equivalent) to the model. Clamp a larger
   client value to your cap, or reject it. Never pass a client value through unchecked.
4. **Other cost multipliers**: number of completions per request (`n`), images, files, tools enabled,
   context-window size, reasoning effort. Each needs an allowed range.

### 3. Rate limit requests AND tokens per scope
A request limit alone lets a few huge requests through; a token limit alone lets a flood of tiny ones
through. Use both, as token buckets per scope (a steady rate plus a burst):
- `requests_per_min` + `burst_requests`, `tokens_per_min` + `burst_tokens`;
- charge tokens at admission as `input + max_tokens` (the worst case), then refund unused output when the
  call finishes, so concurrent requests cannot overshoot;
- `max_concurrent` per scope: long or slow calls (sponge inputs, long outputs, streaming) hold capacity even
  when the request rate is low;
- `tokens_per_day` (or per month) per scope: slow, steady abuse and extraction stay under every per-minute
  limit, so only a quota bounds the total;
- **global** limits as the backstop for many identities at once, set below what your provider quota or GPU
  capacity can take.

Return HTTP 429 with a `Retry-After` header for rate and quota rejections (the reference limiter computes
the wait). Copy [assets/policy.example.json](assets/policy.example.json) and set the numbers from your own
traffic: start at about 2-3x the p99 of legitimate per-user usage, then tighten.

### 4. Bound time, queues and loops
- Timeouts on every model call and an overall deadline per request. Cancel the upstream generation when the
  client disconnects (streaming), or you keep paying for output nobody reads.
- Bounded queues: when the queue is full, reject (429/503) instead of buffering without limit. Shed load
  by priority (paid before free, interactive before batch).
- Agents: maximum steps, tool calls, tokens and wall-clock time per run, enforced in code
  (`agent-monitoring-and-kill-switch`). Count every model call an agent makes against the same user's
  admission limits, so one request cannot fan out into hundreds of unmetered calls.
- Retries: at most one or two with backoff and jitter, and retries count against the limits too.

### 5. Limit ingestion and embedding paths
Uploads and RAG ingestion consume tokens too (embedding, chunking, OCR) and are often forgotten. Cap file
size, pages, decompressed size (archives and office files can expand far beyond their size on disk), chunks
per document and documents per tenant per day. Run ingestion through a bounded queue with per-tenant
quotas.

### 6. Reduce what a high-volume client can learn (model extraction)
- Do not return logprobs or allow `logit_bias` unless a customer needs them; attacks on production models
  have used them to recover model parameters (see references).
- Watch the top consumers per day and per week, not only the ones being rejected: extraction and scraping
  are designed to stay under rate limits. Signals: steady volume near the quota, very diverse or
  templated prompts, many new accounts from one payment method or IP range.
- Terms of service, a contract and quotas for high-volume use; watermark or fingerprint outputs if you need
  evidence later.

### 7. Lint the policy, then replay attacks against it
```bash
python scripts/limits_sim.py lint --policy policy.json
python scripts/limits_sim.py simulate --policy policy.json --log requests.jsonl \
  --must-admit user=alice --max-admitted-tokens 200000
```
- `lint` flags missing input/output caps, scopes without rates, no token rate, no concurrency limit, no
  quota, global-only limits, optional scopes, and limits that contradict each other (the largest allowed
  request is bigger than the token burst, one user may take all of the global capacity). Exit 1 at or above
  `--fail-on` (default `medium`).
- `simulate` replays a request log in time order, deterministically, and reports per scope and value:
  admitted, rejected by reason (`unidentified`, `input-size`, `output-cap`, `quota`, `concurrency`, `rate`,
  `token-rate`), clamped outputs, peak requests/tokens per minute, peak concurrency, top offenders and top
  consumers. Exit 1 when an assertion fails: any identity admitted more than `--max-admitted-tokens` or
  `--max-admitted-requests`, or any request of a `--must-admit FIELD=VALUE` rejected. `--per FIELD` adds
  fields to report on (needed when the policy has no per-identity scope). `--json` for CI.
- Use two kinds of logs: last week's real traffic (pseudonymised), to prove legitimate users are not
  throttled, and synthetic attacks, to prove abusers are. The example
  [assets/requests.attack.example.jsonl](assets/requests.attack.example.jsonl) has three normal users, one
  account flooding at 3 requests per second, and one sending sponge-style prompts with 400,000-character
  inputs, `max_tokens` of 100,000 and 90-second calls. With the example policy, all normal requests are
  admitted and both abusers are throttled; with
  [assets/policy.weak.example.json](assets/policy.weak.example.json) (global request rate only) the two
  abusers get about 5.5 million tokens admitted instead of about 147,000, and the assertion fails.

### 8. Enforce in the app with the reference limiter (or mirror it in your gateway)
```python
from limits_sim import Limiter, load_policy
limiter = Limiter(load_policy(policy_doc))                 # clock=time.monotonic by default
d = limiter.acquire({"user": user_id, "ip": client_ip}, input_tokens=n_in, max_tokens=req_max)
if not d.admitted:
    return error_429(d.reason, retry_after=d.retry_after_s)
try:
    resp = call_model(..., max_tokens=d.max_tokens)        # the clamped value, never the client's
finally:
    limiter.release(d, output_tokens=used_output_tokens)   # frees the slot, refunds unused tokens
```
It is thread-safe and in-process. With several replicas, keep the counters in a shared store (Redis or the
gateway), or each replica allows the full limit. Call `prune()` periodically so state for idle identities
does not grow without bound.

### 9. Alert on what limits do not catch
Alert on: spend or tokens per hour above a multiple of the usual for a scope, rejection rate spikes, a new
identity in the top consumers, queue depth, p95 latency and output length, and budget thresholds
(`cost-and-token-budgeting`). Have a runbook: lower a scope's limits, revoke a key, block an IP range, turn
off a feature, without a redeploy.

## Verification
- `limits_sim.py lint` on the production policy reports no `high` or `medium` findings, or each is accepted
  in writing.
- Replaying a recent day of real traffic: no legitimate user is rejected (`--must-admit` for key accounts),
  and peak usage per scope is well under each limit.
- Replaying the synthetic attack log: the flooder and the sponge sender are throttled and their admitted
  tokens stay under the budget you set (`--max-admitted-tokens`).
- Live test in staging with a test key: request 1 above the limit gets 429 with `Retry-After`, an oversized
  input is refused before it reaches the model, an oversized `max_tokens` is clamped (check the provider
  usage field), a disconnected stream stops generation, and a full queue rejects instead of waiting.
- The same limits hold when the app is bypassed (call the gateway directly with the app's key).

## Common mistakes
- Only a global limit: one client fills it and everyone else gets 429s. Limit per identity first.
- Limiting requests but not tokens (or the reverse). Huge requests and floods of small ones are both attacks.
- Trusting the client's `max_tokens`, `n` or context size, or not setting `max_tokens` at all.
- Counting only the user's message: history, retrieved chunks and tool results are most of the input.
- Charging tokens after the call finishes, so 50 concurrent requests all pass a nearly empty bucket.
- Estimating tokens as characters / 4 for billing or hard limits. It varies by tokenizer and language; use
  it only as a labelled pre-check and use the provider's usage fields for accounting.
- Per-replica in-memory limits behind a load balancer, so N replicas allow N times the limit.
- Unbounded queues and no timeouts: the service stays "up" while latency grows until everything times out.
- Rate limits keyed on a client-supplied user field, so an attacker rotates it per request.
- Alerts with no enforcement: the bill arrives before anyone reads the alert.
- CAPTCHAs or proof-of-work as the main control: they add friction for people (and accessibility
  problems) but do little against a paid attacker. Use them only on anonymous or free sign-up paths.

## Security notes
- This is the OWASP LLM10:2025 Unbounded Consumption control set (variable-length input floods, denial of
  wallet, continuous input overflow, resource-intensive queries, model extraction) and covers the loop
  amplification and costly API overuse described under OWASP Agentic ASI02 Tool Misuse and Exploitation.
- Limits are security configuration: review changes like code, and alert when a limit is raised.
- Logs for limits need identities, not prompt text. Hash or pseudonymise user ids; a request log for
  replay needs only timestamps, scope ids, token counts and durations.
- Rejection messages should say which limit applied and when to retry, without revealing other tenants'
  usage or internal capacity.
- Only run synthetic attack traffic against systems you own or are authorised to test; use the simulator,
  not a live flood, to tune numbers.
- The script reads JSON and JSON Lines files, makes no network calls and executes nothing it reads.

## References
- [references/attack-patterns.md](references/attack-patterns.md): denial of wallet, sponge examples, model
  extraction, recursive agent loops, ingestion floods, with the defense for each.
- OWASP Top 10 for LLM Applications 2025, LLM10 Unbounded Consumption:
  genai.owasp.org/llmrisk/llm102025-unbounded-consumption/.
- OWASP Top 10 for Agentic Applications 2026, ASI02 Tool Misuse and Exploitation:
  genai.owasp.org/agentic-applications-2026/asi02-tool-misuse-and-exploitation/.
- RFC 6585 section 4 (429 Too Many Requests) and RFC 9110 section 10.2.3 (Retry-After).
