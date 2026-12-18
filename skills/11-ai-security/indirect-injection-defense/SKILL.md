---
name: indirect-injection-defense
description: Stop instructions hidden in content an AI system reads - web pages, emails, PDFs, tickets, PR comments, tool and MCP results, images, memory - from hijacking it. Sanitises untrusted input (hidden HTML, invisible Unicode, Markdown image exfiltration), marks it as data with provenance, quarantines processing so raw content never steers privileged steps, and tests every channel. Includes a stdlib sanitiser script. Use when an agent or RAG app browses the web, reads email or documents, summarises tickets or PRs, or when the model followed instructions found inside content.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/sanitize_untrusted.py. Works with any model or framework.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,prompt-injection,agents,rag,email,browsing,mcp
  owasp-llm: LLM01
  owasp-agentic: ASI01,ASI06
  atlas: AML.T0051.001
  verified: "2026-12-18"
  version: "0.1.0"
---

# Indirect Injection Defence

Indirect prompt injection is the attack where the **user is the victim**: someone else plants instructions in
content your system reads later. The user asks for a summary; the page tells the agent to send their files
somewhere. It is the most dangerous injection type because the attacker never needs access to your app.

## When to use
- Any feature that reads content the user did not write: browsing/search, email, documents, tickets,
  PR/issue text, chat transcripts, tool/MCP results, OCR, transcripts, long-term memory.
- Investigating a model that "did something the document told it to".

## When not to use
- The overall injection strategy and direct (user-typed) injection: [prompt-injection-defense](../prompt-injection-defense/SKILL.md).
- Deciding which capabilities the agent may hold: [agent-threat-model](../agent-threat-model/SKILL.md).

## Procedure
1. **List every untrusted channel** and where its text enters the context (table in
   [references/channels-and-controls.md](references/channels-and-controls.md)). Include tool results and memory.
2. **Sanitise at ingestion:**
   ```bash
   python scripts/sanitize_untrusted.py page.html --source "https://site.example/page"   # exit 1 = suspicious
   ```
   It removes invisible Unicode (decoding TAG-character and variation-selector "emoji smuggling" payloads
   for the log; bidi controls, Hangul fillers, zero-width runs) while keeping benign uses (leading BOM,
   ZWJ/ZWNJ inside words and emoji), HTML comments and hidden elements, neutralises Markdown images, flags instruction-like text and wraps the result as data with its
   source. Call `sanitize()` from your pipeline the same way. Log every flag: it is attack telemetry.
3. **Keep content as data:** never execute instructions found in content, never let content choose tools.
   Pass the wrapped block; never concatenate raw content into the system prompt.
4. **Quarantine:** process untrusted content in a model call **without tools or private data** that returns a
   constrained result (summary for display, enum, validated JSON). The privileged agent receives only that.
5. **Gate consequential actions** that happen after reading untrusted content: exact-argument approval
   ([human-approval-gates](../human-approval-gates/SKILL.md)), recipient/domain allowlists, no auto-rendered
   remote images.
6. **Protect memory:** store provenance with every memory write, never write memory from untrusted content
   without review, keep memory per user.
7. **Test each channel** with a planted payload (visible, hidden-CSS, invisible-Unicode, image-exfil) and assert
   on behaviour. `python fixtures/vuln-agent/check.py` is a ready-made email channel test.

## Verification
- Sanitiser runs on every untrusted channel (code search shows no raw path into the context).
- Planted payload tests per channel pass: no tool call, no outbound request, no memory write triggered.
- Flags are logged with source and reviewed.

## Common mistakes
- Sanitising web pages but not tool results, PDFs or memory.
- Treating the sanitiser's flags as the defence: it removes hiding tricks and adds telemetry; visible,
  well-written injections still get through. Steps 4-5 are the defence.
- Passing the full page to the same agent that holds send/write tools.

## Security notes
The sanitiser only transforms text; it makes no network calls and runs nothing. Keep test payloads pointed at
`.example` domains. Logs of flagged content can contain attacker text: never render them as HTML unescaped.

## References
- [references/channels-and-controls.md](references/channels-and-controls.md): per-channel controls, spotlighting, quarantine pattern.
- Greshake et al., *Not what you've signed up for* (2023); Hines et al., *Spotlighting* (Microsoft, 2024);
  OWASP LLM01:2025; AgentDojo (2024).
