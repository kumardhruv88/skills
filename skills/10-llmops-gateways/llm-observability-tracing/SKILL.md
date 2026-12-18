---
name: llm-observability-tracing
description: Add tracing to LLM apps and agents with OpenTelemetry and the GenAI semantic conventions, send it to a free self-hosted backend (Langfuse, Arize Phoenix, Jaeger), and keep prompts, PII and secrets out of telemetry. Includes a linter for exported spans that checks required GenAI attributes (operation, provider, model, token usage), flags deprecated names (gen_ai.system, prompt_tokens) and finds leaked keys, emails and card numbers. Use when you cannot tell why an LLM call was slow, wrong or expensive, when setting up LLM observability, choosing a tracing backend, or reviewing what your traces store.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/trace_lint.py. Backends and the OpenTelemetry Collector run in Docker on Windows, macOS or Linux.
metadata:
  domain: 10-llmops-gateways
  type: playbook
  tier: bronze
  hardware: cpu
  tags: llmops,observability,tracing,opentelemetry,langfuse,phoenix,privacy,security
  owasp-llm: LLM02
  verified: "2026-12-18"
  version: "0.1.0"
---

# LLM Observability and Tracing

A trace shows each step of one request: retrieval, each model call, each tool call, with timing, model,
token counts and errors. Without it, "the bot was slow and wrong yesterday" cannot be debugged. This skill
instruments an app with OpenTelemetry using the **GenAI semantic conventions**, so any backend can read the
data, and keeps the trace store from becoming a second copy of every user's private data.

## When to use
- You cannot answer "which step was slow / which model answered / how many tokens" for a given request.
- You are setting up observability for an LLM app, a RAG pipeline or an agent.
- You are choosing between tracing backends.
- You need to check what your traces store before an audit or a launch.

## When not to use
- Offline quality evaluation (golden sets, LLM-as-judge): see the evaluation skills. Traces feed them but do
  not replace them.
- Spend reports and budgets: see `cost-and-token-budgeting` (it can read token counts from these traces).

## Procedure

### 1. Know the attributes that matter
The GenAI conventions (now maintained in the separate `semantic-conventions-genai` repository) define span
attributes. The ones every model-call span needs:

| Attribute | Example | Why |
|---|---|---|
| `gen_ai.operation.name` | `chat`, `embeddings`, `execute_tool`, `invoke_agent` | what the span is |
| `gen_ai.provider.name` | `ollama`, `openai`, `anthropic` | who served it (replaces `gen_ai.system`) |
| `gen_ai.request.model` / `gen_ai.response.model` | `chat-default` / `llama3.2:3b` | alias asked for vs model that answered |
| `gen_ai.usage.input_tokens` / `output_tokens` | `412` / `96` | cost and context-size questions (replace `prompt_tokens` / `completion_tokens`) |
| `error.type` + span status | `timeout` | failures |

Span names follow `{operation} {model}`, for example `chat chat-default`. Message content
(`gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`) is **opt-in** and is
covered in step 4. Libraries in transition may emit old and new names together. Dashboards that group by
`gen_ai.system` break when a library drops it, so key them on `gen_ai.provider.name`.

### 2. Instrument
Pick one way and use it everywhere:
- **Auto-instrumentation of the client library**: for example `opentelemetry-instrumentation-openai-v2` for
  any OpenAI-compatible client (Ollama, vLLM, a LiteLLM gateway). Add the OTel SDK and an OTLP exporter, and
  call the instrumentor once at startup.
- **At the gateway**: LiteLLM can emit OpenTelemetry spans for every call it proxies (its OTel callback).
  You get one place, but you lose the app-side steps (retrieval, tools), so add app spans too.
- **Manual spans** around retrieval, tool calls and agent steps, with the same attribute names. Put the model
  call span inside them, so one trace shows the whole request.

Set `service.name` and `deployment.environment.name` on the resource. Propagate trace context (W3C
`traceparent`) between services, including to the gateway.

### 3. Run a collector and a backend
Send OTLP to an **OpenTelemetry Collector** on `127.0.0.1:4317/4318`, never straight from apps to a vendor.
The collector is where you drop or redact data before storage. Start from
[assets/otel-collector.yaml](assets/otel-collector.yaml). It deletes content attributes, writes a local
JSON file for linting, and forwards to Langfuse.

