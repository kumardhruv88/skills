# 11-ai-security

Flagship: threat modelling, injection defence, agents/MCP, supply chain, red teaming.

Available (each with eval cases; most are tested against a `fixtures/vuln-*` app):
- [ai-threat-modeling](ai-threat-modeling/SKILL.md): full threat model with OWASP/ATLAS mapping and template.
- [agent-threat-model](agent-threat-model/SKILL.md): Rule of Two checker and secure agent patterns.
- [prompt-injection-defense](prompt-injection-defense/SKILL.md): layered direct and indirect injection defence.
- [output-handling-hardening](output-handling-hardening/SKILL.md): every sink for model output, made safe.
- [llm-security-gateway](llm-security-gateway/SKILL.md): free LiteLLM + Presidio + Ollama gateway and auditor.
- [mcp-server-security-audit](mcp-server-security-audit/SKILL.md): tool poisoning scanner and rug-pull lockfile.
- [model-file-scanning](model-file-scanning/SKILL.md): offline pickle scanner and safe model loading.

Coverage against OWASP: [reports/coverage/owasp.md](../../reports/coverage/owasp.md).

Planned skills and priorities: see [docs/CATALOG.md](../../docs/CATALOG.md).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
