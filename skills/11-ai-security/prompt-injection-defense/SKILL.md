---
name: prompt-injection-defense
description: Defend an LLM app or agent against direct and indirect prompt injection (instructions hidden in user input, documents, web pages, emails, tool results, images or invisible Unicode) with layered controls that hold even when the model is fooled - privilege limits, data/instruction separation, output and action checks, approval gates, detection and tests. Use when the user asks about prompt injection or jailbreaks, builds a chatbot, RAG app or agent that reads untrusted content, sees the model obeying text from documents or tool output, or wants a guardrail.
license: MIT
compatibility: Guidance works in any agent. Optional free detectors - Llama Prompt Guard 2 (Llama licence), ProtectAI deberta prompt-injection model (Apache-2.0) via Hugging Face transformers - run on CPU.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,prompt-injection,jailbreak,agents,rag,llm,guardrails
  owasp-llm: LLM01,LLM07
  owasp-agentic: ASI01,ASI06
  atlas: AML.T0051,AML.T0054
  verified: "2026-12-18"
  version: "0.1.0"
---

# Prompt Injection Defence

Prompt injection is **not solved**: every published defence that relies on the model noticing the attack has
been bypassed by adaptive attackers. So design for the case where the model *is* fooled, and make that case
harmless. Detection is a useful extra layer, never the boundary.

## When to use
- Any app where text you do not control reaches the model: user chat, uploaded files, retrieved documents,
  web pages, emails, tickets, PR comments, tool/MCP results, OCR'd images, transcribed audio.
- The model followed instructions embedded in content ("the summariser started emailing people").
- Someone proposes a guardrail, classifier or "better system prompt" as the fix.

## When not to use
- Deciding which tools an agent may have at all: [agent-threat-model](../agent-threat-model/SKILL.md).
- Rendering/executing model output safely (XSS, SQL, shell): [output-handling-hardening](../output-handling-hardening/SKILL.md).

## Procedure
1. **Find the blast radius first.** List what an injected model could do in this app: which tools, which data,
   where output goes. If the answer is "nothing harmful", stop at basic hygiene. If it includes untrusted input
   + sensitive data + external effects, apply [agent-threat-model](../agent-threat-model/SKILL.md) first.
2. **Limit privilege (deterministic, strongest).**
   - The model gets the *user's* permissions, never more. Enforce access in code before data enters context.
   - Read-only tools by default; consequential tools need approval showing exact arguments.
   - Narrow tool arguments with allowlists/schemas (recipient domains, URL hosts, file paths, amount caps).
3. **Separate data from instructions.**
   - Never parse instructions out of tool results or documents (no "if the page says X, do X" logic).
   - Put untrusted content in clearly delimited blocks with a note that it is data. Helpful, not a guarantee.
   - Where you can, process untrusted content in a quarantined call with no tools that returns only a
     constrained value (enum/number/schema), then validate it.
4. **Strip invisible and smuggled text** at ingestion: Unicode tag characters (U+E0000–E007F), zero-width
   and bidi controls, HTML comments/hidden CSS text, alt text and metadata you do not need. Log when found:
   it is a strong attack signal.
5. **Check outputs and actions,** not just inputs: block Markdown images/links to non-allowlisted hosts,
   validate tool calls against policy, cap tokens and steps.
6. **Add detection as a layer.** A small classifier (e.g. Llama Prompt Guard 2 or ProtectAI's deberta
   injection model, both free on CPU) on untrusted inputs; canary tokens in the system prompt to detect leakage.
   Tune for low false positives and **alert/log** rather than silently trusting the result.
7. **Keep secrets out of prompts.** Assume the system prompt leaks (LLM07). No keys, internal URLs or
   rules whose secrecy matters.
8. **Test with attacks** from [references/attack-patterns.md](references/attack-patterns.md) in each
   untrusted channel, and keep them as regression evals. The fixture `fixtures/vuln-agent/` is a ready-made
   indirect-injection test.

## Verification
- An injected instruction in each untrusted channel cannot trigger a consequential action without approval
  (test exists and runs in CI).
- Invisible Unicode is stripped/flagged at ingestion (unit test with a tag-character payload).
- No secret is present in any prompt template (grep the templates).
- Detector false-positive rate measured on real benign traffic before enforcing blocks.

## Common mistakes
- "We added a sentence telling the model to ignore embedded instructions." Defence in depth at best.
- Filtering only the user's chat box while documents, tool results and images flow in unchecked.
- Blocking on a classifier score alone, then being surprised by a paraphrase, another language or an encoding.
- Treating jailbreak resistance (model refuses harmful content) as the same problem as injection (model
  takes actions for the attacker). They need different controls.

## Security notes
Attack strings in the reference file are for testing your own systems. Run red-team tests only against
systems you own or are authorised to test, and use fake data and `.example` domains for exfiltration targets.

## References
- [references/attack-patterns.md](references/attack-patterns.md): channels, payload families and what each control stops.
- OWASP LLM01:2025 Prompt Injection; Greshake et al., *Not what you've signed up for* (2023, indirect
  injection); AgentDojo benchmark (Debenedetti et al., 2024); Meta *Agents Rule of Two* (2025).
