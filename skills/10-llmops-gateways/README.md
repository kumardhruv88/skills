# 10-llmops-gateways

Self-hosted LLM gateways, observability, cost and releases.

Available (each with eval cases and a tested standard-library script):
- [llm-gateway-setup](llm-gateway-setup/SKILL.md): Self-hosted LiteLLM proxy: aliases, fallbacks, virtual keys; config linter + smoke test.
- [llm-observability-tracing](llm-observability-tracing/SKILL.md): OTel GenAI tracing to Langfuse/Phoenix/Jaeger; span linter for schema gaps and leaks.
- [cost-and-token-budgeting](cost-and-token-budgeting/SKILL.md): Cost report from usage or spans with your price table, budgets and month-end projection.

Related: [llm-security-gateway](../11-ai-security/llm-security-gateway/SKILL.md) adds PII redaction and
security policy on the same LiteLLM gateway.

Claude Code: `/plugin install aiforge-llmops-gateways --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
