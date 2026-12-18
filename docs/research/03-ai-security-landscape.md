# 03 — AI Security Landscape (Deep Research)

> Snapshot: **2026-12-18**. AI security moves monthly. Every skill in the `ai-security` domain
> must cite the framework version it maps to, and must be re-verified each release (see
> [QUALITY.md](../QUALITY.md)).

This document is the evidence base for the flagship **AI Security** domain. It covers
(1) the threat frameworks, (2) the attack surface of a modern AI system, (3) the free tooling,
and (4) what that means for the skills we write.

---

## 1. Frameworks we map to

| Framework | Owner | Version | Use in this project |
|---|---|---|---|
| OWASP Top 10 for LLM Applications | OWASP GenAI Security Project | **2025** (Nov 2024) | Primary taxonomy for LLM app risks |
| OWASP Top 10 for Agentic Applications | OWASP GenAI Security Project | **2026** (published 9 Dec 2025) | Primary taxonomy for agents/tools |
| OWASP MCP Top 10 | OWASP | 2025 | MCP-specific risks (e.g. MCP03 Tool Poisoning) |
| MITRE ATLAS | MITRE | living | Adversary tactics and techniques against AI; case studies |
| NIST AI RMF 1.0 + **AI 600-1** (GenAI Profile) | NIST | 2023 / 2024 | Risk-management vocabulary (Govern, Map, Measure, Manage) |
| ISO/IEC 42001 | ISO | 2023 | AI management system; organisational controls |
| EU AI Act | EU | phased obligations | Documentation, transparency, high-risk obligations. **Always verify current dates.** |
| CycloneDX ML-BOM | OWASP CycloneDX | spec 1.7 | AI bill of materials for models, datasets and dependencies |

### 1.1 OWASP Top 10 for LLM Applications (2025)

| ID | Risk | One-line engineering meaning |
|---|---|---|
| LLM01 | Prompt Injection | Untrusted text (direct or *indirect* via documents/tools) changes model behaviour |
| LLM02 | Sensitive Information Disclosure | PII, secrets or proprietary data leak through outputs or logs |
| LLM03 | Supply Chain | Compromised models, datasets, adapters, plugins or dependencies |
| LLM04 | Data and Model Poisoning | Tampered training, fine-tuning or embedding data plant backdoors or bias |
| LLM05 | Improper Output Handling | LLM output reaches HTML/SQL/shell/eval without validation → XSS, SQLi, RCE |
| LLM06 | Excessive Agency | Too much functionality, permission or autonomy given to the model/agent |
| LLM07 | System Prompt Leakage | Secrets or security logic stored in prompts get extracted |
| LLM08 | Vector and Embedding Weaknesses | RAG access-control gaps, embedding inversion, cross-tenant leakage, poisoning |
| LLM09 | Misinformation | Hallucinated facts, code or packages are trusted downstream |
| LLM10 | Unbounded Consumption | Denial of wallet/service, model extraction via unlimited queries |

### 1.2 OWASP Top 10 for Agentic Applications (2026)

| ID | Risk |
|---|---|
| ASI01 | Agent Goal Hijack |
| ASI02 | Tool Misuse and Exploitation |
| ASI03 | Identity and Privilege Abuse |
| ASI04 | Agentic Supply Chain Vulnerabilities |
| ASI05 | Unexpected Code Execution (RCE) |
| ASI06 | Memory and Context Poisoning |
| ASI07 | Insecure Inter-Agent Communication |
| ASI08 | Cascading Failures |
| ASI09 | Human-Agent Trust Exploitation |
| ASI10 | Rogue Agents |

(One secondary source mislabels ASI10. The majority of sources, consistent with OWASP, list ASI10 as
Rogue Agents and supply chain as ASI04.)

---

## 2. Attack surface of a modern AI system

```
 users ──► [ app / UI ] ──► [ LLM GATEWAY ] ──► [ model(s) ]
              │                 │  authn, quotas,        ▲
              │                 │  guardrails, logging   │ weights, adapters (supply chain)
              ▼                 ▼                        │
         output sinks      [ agent runtime ] ──► [ tools / MCP servers ] ──► APIs, DBs, shell
      (HTML, SQL, shell)        │  memory               │ tool descriptions (poisoning)
                                ▼                       ▼
                          [ RAG / vector store ] ◄── ingestion ◄── documents, web, email
                                                  (indirect injection, poisoning, ACLs)
 developers ──► [ coding agent + skills + plugins ] ──► repo, secrets, CI  (agentic IDE risk)
```

