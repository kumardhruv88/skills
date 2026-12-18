# ADR-NNNN: LLM serving stack for <service name>

- Status: proposed | accepted | superseded by ADR-NNNN
- Date: YYYY-MM-DD
- Deciders: <names / team>
- Review again by: <date, at most 6 months away: engines change fast>

## Context
- Workload: <chat / RAG / agents / batch jobs / embeddings>; who calls it; data sensitivity.
- Models: <model id and revision>, licence, size, context length needed.
- Traffic: peak concurrent requests <N>, requests/s <R>, prompt tokens p50/p90 <...>, output tokens p50/p90 <...>.
- Targets (SLOs): TTFT p95 <ms>, output tokens/s per user p50 <...>, error rate <...>, availability <...>.
- Hardware available: <GPU model x count, memory per GPU, memory bandwidth (datasheet), CPU/RAM, cloud/on-prem>.
- Constraints: free/open-source only; licence restrictions; air-gapped; ops skills on the team.

## Options considered
| Criterion | Option A: <engine + version> | Option B | Option C |
|---|---|---|---|
| Runs on our hardware (vendor, generation) | | | |
| Weight format / quantisation we plan (from quantization-selection) | | | |
| Capacity estimate (serving_capacity.py): KV tokens, max sequences | | | |
| Measured TTFT p95 / tokens/s at target concurrency (load test) | | | |
| Prefix caching, speculative decoding, structured output, multi-LoRA needed? | | | |
| Multi-GPU (tensor/pipeline parallel) | | | |
| OpenAI-compatible API, metrics, health endpoints | | | |
| Auth / bind defaults; security track record and patch cadence | | | |
| Licence (incl. any non-OSS parts) | | | |
| Project status (active, maintenance mode, archived) and release cadence | | | |
| Operational cost: image size, startup time, upgrade effort | | | |

## Decision
We will use <engine> <exact version / image digest> with <model + quantisation> on <hardware>, configured as
<key flags: max model length, memory fraction, parallel size, KV dtype>.

## Evidence
- Capacity estimate: <paste serving_capacity.py output, marked ESTIMATE>.
- Load test: <tool, prompt/output length distribution, concurrency steps, results table, date>.
- Quality check of the quantised model: <KL divergence / task eval results>.

## Consequences
- Positive: <...>
- Negative / risks: <...>, with mitigations.
- Security: bound to a private interface; auth via <gateway / --api-key>; image pinned by digest;
  model files from <trusted source> with hashes checked.
- Exit plan: how we would switch engines (OpenAI-compatible API keeps clients unchanged).

## Follow-ups
- [ ] Dashboards and alerts: queue length, KV-cache usage, TTFT, tokens/s, errors.
- [ ] Re-run the load test after each engine or model upgrade.
