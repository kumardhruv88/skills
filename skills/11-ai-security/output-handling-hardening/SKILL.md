---
name: output-handling-hardening
description: Treat LLM output as untrusted input to every downstream sink - escape and sanitise HTML/Markdown, block data-exfiltrating image and link URLs, parameterise SQL, never pass model text to a shell or eval, validate JSON/tool arguments against schemas, and sandbox generated code. Use when model output is rendered in a browser, turned into SQL/queries, run as code or commands, used as tool arguments or file paths, or passed to another system; or when the user asks about XSS, SQL injection or RCE through an LLM.
license: MIT
compatibility: Stack-agnostic. Examples use Python stdlib (html, sqlite3, urllib.parse, json) and DOMPurify (Apache-2.0/MPL-2.0) for browsers. All free.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,output-handling,xss,sql-injection,llm,rag,agents
  owasp-llm: LLM05,LLM02
  owasp-agentic: ASI05
  atlas: AML.T0024
  verified: "2026-12-18"
  version: "0.1.0"
---

# Output Handling Hardening

The model's output is **attacker-influenced data**: anyone who can put text in front of the model (users,
documents, web pages) can shape what comes out. Every classic injection bug comes back when that text reaches
a sink unescaped. Apply the same rules you apply to form input, at every sink.

## When to use
- Model text is rendered as HTML or Markdown (chat UIs, emails, reports).
- Model output becomes SQL, a search query, a shell command, a file path, a URL to fetch, code to run, or
  arguments to a tool/API.
- Reviewing code for XSS/SQLi/RCE in an LLM feature (OWASP LLM05).

## When not to use
- Stopping the model from being manipulated in the first place: [prompt-injection-defense](../prompt-injection-defense/SKILL.md).
- Which tools an agent may call: [agent-threat-model](../agent-threat-model/SKILL.md).

## Procedure
1. **Inventory sinks.** Grep for where model output goes: `innerHTML`, `dangerouslySetInnerHTML`, `v-html`,
   Markdown renderers, `execute(`/f-string SQL, `subprocess`/`os.system`/`eval`/`exec`, `open(` with a
   model-chosen path, `fetch`/`requests` with a model-chosen URL, template engines with autoescape off.
2. **HTML/Markdown:** escape by default. If you render Markdown, sanitise the resulting HTML with an allowlist
   sanitiser (DOMPurify in the browser, `nh3`/bleach-style allowlists on servers), disallow raw HTML in the
   Markdown, and add a Content-Security-Policy.
3. **Block exfiltration via URLs.** Markdown images load automatically, so data in the URL leaks with zero
   clicks. Allow images only from hosts you control; allow links only with `https:` (no `javascript:`,
   `data:`), add `rel="noopener noreferrer nofollow"`, and consider showing the destination before navigation.
4. **SQL and queries:** never interpolate model text. Use parameters for values; if the model must pick
   columns/tables/operators, map its choice through an allowlist. If the model writes whole queries, run them
   as a **read-only** DB role on a limited view with row limits and timeouts.
5. **Commands and code:** never pass model text to a shell. Build argument lists from an allowlist of commands
   and validated arguments (`subprocess.run([...], shell=False)`). Generated code runs only in a sandbox:
   container/VM, no network by default, no secrets in env, CPU/memory/time limits, throwaway filesystem.
6. **Structured output:** parse JSON strictly and validate against a schema (types, enums, lengths, ranges).
   Reject, don't "repair", output that fails validation for security-relevant fields.
7. **Paths and URLs:** resolve paths and check they stay inside an allowed root; for model-chosen URLs, allow
   only listed hosts and block private/loopback/link-local ranges (SSRF).
8. **Test each sink** with payloads from [references/sink-cheatsheet.md](references/sink-cheatsheet.md).
   `fixtures/vuln-output/` is a runnable example: `python fixtures/vuln-output/check.py`.

## Verification
- Every sink found in step 1 has an escaping/parameterisation/allowlist control and a test.
- `<script>`, `onerror=`, `javascript:` and off-allowlist image URLs in model output do not render as active
  HTML (unit tests).
- Injection strings return no extra rows and do not raise SQL errors (they are data).
- Legitimate output still renders (over-blocking is a bug too).

## Common mistakes
- Sanitising the model **input** and assuming the output is therefore safe.
- Escaping before Markdown conversion, then letting the converter emit raw HTML anyway (or the reverse:
  converting, then trusting the result).
- Allowing "any https image" in Markdown: attacker-controlled https hosts are the exfil channel.
- Running generated code "in a subprocess" on the app server and calling it sandboxed.

## Security notes
Test payloads in the reference are for your own systems. Use `.example` domains for exfil targets. Sandboxed
execution of generated code must also be denied network access and secrets, or it becomes the exfil channel.

## References
- [references/sink-cheatsheet.md](references/sink-cheatsheet.md): per-sink controls and test payloads.
- OWASP LLM05:2025 Improper Output Handling; OWASP XSS and SQL Injection Prevention Cheat Sheets;
  research on Markdown-image exfiltration in LLM chat apps (e.g. J. Rehberger, embracethered.com).