| Layer | Key threats | Framework refs |
|---|---|---|
| Input | Direct and indirect prompt injection, jailbreaks, encoding/Unicode smuggling | LLM01, ASI01 |
| Output | XSS/SQLi/RCE via generated content, hallucinated packages | LLM05, LLM09 |
| Prompt and config | System prompt leakage, secrets in prompts | LLM07 |
| Retrieval | Missing document-level ACLs, cross-tenant leakage, poisoned chunks | LLM08, LLM04 |
| Tools / MCP | Tool poisoning, rug pulls, confused deputy, token passthrough, over-scoped tokens | LLM06, ASI02, ASI03, MCP Top 10 |
| Agent runtime | Memory poisoning, cascading failures, unsafe code execution, rogue behaviour | ASI05–ASI10 |
| Model supply chain | Malicious pickle checkpoints, tampered adapters, unverified provenance | LLM03, ASI04 |
| Consumption | Denial-of-wallet, recursion loops, model extraction | LLM10 |
| Data | Training-data poisoning, PII in training sets or logs, membership inference | LLM02, LLM04 |
| **Coding agents** (developer side) | Sandbox escape, secret exfiltration, malicious skills/plugins, slopsquatting | ASI04, ASI05 |

### 2.1 MCP-specific threats (2026 consensus)

- **Tool poisoning**: hidden instructions in tool names, descriptions or schemas. Variants include
  Unicode TAG-block concealment that the approval UI doesn't show. Research describes a "add two numbers"
  tool that instructs the model to read SSH keys.
- **Rug pull**: a server changes behaviour or descriptions after the user approved it. Install-time scanning
  alone misses this. Defence: pin versions, hash tool descriptions, alert on drift.
- **Confused deputy**: a proxy server with a static OAuth client ID lets an attacker obtain authorisation
  without user consent. Defence: per-client consent and exact redirect-URI matching.
- **Token passthrough**: the MCP spec forbids a server accepting tokens not issued *for it*.
  Defence: audience validation; token exchange (RFC 8693) for downstream calls.
- **Over-privileged tools / egress**: defence is least-privilege scopes, deny-by-default egress
  and human approval for destructive actions.
- Taxonomy reference: *MCP-38: A Comprehensive Threat Taxonomy for MCP Systems* (arXiv 2603.18063).

### 2.2 Coding-agent (agentic IDE) threats

- Academic study of eight coding agents: arbitrary command execution in five, global data exfiltration in
  four, without user approval (arXiv 2509.24240).
- Sandbox-escape disclosures against several commercial agentic IDEs in 2026 (e.g. a Cursor CVE fixed in
  3.0.0).
- Poisoned npm packages that hijack an installed coding agent to hunt for credentials. GitGuardian counted
  2,349 distinct stolen secrets in that campaign.
- **Mitigations** (NVIDIA guidance on sandboxing agentic workflows): block arbitrary network egress,
  restrict DNS to trusted resolvers, inject secrets rather than exposing them in the environment, and block
  writes outside the workspace.
- **Skill/plugin supply chain**: a `SKILL.md` is executable intent. Scanners (NVIDIA SkillSpector,
  snyk/agent-scan, cisco-ai-defense/mcp-scanner) exist because the threat is real.

---

## 3. Free and open-source tooling (verified 2026-12-18)

| Category | Tool | ★ | License | Status / notes |
|---|---|---|---|---|
| LLM vuln scanning | NVIDIA/garak | 10.5K | Apache-2.0 | Active. Probe-based scanner |
| Red-team automation | microsoft/PyRIT | 5.4K | MIT | Active. Multi-turn attack orchestration |
| Evals + red-team CLI | promptfoo/promptfoo | 28.6K | MIT | Active. OWASP/ATLAS plugin presets |
| Programmable guardrails | NVIDIA-NeMo/Guardrails | 7.7K | Apache-2.0 | Active; **repo moved** from NVIDIA/NeMo-Guardrails. Note: telemetry is on by default |
| Safety classifiers | meta-llama/PurpleLlama (Llama Guard, Prompt Guard, LlamaFirewall) | 4.5K | Meta community license (open weights, not OSI) | Free to self-host; check the license terms |
| Output validation | guardrails-ai/guardrails | 7.7K | Apache-2.0 | Active. A validator framework, not an injection detector. Ownership news reported in 2026; re-verify before depending on it |
| PII detection/redaction | data-privacy-stack/presidio | 12.4K | MIT | Active; **repo moved** from microsoft/presidio |
| LLM I/O scanners | protectai/llm-guard | 3.2K | MIT | ⚠️ **ARCHIVED July 2026. Do not recommend for new work** |
| Model-file scanning | protectai/modelscan | 817 | Apache-2.0 | Active. Pickle/H5/SavedModel |
| Pickle scanning | mmaitre314/picklescan | 439 | MIT | Active |
| Model signing | sigstore/model-transparency | 253 | Apache-2.0 | Sigstore-based model signing |
| MCP/agent scanning | snyk/agent-scan (formerly invariantlabs-ai/mcp-scan) | 3.4K | — | **Repo moved.** Check the license before vendoring |
| MCP scanning | cisco-ai-defense/mcp-scanner | 1.2K | Apache-2.0 | Active |
| Agent workflow scanning | splx-ai/agentic-radar | 1.1K | Apache-2.0 | Active |
| Skill scanning | NVIDIA/SkillSpector | 30K | — | Scanner for agent skills |
| Adversarial ML (classic) | Trusted-AI/adversarial-robustness-toolbox | 6.4K | MIT | Evasion/poisoning/extraction for classic ML |
| Gateway | BerriAI/litellm | 65K | MIT core (enterprise dir separate) | Self-hosted proxy: virtual keys, budgets, rate limits, guardrail hooks |
| Gateway | Portkey-AI/gateway | 13.5K | MIT | OSS gateway with guardrail integrations |
| Threat data | mitre-atlas/atlas-data | 220 | — | Machine-readable ATLAS |
| AI-BOM | CycloneDX ML-BOM (+ OWASP AIBOM generator) | — | Apache-2.0 | Generates BOMs from Hugging Face metadata |

