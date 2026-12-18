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
- [indirect-injection-defense](indirect-injection-defense/SKILL.md): untrusted-content sanitiser and quarantine pattern.
- [human-approval-gates](human-approval-gates/SKILL.md): approval policy engine with taint tracking.
- [agent-monitoring-and-kill-switch](agent-monitoring-and-kill-switch/SKILL.md): runtime guard and incident runbook.
- [multi-agent-trust-boundaries](multi-agent-trust-boundaries/SKILL.md): signed inter-agent envelopes.
- [hallucinated-dependency-check](hallucinated-dependency-check/SKILL.md): slopsquatting defence for pip/npm.
- [agent-sandboxing](agent-sandboxing/SKILL.md): hardened container template and auditor.
- [pii-and-secret-redaction](pii-and-secret-redaction/SKILL.md): PII/secret redactor with restorable placeholders.
- [guardrails-pipeline](guardrails-pipeline/SKILL.md): layered rails with measured detection and false positives.
- [secure-agent-architecture](secure-agent-architecture/SKILL.md): Pick a design pattern that holds when the model is fooled (plan-then-execute, dual LLM, CaMeL).
- [excessive-agency-review](excessive-agency-review/SKILL.md): Review agent tools for excessive functionality, permissions and autonomy (LLM06).
- [mcp-server-hardening](mcp-server-hardening/SKILL.md): Harden MCP servers for the 2026-07-28 spec: OAuth resource metadata, audience, Origin checks.
- [securing-your-coding-agent](securing-your-coding-agent/SKILL.md): Lock down Claude Code, Codex, Gemini CLI, Cursor and Copilot.
- [llm-red-teaming](llm-red-teaming/SKILL.md): Authorised red teaming with garak, promptfoo and PyRIT.
- [security-evals-in-ci](security-evals-in-ci/SKILL.md): Security regression suite on every PR: per-category limits, zero-tolerance categories, baseline comparison.
- [unbounded-consumption-controls](unbounded-consumption-controls/SKILL.md): Admission limits against DoS, denial-of-wallet and extraction (LLM10).

Coverage against OWASP: [reports/coverage/owasp.md](../../reports/coverage/owasp.md).

Claude Code: `/plugin install aiforge-ai-security --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
