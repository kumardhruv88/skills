---
name: excessive-agency-review
description: Review an AI agent's tools for excessive agency (OWASP LLM06:2025) - excessive functionality (tools no task needs, open-ended tools such as shell, eval, raw SQL or a generic HTTP client), excessive permissions (admin or wildcard scopes, write access where read is enough, shared service credentials) and excessive autonomy (delete, send, payment and write tools with no human approval). Includes an offline stdlib reviewer that reads an MCP tools/list result, OpenAI function tools or Anthropic tools, plus optional task and grant files, and reports findings by severity with a CI exit code. Use when adding tools or an MCP server to an agent, before shipping an agent, when auditing what an agent can do, or when the user asks whether an agent has too much access or too many tools.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/agency_review.py. Works with any agent framework that can export its tool list as JSON (MCP clients, OpenAI, Anthropic, LangChain/LangGraph via their tool schemas).
metadata:
  domain: 11-ai-security
  type: review
  tier: bronze
  hardware: cpu
  tags: security,agents,mcp,tools,least-privilege,excessive-agency,review
  owasp-llm: LLM06
  owasp-agentic: ASI02,ASI03
  verified: "2026-12-18"
  version: "0.1.0"
---

# Excessive Agency Review

An agent can only do damage through its tools. OWASP LLM06:2025 names three root causes of excessive agency:
**excessive functionality** (tools or features the job does not need), **excessive permissions** (the tool's
credential can do more than the job needs) and **excessive autonomy** (high-impact actions happen with no
human check). This skill reviews all three, tool by tool.

## When to use
- Before shipping an agent, or when adding a tool, plugin or MCP server to one.
- Auditing an existing agent: "what is the worst this agent can do if it is fooled?"
- Someone asks whether an agent has too much access, too many tools, or should ask before acting.

## When not to use
- Deciding whether a design is dangerous as a whole (untrusted input + sensitive data + external actions):
  use [agent-threat-model](../agent-threat-model/SKILL.md).
- Redesigning the agent so injected text cannot choose actions: use
  [secure-agent-architecture](../secure-agent-architecture/SKILL.md).
- Poisoned tool descriptions, rug pulls and MCP token handling: use
  [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).
- Building the approval step itself: use [human-approval-gates](../human-approval-gates/SKILL.md).

## Procedure

### 1. Export the real tool list
Review what the model actually receives, not the design doc.
- **MCP:** the `tools/list` result (`{"tools": [...]}`), for example from the MCP Inspector or your
  client's debug log. Collect every page if the server paginates.
- **OpenAI:** the `tools` array you pass to the API (`[{"type": "function", "function": {...}}]`).
- **Anthropic:** the `tools` array (`[{"name", "description", "input_schema"}]`).

### 2. Write down tasks and grants
- `tasks.json`: the jobs the agent exists for and the tools each one needs
  (`{"tasks": {"answer a customer question": ["search_tickets", "reply_to_ticket"]}}`). Be honest: if no
  task needs a tool, that is the finding.
- `grants.json`: per tool, the credential's scopes or roles (names only, never secret values), whether it
  is the user's delegated credential or a shared service identity, what access the task needs
  (`read`/`write`), and whether a human approves each call **in code**. Formats are in the script's
  docstring; examples are in [assets/](assets/).

### 3. Run the reviewer

```bash
python scripts/agency_review.py tools.json --tasks tasks.json --grants grants.json
python scripts/agency_review.py assets/tools.example.json --tasks assets/tasks.example.json \
  --grants assets/grants.example.json --json      # the bundled example: 4 high findings, exit 1
```

It flags:

| Root cause | Rule | Severity |
|---|---|---|
| Functionality | `unused-tool`: no task needs it | medium |
| Functionality | `open-ended-tool`: shell or code execution, raw SQL, generic HTTP client | high |
| Functionality | `unconstrained-arg`: free-string `path`, `url`, recipient where an enum or pattern would do | medium, high on write/send tools |
| Permissions | `broad-scope`: `*`, admin, root, owner, full-access | high |
| Permissions | `write-scope-read-tool`: write or delete scopes on a read-only job | medium |
| Permissions | `service-credential`: side-effect tool on a shared identity | low |
| Autonomy | `no-approval`: delete, send, payment (high) or other write (medium) without approval; MCP `destructiveHint`/`openWorldHint` true | high/medium |
| Hygiene | `annotation-mismatch`, `no-annotations`, `duplicate-tool-name`, unknown names in tasks or grants | medium/low |

