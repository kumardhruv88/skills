# 04 — What Frontier Labs and Universities Are Doing in AI Security

> Snapshot: **2026-12-18**. This document turns the security research of frontier labs (Anthropic,
> Google DeepMind, OpenAI, Meta) and academia (MIT, Stanford, ETH Zurich and others) into **engineering
> patterns our skills can teach**. Items marked *(verify)* came from secondary sources only.

## 1. The big shift: from "detect the attack" to "secure by design"

The clearest research trend from 2025–2026:

> **Filters and classifiers reduce risk but are not a security boundary. Architecture is.**

Evidence:
- *The Attacker Moves Second* (2025) found that adaptive, optimisation-based attacks bypassed 12 published
  prompt-injection defences, with attack success **above 90%** for most, although most had originally reported
  near-zero attack success.
- *AgentDyn* (2026) reports that defences scoring near-perfectly on existing benchmarks "struggle
  substantially" on dynamic, open-ended tasks.
- The EchoLeak zero-click exploit against Microsoft 365 Copilot is widely cited as a real-world case where
  output filtering was not a boundary.

**Implication for our skills:** every security skill teaches *architecture first* (privilege, isolation,
data-flow control, approval), then layered detection.

## 2. Frontier-lab patterns

| Lab | Work | Pattern it teaches | Skill(s) it informs |
|---|---|---|---|
| **Google DeepMind** | **CaMeL** — *Defeating Prompt Injections by Design* (SaTML 2026) | A privileged planner writes a program from the *trusted* user query only. Untrusted data flows as values with **capabilities** (provenance tags) and can't change control flow. Solved 77% of AgentDojo tasks *with security guarantees* (vs 84% undefended). Known limits: side channels; text-only attacks with no data-flow consequence | `secure-agent-architecture`, `capability-based-tool-policies` |
| **Multi-institution (2025)** | *Design Patterns for Securing LLM Agents against Prompt Injections* (arXiv 2506.08837) | Six patterns sharing one rule: *once an agent has ingested untrusted input, it must be impossible for that input to trigger consequential actions*. Includes Action-Selector, Plan-Then-Execute, Dual LLM (privileged vs quarantined), Map-Reduce, Code-Then-Execute and Context-Minimisation | `prompt-injection-defense`, `secure-agent-architecture` |
| **Meta** | **Agents Rule of Two** (Oct 2025) | An agent should hold **at most two** of: (A) processes untrusted input, (B) accesses sensitive data/systems, (C) changes state or communicates externally. If all three are needed, add human approval. A supplement to least privilege, not a substitute | `agent-threat-model`, `excessive-agency-review` |
| **Meta** | PurpleLlama: Llama Guard, Prompt Guard, LlamaFirewall, CyberSecEval | Open classifiers + an agent firewall + security benchmarks for LLMs | `guardrails-pipeline`, `security-evals-in-ci` |
| **Anthropic** | Constitutional Classifiers (2025) | Input/output classifiers trained from a natural-language constitution. In automated evals, jailbreak success fell from 86% to 4.4%. Targets universal jailbreaks and catastrophic-misuse content, **not** prompt injection specifically | `guardrails-pipeline` (as a design reference) |
| **Anthropic** | Injection robustness via training + agent permission systems | Defence in depth: model-level robustness, plus sandboxing, permission prompts and least-privilege tooling in agents | `securing-your-coding-agent` |
| **OpenAI** | *The Instruction Hierarchy* (2024) | Train models to rank instruction sources (system > developer > user > tool output) | `prompt-architecture-for-security` |
| **Simon Willison (industry analysis)** | **Lethal Trifecta**: private data + untrusted content + external communication = exfiltration | A simple test teams can apply in design review | `agent-threat-model` |
| **Research on probes** | *Scaling Laws for Safety Probes*; activation-probe detection | Activation probes can catch encoded harmful content that text classifiers miss | Watch-list only (advanced) |

## 3. Academic security research

