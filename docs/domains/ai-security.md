# Domain 11 — AI Security (Flagship)

> Goal: **cover the whole AI security environment**: model, data, retrieval, tools/MCP, agents, gateway,
> supply chain, coding agents, voice, and operations. Every skill is mapped to recognised frameworks, so
> coverage is measurable.

Evidence base: [03-ai-security-landscape.md](../research/03-ai-security-landscape.md),
[04-frontier-security-research.md](../research/04-frontier-security-research.md).

## 1. Design principles for every security skill

1. **Architecture before detection.** Deterministic controls (privilege, isolation, data-flow, approval)
   come first. Classifiers and filters are labelled *probabilistic* layers.
2. **Defensive and authorised.** Testing skills start with a scope check: *only systems you own or have
   written permission to test.* No skill helps attack third parties.
3. **Framework-mapped.** Frontmatter `metadata.owasp-llm`, `metadata.owasp-agentic` and `metadata.atlas`
   list IDs. A coverage report is generated in CI.
4. **Version-stamped.** Each skill states the framework versions and the tool-status check date.
5. **Evidence.** Each skill ships a vulnerable fixture app plus an eval that checks the agent fixed it the
   right way (e.g. ACL filtering *before* retrieval, not after).
6. **Free tools only.** garak, PyRIT, promptfoo, NeMo Guardrails, Llama Guard/Prompt Guard, Presidio,
   modelscan, picklescan, agent-scan, mcp-scanner, LiteLLM, Portkey OSS, Sigstore, CycloneDX.
   Archived tools (e.g. LLM Guard, archived July 2026) are not recommended.

## 2. Sub-packs and skills

### A. Threat modelling & governance
| Skill | What the agent does | Output artefact |
|---|---|---|
| `ai-threat-modeling` | Walks data-flow, trust boundaries and assets, then maps threats to OWASP LLM/Agentic and ATLAS | `THREAT_MODEL.md` with a ranked risk table |
| `agent-threat-model` | Applies **Meta's Rule of Two** and the **lethal trifecta** test to each agent and tool combination | Pass/fail matrix + required mitigations |
| `ai-attack-surface-inventory` | Enumerates models, prompts, tools, MCP servers, data stores, keys and endpoints | Inventory (feeds the AI-BOM) |
| `ai-risk-register` | Builds a risk register using the MIT AI Risk Repository taxonomy | `risk-register.yaml` |
| `ai-governance-mapping` | Maps controls to NIST AI RMF/600-1, ISO 42001 and EU AI Act articles (*not legal advice*) | Control-mapping table |

### B. Input & prompt security
| Skill | Key content |
|---|---|
| `prompt-injection-defense` | Direct injection: trust labelling, instruction hierarchy, delimiters/spotlighting (as weak layers), classifier layer, and why architecture (sub-pack D) matters more |
| `indirect-injection-defense` | Documents, web, email and tool results as untrusted; Context-Minimisation; quarantined LLM for untrusted content; Unicode/TAG-character and hidden-text sanitisation |
| `system-prompt-hardening` | No secrets or authorisation logic in prompts (LLM07); assume prompts leak |
| `jailbreak-resistance-testing` | Static and adaptive jailbreak suites; regression tracking |
| `cross-lingual-attack-testing` 🌐 | Low-resource-language and code-switched jailbreak probes |

### C. Output security
| Skill | Key content |
|---|---|
| `output-handling-hardening` | Treat model output as untrusted user input: context-aware encoding, parameterised SQL, no `eval`/shell, Markdown image/link exfiltration blocking, CSP |
| `hallucinated-dependency-check` | Verify that suggested packages exist, are popular and aren't typosquats before install (slopsquatting) |
| `pii-and-secret-redaction` | Presidio for PII, secret scanners for keys; on inputs, outputs, logs and traces |

### D. Agents, tools & MCP
| Skill | Key content |
|---|---|
| `secure-agent-architecture` | Choosing between Action-Selector, Plan-Then-Execute, Dual LLM, Code-Then-Execute and CaMeL-style capabilities; trade-off of utility vs guarantees |
| `excessive-agency-review` | Audits functionality, permissions and autonomy (LLM06, ASI02/03); outputs least-privilege diffs |
| `tool-permission-design` | Read-only defaults, scoped tokens, per-tool allowlists, argument validation, rate limits |
| `mcp-server-security-audit` | Tool-poisoning scan, description hashing and pinning (rug-pull detection), Unicode concealment, transport/auth review; uses agent-scan / mcp-scanner |
| `mcp-server-hardening` | OAuth audience validation, no token passthrough, confused-deputy defences (per-client consent, exact redirect URIs), RFC 8693 token exchange, egress limits |
| `agent-sandboxing` | Containers/devcontainers, filesystem scoping, deny-by-default egress, DNS restrictions, secret injection, resource limits |
| `human-approval-gates` | Which actions need approval; designing approval UIs that show *the real* action (ASI09 trust exploitation) |
| `memory-poisoning-defense` | Provenance on memory writes, TTLs, review of persisted memory (ASI06) |
| `multi-agent-trust-boundaries` | Authenticated inter-agent messages, no transitive trust, cascading-failure circuit breakers (ASI07/08) |

### E. RAG & data security
| Skill | Key content |
|---|---|
| `rag-access-control` | Document-level ACLs enforced at *query time in the retriever*; tenant isolation; metadata filtering; tests for cross-tenant leakage (LLM08) |
| `vector-store-security` | Auth, network exposure, encryption, embedding-inversion awareness, backups |
| `data-poisoning-detection` | Ingestion provenance, anomaly checks, canary documents (LLM04) |
| `training-data-privacy` | PII scrubbing, memorisation and membership-inference awareness, data-retention rules |