Free self-hosted backends (details in [references/backends.md](references/backends.md)):
- **Langfuse** (MIT core): LLM-specific UI (sessions, prompts, scores, cost), OTLP endpoint
  `/api/public/otel`. Self-hosting needs Postgres, ClickHouse, Redis and S3-compatible storage (MinIO).
- **Arize Phoenix** (Elastic License 2.0, free to self-host, not OSI open source): single container, strong
  for RAG and evals, accepts OTLP.
- **Jaeger** (Apache-2.0): generic tracing, no LLM views, very light. Good enough to start.

### 4. Decide about content, then enforce it
Prompts and responses in traces are the most useful debugging data and the biggest privacy risk. Choose one
policy per environment and write it down:
1. **Off (default in production)**: no content attributes. Instrumentations keep content off unless told
   otherwise; for the OpenAI v2 instrumentation that is `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`
   unset or `false`. The collector deletes content attributes anyway, as a second line.
2. **Redacted**: content kept after PII and secret redaction (see `pii-and-secret-redaction`), with a short
   retention period and access limited to the on-call team.
3. **Full, development only**, with synthetic data.

Never put API keys, auth headers or raw tool credentials into span attributes. Instrumentations of HTTP
clients can record headers. Check the configuration.

### 5. Lint what you actually export
Export a sample (the collector `file` exporter writes OTLP JSON lines), then:

```bash
python scripts/trace_lint.py out/traces.jsonl                    # fail on leaked secrets (high)
python scripts/trace_lint.py out/traces.jsonl --fail-on medium   # also fail on PII and schema gaps
```

The linter checks:
- **Leaks:** keys, tokens and private keys in any attribute (high); emails, Luhn-valid card numbers and US
  SSNs (medium).
- **Schema gaps:** missing operation, provider, model or token usage on successful inference spans.
- **Deprecated names, and content capture:** both reported as low.

It never prints the values it found. It also accepts flat JSON Lines spans; see
[assets/traces.example.jsonl](assets/traces.example.jsonl). Add it to CI on a trace sample from your
integration tests.

### 6. Use the traces
Useful views to build first:
- p50/p95 latency per operation and model;
- error rate by `error.type`;
- tokens per request (by route or feature);
- the slowest traces of the day;
- fallback rate (`gen_ai.request.model` ≠ the expected `gen_ai.response.model`).

## Verification
- One request produces one trace that contains the app span, retrieval/tool spans and the model span(s).
- `trace_lint.py --fail-on medium` exits 0 on a production-like sample: 100% of inference spans complete, no
  PII, no secrets.
- With content capture off, no `gen_ai.input.messages` / `gen_ai.output.messages` appear in the backend:
  search for one known test prompt and find nothing.
- The collector and backend ports are bound to localhost or a private network.

## Common mistakes
- Exporting straight from apps to a SaaS backend, which leaves no place to redact.
- Turning on content capture to debug one issue and leaving it on in production.
- Grouping dashboards by `gen_ai.system`, which disappears as libraries adopt `gen_ai.provider.name`.
- Tracing only at the gateway and then not seeing retrieval or tool time.
- Sampling away all error traces: sample by keeping errors and slow requests, then a fraction of the rest.
- Assuming traces are internal so they need no access control.

## Security notes
- **Traces are a data store**: they need retention limits, access control and inclusion in data-subject
  deletion processes when they hold user content (OWASP LLM02).
- Treat captured prompts and tool outputs as **untrusted** when you render them in a trace UI: they can
  contain HTML or injection text aimed at whoever reads them, or at an LLM-based trace analyser.
- Secrets in traces are incidents: rotate the key, then purge the spans.
- Keep the backend's admin credentials out of the collector config. Pass them as environment variables.

## References
- OpenTelemetry GenAI semantic conventions: opentelemetry.io/docs/specs/semconv/gen-ai/ and the
  github.com/open-telemetry/semantic-conventions-genai repository.
- OpenTelemetry Collector contrib (attributes processor, file exporter): github.com/open-telemetry/opentelemetry-collector-contrib.
- Langfuse self-hosting and OpenTelemetry docs: langfuse.com/self-hosting, langfuse.com/integrations/native/opentelemetry.
- Arize Phoenix: github.com/Arize-ai/phoenix; Jaeger: jaegertracing.io.
- [references/backends.md](references/backends.md)
