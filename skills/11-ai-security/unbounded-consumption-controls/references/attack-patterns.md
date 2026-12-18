# Unbounded consumption: attack patterns and defenses

Each pattern lists what the attacker does, why it works on LLM apps, how it shows up in your data, and the
controls that stop it. The rejection reasons named here are the ones `scripts/limits_sim.py` reports.

## Denial of wallet
**What:** many requests, or a few expensive ones, against a pay-per-token backend so the bill (not the
service) is the damage. OWASP LLM10:2025 lists it as "Denial of Wallet (DoW)".
**Why it works:** cost scales with tokens and the caller chooses most of them: input length, `max_tokens`,
number of completions, agent tasks that fan out into many calls. Autoscaling and hosted APIs keep serving,
so nothing breaks until the invoice.
**Signals:** tokens per hour for one key, user or tenant far above its usual level; output length near the
cap on most requests; spend alerts firing.
**Defenses:** authentication; per-scope `tokens_per_min` and `tokens_per_day`; `max_output_tokens` clamp;
input caps; gateway budgets per key (`llm-gateway-setup`); budget alerts with enforcement
(`cost-and-token-budgeting`). Simulator reasons: `token-rate`, `quota`, `output-cap`.

## Request floods and variable-length input floods
**What:** high request rates from one identity, or from many identities or IPs at once; or a stream of inputs
of varying, often maximal, length to exhaust capacity (OWASP: "Variable-Length Input Flood", "Continuous
Input Overflow").
**Why it works:** model calls are slow and hold capacity (GPU memory, provider concurrency) for seconds,
so a modest request rate can saturate a service.
**Signals:** request rate and concurrency spikes per scope; queue depth and p95 latency rising for everyone.
**Defenses:** per-scope request and token buckets, `max_concurrent`, a global backstop, bounded queues with
load shedding, timeouts. Per-IP or per-prefix limits slow account farms. Simulator reasons: `rate`,
`concurrency`.

## Sponge examples and resource-intensive prompts
**What:** inputs crafted to maximise compute, energy or latency per request. Shumailov et al., "Sponge
Examples: Energy-Latency Attacks on Neural Networks" (IEEE EuroS&P 2021, arXiv:2006.03463), showed inputs
that increased energy consumption of vision and language models by 10 to 200 times, and a 50-character
input that raised the latency of a commercial translation service from 1 ms to 6 s. For LLM apps the
practical forms are: inputs that fill the context window; prompts that ask for the longest possible output
("repeat this 10,000 times", "list every..."); requests for maximal reasoning effort; inputs with unusual
or rare tokens that tokenize into many more tokens than their character count suggests.
**Why it works:** cost per request varies by orders of magnitude, so request-rate limits alone do not bound
the load.
**Signals:** high input tokens per character, outputs hitting the cap, long durations, high concurrency at a
low request rate.
**Defenses:** cap input characters and tokens (count with the real tokenizer, since characters
underestimate rare-token inputs); clamp `max_tokens`; cap reasoning effort and `n`; per-request timeouts;
`max_concurrent` per scope; charge tokens at admission. Simulator reasons: `input-size`, `output-cap`,
`concurrency`, `token-rate`.

## Model extraction (functional replication)
**What:** systematic, high-volume querying to collect input/output pairs and train a copy, or to recover
model parameters. OWASP LLM10:2025 lists "Model Extraction via API" and "Functional Model Replication".
Tramer et al., "Stealing Machine Learning Models via Prediction APIs" (USENIX Security 2016) showed
extraction of models from prediction APIs. Carlini et al., "Stealing Part of a Production Language Model"
(ICML 2024, arXiv:2403.06634) recovered the embedding projection layer of production models through
ordinary API access that exposed logprobs and logit bias; the affected providers added defenses after
disclosure.
**Why it works:** each query is legitimate on its own; the attack is the volume and the pattern. Careful
attackers stay under per-minute limits and spread load over many accounts.
**Signals:** steady usage near the daily quota for days; prompts that are templated or that sweep a topic or
input space systematically; many accounts sharing a payment method, IP range or prompt template; heavy use
of logprobs.
**Defenses:** quotas per day/month per identity and per organisation; do not expose logprobs or
`logit_bias` unless needed; verified sign-up for higher tiers; review top consumers regularly (the
simulator's "top consumers" list); terms of service; output watermarking where you need evidence.

## Recursive agent loops and fan-out
**What:** a prompt (direct or injected through a document, web page or tool result) that makes an agent call
tools or itself repeatedly, or one request that fans out into many sub-agents or model calls. OWASP Agentic
ASI02 describes "loop amplification" where a planner repeatedly calls costly APIs, causing DoS or bill
spikes.
**Why it works:** one admitted request turns into an unbounded number of model and tool calls that no
per-request limit sees.
**Signals:** many model calls per user request; same tool and arguments repeated; run cost or duration far
above p99.
**Defenses:** step, tool-call, token, cost and wall-clock caps per run and loop detection
(`agent-monitoring-and-kill-switch`); count every internal model call against the originating user's
admission limits; bounded retries; a kill switch.

## Ingestion and embedding floods
**What:** uploading many or very large documents, or archives that expand to huge sizes, to a RAG or
fine-tuning pipeline, so chunking, OCR and embedding consume compute and storage.
**Why it works:** ingestion is often asynchronous and less monitored than chat, and embedding calls are
priced per token too.
**Signals:** embedding tokens per tenant spiking; ingestion queue depth; documents with very high page or
chunk counts.
**Defenses:** limits on file size, decompressed size, pages, chunks per document and documents per tenant per
day; a bounded ingestion queue with per-tenant fairness; quotas on embedding tokens; reject before
processing, not after.

## Glitch tokens and filter bypass
OWASP LLM10:2025 also lists glitch token filtering and an attack scenario of bypassing system input
filtering. Treat input validation as part of admission: normalise and validate input before it is counted
and sent, and keep the size checks independent of content filters so a filter bypass does not also bypass
the limits.

## What does not work on its own
- Alerts without enforcement (they fire after the money is spent).
- Asking the model to be brief or to stop after N steps (not enforced).
- CAPTCHAs or proof-of-work as the main control: useful friction on anonymous or free sign-up paths, but
  they hurt accessibility and cost a paid attacker little.
- IP-only limits: shared NAT and mobile carriers put many users behind one IP, and attackers rotate IPs.