`--fail-on high|medium|low|none` sets the CI threshold (default high). Exit codes: 0 nothing at or above the
threshold, 1 findings at or above it, 2 bad input.

### 4. Confirm by hand
The script uses names, descriptions and schemas, so it can miss a dangerous tool with a bland name and can
flag a safe one. For each tool, check what the code really does:
- What is the worst single call? What is the worst sequence of calls?
- Does the backing credential allow more than the tool exposes (a "read" tool whose token can write)?
- Do the MCP annotations match the behaviour? They are hints written by the server and are untrusted unless
  the server is. Never rely on `readOnlyHint` instead of a read-only credential.
- Does the tool act as the user (their delegated, scoped token) or as a shared service account that can
  reach every user's data?

The full checklist is in [references/review-checklist.md](references/review-checklist.md).

### 5. Fix, strongest first (OWASP LLM06 mitigations)
1. **Remove** tools no task needs.
2. **Narrow** open-ended tools into specific ones: `run_shell_command` becomes `restart_service(name: enum)`;
   raw SQL becomes parameterised queries; a generic HTTP client becomes one tool per API, or a host
   allow-list enforced in code.
3. **Constrain arguments** in the schema *and* in the tool code: enums, patterns, allow-listed directories
   and domains. Schema limits tell the model what is valid; only the code enforces it.
4. **Least privilege:** read-only scopes for read jobs, no admin or wildcard scopes, the user's own
   delegated credential instead of a shared service identity.
5. **Human approval** in code for delete, send, payment and other irreversible actions, showing exact
   arguments ([human-approval-gates](../human-approval-gates/SKILL.md)).
6. **Complete mediation:** authorization checks in the downstream system, not in the agent or its prompt.

### 6. Re-run and record
Re-run until `--fail-on high` passes, then add the command to CI so a new tool or scope cannot slip in. For
each remaining medium or low finding, write down why it is accepted.

## Verification
- `agency_review.py` exits 0 with `--fail-on high` on the shipped manifest, tasks and grants.
- Every tool in the manifest appears in `tasks.json`, and every grant matches a tool.
- For each write, send, delete or payment tool, a test shows the call does not happen without approval.
- The credential behind each read-only tool is rejected by the downstream system when it tries to write.

## Common mistakes
- Reviewing the design doc instead of the exported tool list. MCP servers add tools between releases.
- Treating MCP annotations as enforcement. A server can mark a delete tool `readOnlyHint: true`.
- "Approval" that is a sentence in the system prompt. Approval must be enforced by the code that runs tools.
- A narrow tool on top of a broad credential: the tool reads one mailbox, the token can read all of them.
- Keeping a powerful tool "for later" or "for debugging".
- Trusting `format: "uri"` or `maxLength` as a restriction. They limit shape, not destination.

## Security notes
- The script is offline and read-only: it parses JSON files and prints findings. It calls no tool or server
  and makes no network requests. Tool names and text are escaped before printing so they cannot fake
  report lines.
- Put scope and role **names** in `grants.json`, never tokens or keys; the script rejects any `credential`
  value other than `user` or `service`.
- A clean report is not proof of safety: heuristics miss tools with misleading names. Pair it with the
  manual review in step 4 and with runtime controls (approval gates, monitoring, sandboxing).

## References
- [references/review-checklist.md](references/review-checklist.md): manual review checklist and fix patterns.
- OWASP Top 10 for LLM Applications 2025, LLM06:2025 Excessive Agency (genai.owasp.org).
- OWASP Top 10 for Agentic Applications: ASI02 Tool Misuse and Exploitation, ASI03 Identity and Privilege Abuse.
- Model Context Protocol specification, Server > Tools: `tools/list`, `inputSchema`, tool annotations
  (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) and the rule that clients must treat
  annotations as untrusted unless they come from trusted servers.
