# Free tracing backends for LLM apps

All of these can be self-hosted at no cost. Check the licence against your use: "free to self-host" is not
always "open source".

| Backend | Licence | Runs as | Best for | Watch out for |
|---|---|---|---|---|
| Langfuse | MIT (core; enterprise folders under a separate licence) | Docker Compose / Helm: web + worker, Postgres, ClickHouse, Redis, S3/MinIO | LLM-specific views: sessions, users, prompt versions, scores, cost | Heaviest to run; size ClickHouse disk for retention |
| Arize Phoenix | Elastic License 2.0 | One container (SQLite or Postgres) | RAG debugging, evals next to traces, notebooks | ELv2 forbids offering it as a managed service to third parties |
| Jaeger | Apache-2.0 | One container (memory or Badger; Elasticsearch/Cassandra for scale) | Generic distributed tracing, very light | No token, cost or prompt views |
| OpenLIT | Apache-2.0 | Docker Compose with ClickHouse | OTel-native LLM and GPU dashboards | Smaller community |
| Grafana Tempo + Grafana | AGPL-3.0 | Containers, object storage | Teams already on Grafana | AGPL obligations if you modify and offer it as a service |

## Choosing
- Starting out, one developer: **Jaeger** or **Phoenix** in one container.
- A team shipping an LLM product that needs prompt and session views: **Langfuse**.
- Already running Grafana or another OTel backend: keep it and add GenAI attributes. You do not need a second
  backend.

Because everything is OTLP with GenAI conventions, switching backends means changing only the collector exporter.

## Sizing rule of thumb
One chat turn with retrieval and two tool calls is about 5-10 spans. Without content they are a few KB per
trace; with content they can be 10-100x larger. Set retention (for example 14-30 days) before launch, not
after the disk fills.