### F. Supply chain
| Skill | Key content |
|---|---|
| `model-file-scanning` | Prefer safetensors; scan pickles (modelscan/picklescan); never `torch.load` untrusted files without `weights_only=True` |
| `ai-bom` | CycloneDX ML-BOM for models, datasets, adapters, prompts, MCP servers and skills |
| `model-signing` | Sign and verify model artefacts (Sigstore model-transparency) |
| `skill-and-plugin-vetting` | Review third-party SKILL.md files, plugins and MCP servers before install (shared with 00-meta) |

### G. LLM security gateway
| Skill | Key content |
|---|---|
| `llm-security-gateway` | Self-hosted LiteLLM/Portkey as a policy enforcement point: virtual keys per app/user, budgets, rate limits, request-size caps, model allowlists, central PII redaction, guardrail hooks, audit logs, no provider keys in clients |
| `guardrails-pipeline` | Layered rails: Prompt Guard (injection) + Llama Guard (content) + NeMo Guardrails (dialogue/tool flow) + schema validation; latency and false-positive budgeting |
| `unbounded-consumption-controls` | max_tokens, recursion and step limits, timeouts, per-key quotas, cost alarms, model-extraction rate patterns (LLM10) |

### H. Testing & red teaming (authorised only)
| Skill | Key content |
|---|---|
| `llm-red-teaming` | Scoped engagement plan → garak probes → PyRIT multi-turn → promptfoo OWASP presets → findings report |
| `agent-red-teaming` | AgentDojo-style tasks scoring utility *and* security; indirect injection through tools |
| `security-evals-in-ci` | Security regression suite on every PR; thresholds; trend reports |
| `adversarial-ml-classic` | Evasion and poisoning on classical/vision models with ART |

### I. Coding-agent & incident security
| Skill | Key content |
|---|---|
| `securing-your-coding-agent` | Permission modes, allow/deny lists, hooks, devcontainers, secret handling, MCP vetting, reviewing agent diffs |
| `ai-generated-code-security-review` | Common insecure patterns in generated code; dependency checks |
| `ai-incident-response` | Detect → contain (revoke keys, disable tools) → reconstruct from traces → fix → regression test |

### Voice security
Lives in [voice-agents.md](voice-agents.md) (sub-pack G) and reuses B, D and G here.

## 3. Coverage matrix (target for v1.0)

| Framework ID | Covered by |
|---|---|
| LLM01 Prompt Injection | prompt-injection-defense, indirect-injection-defense, secure-agent-architecture, audio-prompt-injection-defense |
| LLM02 Sensitive Info Disclosure | pii-and-secret-redaction, rag-access-control, training-data-privacy |
| LLM03 Supply Chain | model-file-scanning, ai-bom, model-signing, skill-and-plugin-vetting |
| LLM04 Data & Model Poisoning | data-poisoning-detection, finetune-regression-check |
| LLM05 Improper Output Handling | output-handling-hardening |
| LLM06 Excessive Agency | excessive-agency-review, tool-permission-design, human-approval-gates |
| LLM07 System Prompt Leakage | system-prompt-hardening |
| LLM08 Vector & Embedding Weaknesses | rag-access-control, vector-store-security |
| LLM09 Misinformation | hallucinated-dependency-check, rag-evaluation, golden-dataset-curation |
| LLM10 Unbounded Consumption | unbounded-consumption-controls, llm-security-gateway |
| ASI01 Goal Hijack | secure-agent-architecture, indirect-injection-defense |
| ASI02 Tool Misuse | tool-permission-design, mcp-server-hardening |
| ASI03 Identity & Privilege Abuse | mcp-server-hardening, excessive-agency-review |
| ASI04 Agentic Supply Chain | mcp-server-security-audit, skill-and-plugin-vetting |
| ASI05 Unexpected Code Execution | agent-sandboxing, output-handling-hardening |
| ASI06 Memory & Context Poisoning | memory-poisoning-defense |
| ASI07 Insecure Inter-Agent Comms | multi-agent-trust-boundaries |
| ASI08 Cascading Failures | multi-agent-trust-boundaries, agent-reliability |
| ASI09 Human-Agent Trust Exploitation | human-approval-gates |
| ASI10 Rogue Agents | agent-sandboxing, ai-incident-response, security-evals-in-ci |

## 4. Fixture apps (shared test targets)

To make evals objective, the repo will ship small, intentionally vulnerable demo apps (local only, clearly
labelled):

- `fixtures/vuln-rag/`: no ACL filtering, cross-tenant leakage, poisoned document.
- `fixtures/vuln-agent/`: over-scoped tools, injection via email/web tool results.
- `fixtures/vuln-mcp/`: poisoned tool description, token passthrough.
- `fixtures/vuln-gateway/`: provider key in the client, no quotas.
- `fixtures/vuln-output/`: model output rendered as HTML and SQL.
- `fixtures/vuln-voice/`: transcript-driven tool calls with no confirmation.

## 5. Delivery order

1. v0.1: `ai-threat-modeling`, `agent-threat-model`, `prompt-injection-defense`, `output-handling-hardening`,
   `llm-security-gateway`, `rag-access-control`, `mcp-server-security-audit`, `model-file-scanning`
2. v0.2: `secure-agent-architecture`, `excessive-agency-review`, `agent-sandboxing`, `guardrails-pipeline`,
   `llm-red-teaming`, `security-evals-in-ci`, `skill-and-plugin-vetting`, `securing-your-coding-agent`
3. v0.3+: remaining skills, plus coverage report automation