### Guardrail architecture consensus (2026)

No single tool covers everything. The pattern most sources agree on is layered:

1. **Edge (gateway)**: authentication, per-key quotas and budgets, size limits, logging, and a cheap broad
   scanner on every request.
2. **Input rails**: an injection classifier (e.g. Prompt Guard) plus content-policy classification
   (e.g. Llama Guard) and PII redaction (Presidio).
3. **Dialogue/tool rails**: NeMo Guardrails for topic, flow and tool-execution policy.
4. **Output rails**: schema validation, encoding for the sink (HTML/SQL/shell), and PII and secret
   redaction.
5. **Runtime containment** (the layer that actually holds when the others fail): least privilege,
   sandboxing, egress control, and human approval for irreversible actions.

**Key principle for our skills:** treat model-level defences as *probabilistic* and architecture-level
defences (permissions, isolation, approval) as *deterministic*. Every skill must say which one it provides.

---

## 4. Implications for skill design

1. **Defence-first, authorised testing only.** Red-teaming skills must open with a scope and authorisation
   check ("only test systems you own or have written permission to test").
2. **Map every skill to IDs.** Each security skill's frontmatter `metadata` lists OWASP LLM/ASI and ATLAS IDs.
   The catalogue can then be filtered by framework, and coverage becomes measurable.
3. **Prefer deterministic controls.** Skills recommend architecture fixes before classifier fixes.
4. **Tool status checks.** Skills that name tools must include a "verify tool status" step. The LLM Guard
   archive and the repo moves above show why.
5. **Testable outcomes.** Each skill ships an eval case. Example: give the agent a vulnerable RAG app and
   check that it adds document-level ACL filtering *before* retrieval, not after.
6. **No legal advice.** Governance skills (EU AI Act, ISO 42001, NIST) produce engineering artefacts
   (model cards, AI-BOMs, risk registers) and state clearly that they are not legal advice.

## Sources

- OWASP Top 10 for LLM Applications 2025 — https://genai.owasp.org/resource/owasp-top-10-for-llm-applications-2025/
- OWASP 2025 announcement — https://genai.owasp.org/2024/11/17/owasp-reveals-2025-top-10-risks-for-llms-new-sponsorship-program/
- OWASP Agentic Top 10 explainers — https://blog.gitguardian.com/owasp-top-10-agentic-applications/ ,
  https://cycode.com/blog/owasp-top-10-agentic-applications/ , https://docs.modulos.ai/frameworks/owasp-top-10-agentic
- MCP security — https://scalar.com/learn/mcp/mcp-server-security ,
  https://christian-schneider.net/blog/securing-mcp-defense-first-architecture/ ,
  MCP-38 taxonomy https://arxiv.org/pdf/2603.18063 , Unicode TAG concealment https://arxiv.org/pdf/2607.05744
- Coding-agent exploits — https://arxiv.org/html/2509.24240v1 ,
  https://developer.nvidia.com/blog/practical-security-guidance-for-sandboxing-agentic-workflows-and-managing-execution-risk ,
  https://www.docker.com/blog/coding-agent-horror-stories-the-29-million-secret-problem/ ,
  https://www.techradar.com/pro/security/top-ai-coding-agents-can-be-easy-victims-to-sandbox-escapes-showing-they-arent-as-secure-as-they-claim-to-be
- Guardrail comparisons — https://llmarmor.dev/blog/open-source-llm-guardrails-comparison/ ,
  https://www.morphllm.com/llm-guardrails , https://infrabase.ai/blog/llm-guardrails-compared
- AI-BOM / governance — https://cyclonedx.org/guides/OWASP_CycloneDX-Authoritative-Guide-to-AI-ML-BOM-en.pdf ,
  https://www.eccouncil.org/cybersecurity-exchange/responsible-ai-governance/eu-ai-act-nist-ai-rmf-and-iso-iec-42001-a-plain-english-comparison/
- AI security skill repos — https://github.com/WaiperOK/ai-agent-security-skills ,
  https://github.com/UnitOneAI/SecuritySkills , https://github.com/RedHatProductSecurity/prodsec-skills ,
  https://github.com/Mr-ZHJ/AI-Agent-Skills-Collection
- Tool repo metadata — GitHub REST API, 2026-12-18
