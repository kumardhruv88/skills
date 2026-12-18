---
name: ai-threat-modeling
description: Threat-model an LLM, RAG or agent application before building or shipping it. Maps data flows and trust boundaries, enumerates threats against OWASP LLM Top 10 2025, OWASP Agentic Top 10 2026 and MITRE ATLAS, rates them, and produces a THREAT_MODEL.md with owners and tests. Use when the user is designing or reviewing an AI feature, chatbot, copilot, RAG system or agent, asks "is this secure?", needs a security review or risk assessment of an AI system, or prepares for a launch, audit or pentest.
license: MIT
compatibility: Text-only workflow; no tools required. Works in any agent. Optional Python 3.10+ for the linked helper skills.
metadata:
  domain: 11-ai-security
  type: workflow
  tier: bronze
  hardware: cpu
  tags: security,threat-modeling,owasp,atlas,llm,agents,rag
  verified: "2026-12-18"
  version: "0.1.0"
---

# AI Threat Modelling

A threat model answers four questions (Shostack): **what are we building, what can go wrong, what are we going
to do about it, did we do a good job?** For AI systems, the new part is that **model inputs are an attack
surface**: anything the model reads (user text, documents, web pages, emails, tool results, images, audio) can
carry instructions. Treat the model as a confused deputy that holds whatever privileges you give it.

## When to use
- Designing or reviewing a chatbot, copilot, RAG app, agent, MCP server or voice agent.
- Before launch, an audit, a pentest, or connecting the model to a new tool or data source.
- When the user asks "is this safe/secure?" about an AI feature.

## When not to use
- Vetting a third-party skill or plugin: use [skill-security-review](../../00-meta/skill-security-review/SKILL.md).
- Deciding whether one specific agent design is dangerous: start with
  [agent-threat-model](../agent-threat-model/SKILL.md) (it is faster), then come back here for the full model.

## Inputs to gather first
1. Users and roles (anonymous? authenticated? multi-tenant?).
2. Every input the model sees, and who controls it (user, employees, the public internet, third parties).
3. Every **action** the system can take: tools, APIs, writes, emails, payments, code execution.
4. Sensitive data in reach: PII, secrets, other tenants' data, system prompt, proprietary docs.
5. Where model output goes: browser (HTML/Markdown), SQL, shell, other agents, humans making decisions.
6. Model hosting (API vendor, self-hosted, open weights from a hub) and how models/skills/tools are sourced.

## Procedure
1. **Draw the data flow.** Copy [assets/THREAT_MODEL.md](assets/THREAT_MODEL.md). List components, data
   stores and flows; mark **trust boundaries** wherever data crosses from a less-trusted to a more-trusted zone.
   Mark every point where untrusted text enters the model's context.
2. **Classify the system** with the lethal-trifecta test: does one model context combine (a) untrusted input,
   (b) access to sensitive data, (c) a way to communicate externally or change state? If yes, flag it as
   **critical** before going further: no prompt or filter fixes this; only architecture does.
3. **Enumerate threats per component** with the checklist in
   [references/threat-catalog.md](references/threat-catalog.md). Walk through OWASP LLM01–LLM10, then the
   agentic ASI01–ASI10 if the system has tools, memory or multiple agents. Use STRIDE for the non-AI parts.
4. **Write each threat as a scenario**, not a category: *"An attacker emails a support inbox; the triage agent
   reads the email and, following hidden instructions, forwards the last 20 tickets to an external address."*
   Map it to IDs (e.g. LLM01, ASI01, AML.T0051).
5. **Rate** likelihood × impact (1–3 each). Impact is set by **what the model can do**, not by what it
   usually does. Anything with external send + sensitive data + untrusted input starts at high.
6. **Choose controls, strongest first:** remove the capability → constrain the architecture (privilege
   separation, plan-then-execute, dual LLM / CaMeL-style) → deterministic checks (ACLs, allowlists, schemas,
   parameterised sinks, approval gates) → detection (classifiers, guardrails, monitoring) → documentation.
   Detection-only mitigations are never sufficient on their own for high-impact threats.
7. **Give every threat an owner, a status and a test** (eval case, unit test or red-team prompt) so the
   model stays true over time. Link tests to the IDs.
8. **Record residual risk** and the assumptions you made. Revisit when a tool, data source or model changes.

## Verification
- Every untrusted input in the data flow has at least one threat listed against it.
- Every tool or external action appears in the threat table with an approval/permission decision.
- Each high threat has a non-detection control and a test that would fail if the control were removed.
- The lethal-trifecta answer is written down explicitly (yes/no, and where).
- Someone who did not write the model can read it and find the top three risks in under five minutes.

## Common mistakes
- Treating the system prompt as a security boundary. It is not; assume it leaks (LLM07).
- Rating risk by "the model would never do that". Models follow injected instructions often enough to matter.
- Forgetting **output** threats: model text rendered as HTML/Markdown, run as SQL/shell, or fed to another agent.
- Forgetting cost: unbounded tokens, loops and retries are a denial-of-wallet threat (LLM10).
- One-time exercise. Threat models rot the day a new tool is added.

## Security notes
This skill produces analysis only and runs nothing. Keep the finished threat model in the repo with access
limited like other security documents: it is a map for attackers too. Do not paste real secrets, customer data
or exploit payloads that work against production into it.

## References
- [references/threat-catalog.md](references/threat-catalog.md): per-component threat checklist with OWASP/ATLAS IDs.
- [assets/THREAT_MODEL.md](assets/THREAT_MODEL.md): template to copy.
- OWASP Top 10 for LLM Applications 2025 and Top 10 for Agentic Applications 2026 (genai.owasp.org); MITRE
  ATLAS (atlas.mitre.org); Shostack, *Threat Modeling: Designing for Security*.