| Institution | Work | What we use it for |
|---|---|---|
| **ETH Zurich (SPY Lab)** | **AgentDojo**: 97 tasks and 629 security test cases (email, banking, travel, workspace). Scores utility *and* security together | Standard benchmark that our agent-security skills point to for evaluation |
| **MIT FutureTech** | **AI Risk Repository**: Dec 2026 update brings it to 127 source documents and ~3,400 catalogued risks, plus an AI Risk *Mitigation* Repository (~2,200 safeguards from 47 frameworks) | Risk-register and threat-modelling skills use it as a taxonomy reference |
| **MIT CSAIL** | Course 6.5660 (Computer Systems Security, 2026) includes CaMeL as a reading | Signals that secure-by-design agent architecture is now core systems-security curriculum |
| **Stanford HAI** | **AI Index 2026**: reported AI incidents rose to 362 (+55% YoY), and the average Foundation Model Transparency Index score fell to 40 (from 58) *(verify exact figures in the primary PDF)* | Motivation and statistics for governance and incident-response skills |
| **Stanford CRFM** | HELM family of holistic evaluations, including safety | Evaluation methodology reference |
| **Various (2026)** | Benchmarks: **WASP** (web agents, partial attack success up to 86%), **Agent Security Bench** (16 attacks × 11 defences × 10 scenarios), **AgentDyn**, **INFUSE** (indirect injection surfaces), **Eggshell**, **LITMUS** (behavioural jailbreaks in real OS environments), **SoK: Security Benchmarking for Autonomous AI Agents** | Our `agent-red-teaming` and `security-evals-in-ci` skills point to these instead of inventing ad-hoc tests |
| **Various (2026)** | **SkillSecurer**: detecting and patching prompt-injection vulnerabilities *in agent skills* | Directly informs our own `skill-security-review` meta-skill and CI scanner |
| **Various (2026)** | *Security of Deep Research Agents*; audio-LLM agent security surveys | Inputs for research-agent and voice-agent security skills |

## 4. Patterns we will encode as skills

1. **Trust-boundary mapping.** Label every input source as trusted or untrusted before writing agent code.
2. **Rule of Two / Lethal Trifecta check.** A design-review gate for every agent and MCP integration.
3. **Choose a secure agent pattern.** Action-Selector → Plan-Then-Execute → Dual LLM → CaMeL-style
   capabilities, picked by task needs.
4. **Least privilege for tools.** Scoped tokens, per-tool allowlists, read-only defaults, approval for
   irreversible actions.
5. **Containment.** Sandboxed execution, egress allowlists, secret injection (never secrets in context).
6. **Layered detection.** Gateway → input classifiers → dialogue/tool rails → output validation.
   Always labelled *probabilistic*.
7. **Adaptive evaluation.** Test with adaptive and automated attackers (PyRIT, garak, promptfoo, AgentDojo-style
   suites), not just static jailbreak lists, and report utility alongside security.
8. **Supply-chain integrity.** For models, adapters, datasets, MCP servers and skills: scan, pin, hash, sign
   and keep a BOM.
9. **Incident readiness.** Logging that keeps enough provenance to reconstruct what the agent saw and did.

## 5. Watch-list (re-verify each release)

- OWASP Agentic and MCP Top 10 revisions.
- New CaMeL-style implementations and open-source capability-tracking runtimes.
- Classifier robustness results (e.g. *Trojan-Speak* bypasses of constitutional classifiers via adversarial
  fine-tuning).
- Audio and multimodal prompt-injection benchmarks (see [05-voice-agents-landscape.md](05-voice-agents-landscape.md)).

## Sources

- CaMeL — https://css.csail.mit.edu/6.5660/2026/readings/camel.pdf ,
  https://www.computer.org/csdl/proceedings-article/satml/2026/785900a587/2jZks3ksGT6 ,
  Operationalizing CaMeL https://arxiv.org/pdf/2505.22852
- Design Patterns paper — https://arxiv.org/abs/2506.08837 ,
  https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/ ,
  code samples https://github.com/ReversecLabs/design-patterns-for-securing-llm-agents-code-samples
- Meta Agents Rule of Two — https://ai.meta.com/blog/practical-ai-agent-security/ ,
  https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/ ,
  critique https://kenhuangus.substack.com/p/the-rule-of-two-vs-reality-why-metas
- Lethal trifecta / blast radius — https://www.sophos.com/en-us/blog/inside-the-lethal-trifecta-blast-radius-reduction-in-ai-agent-deployments
- Classifier limits — https://arxiv.org/pdf/2603.29038 , https://arxiv.org/pdf/2610.30678 ,
  https://frenchydigital.com/blog/prompt-injection-owasp-llm-top-10-2026 ,
  https://github.com/liatrio-labs/claude-code-gauntlet/blob/main/docs/research/artifacts/05-prompt-injection-vulnerabilities.md
- Benchmarks — AgentDyn https://arxiv.org/pdf/2602.03117v1 , INFUSE https://arxiv.org/pdf/2610.20776 ,
  SkillSecurer https://arxiv.org/pdf/2609.14079 , SoK https://arxiv.org/pdf/2612.06948 ,
  Eggshell https://arxiv.org/pdf/2612.09713 , LITMUS https://arxiv.org/pdf/2605.10779 ,
  Agent swarms https://arxiv.org/pdf/2611.11861 , Deep research agents https://arxiv.org/pdf/2611.20045
- MIT AI Risk Repository — https://airisk.mit.edu/ , https://futuretech.mit.edu/publication/the-ai-risk-repository ,
  https://www.globenewswire.com/news-release/2026/11/12/3401754/0/en/mit-researchers-create-roadmap-to-help-organizations-mitigate-ai-risks.html
- Stanford AI Index 2026 — https://hai.stanford.edu/assets/files/ai_index_report_2026.pdf
