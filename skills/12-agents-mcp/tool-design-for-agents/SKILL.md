---
name: tool-design-for-agents
description: Design the tools an LLM agent calls so it picks the right one and calls it correctly - a few well-named task-level tools instead of many API wrappers, descriptions that say what, when and when not, narrow typed parameters with enums and examples, actionable error messages, concise structured results with pagination and truncation markers, read/write separation, dry_run plus human approval for destructive actions, idempotency keys, versioning, and measuring tool use with test tasks. Includes a stdlib linter for MCP tools/list, OpenAI function and Anthropic tool definitions. Use when writing or reviewing tool schemas or MCP tools, when an agent calls the wrong tool, loops, invents arguments, floods its context with tool output, or when the user asks how to describe or structure tools for an LLM.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/tool_lint.py. Works on Windows, macOS and Linux; reads a JSON file and executes nothing.
metadata:
  domain: 12-agents-mcp
  type: playbook
  tier: bronze
  hardware: cpu
  tags: agents,tools,function-calling,mcp,tool-use,schema,api-design
  owasp-llm: LLM06
  owasp-agentic: ASI02
  verified: "2026-12-19"
  version: "0.1.0"
---

# Tool Design for Agents

A tool definition is a prompt. The model sees only the name, description and schema, chooses from the
whole list on every turn, and pays for every byte the tool returns. Design for that reader: fewer, sharper
tools, closed parameter sets, results it can act on, and errors that tell it what to do next.

## When to use
- Writing tools for an agent or an MCP server, or wrapping an existing API for an LLM.
- Reviewing a tool list before shipping, or after adding tools made accuracy drop.
- Symptoms: the agent picks the wrong tool, invents argument values, retries the same failing call, asks
  for whole tables, or runs out of context after a few tool results.

## When not to use
- Deciding whether the agent should have a capability at all, or auditing scopes and credentials:
  [excessive-agency-review](../../11-ai-security/excessive-agency-review/SKILL.md).
- Implementing the approval step for risky calls: [human-approval-gates](../../11-ai-security/human-approval-gates/SKILL.md).
- Building the MCP server process itself (SDK, transports): [build-mcp-server-python](../build-mcp-server-python/SKILL.md).
- Scanning a third-party server's tool descriptions for poisoning:
  [mcp-server-security-audit](../../11-ai-security/mcp-server-security-audit/SKILL.md).

## Inputs to gather first
1. **10-20 real tasks** the agent must do, in users' words, including two it must refuse or hand back.
2. The underlying API or functions, with their side effects, cost, latency and failure modes.
3. The client: which LLM APIs (name limits differ), whether a human approves calls, the context budget.

## Procedure
1. **Start from tasks, not endpoints.** Map each task to the smallest set of calls. Merge endpoints the
   model always chains (`get_customer` + `get_orders` + `get_invoices` becomes
   `get_customer_overview(customer_id)`); split a tool whose behaviour changes completely with one flag.
   Target under ~20 tools per agent; above ~30, group them by job and load groups on demand. Every extra
   tool costs tokens on every request and makes selection harder.
2. **Name for selection.** `verb_object` in snake_case (`search_tickets`, `issue_refund`), matching
   `^[a-zA-Z0-9_-]{1,64}$` so it works with every LLM API (MCP itself allows up to 128 chars and dots).
   No vague names (`run`, `process`, `helper`, `do_action`). When several servers are combined, prefix
   by service (`github_create_issue`) to avoid collisions.
3. **Write the description as instructions to a new colleague**: what it does, *when to use it and when
   to use another tool instead*, what it returns (fields, limits, units), and side effects. 2-5 sentences;
   longer only for genuinely complex tools. Put an example value in parameter descriptions
   (`"Ticket id such as \"T-10423\""`). Never put instructions about *other* tools or the user in a
   description (that is the shape of a tool-poisoning attack).
4. **Constrain parameters.** Every parameter gets a type and a description. Closed sets become `enum`s
   (status, format, unit, sort order); ids get a `pattern`; numbers get `minimum`/`maximum`; strings get
   `maxLength`. Mark `required`, give defaults, set `additionalProperties: false`. Avoid free-form
   `object` and "options" blobs: the model will invent keys. Prefer unambiguous inputs (ISO 8601 dates,
   `amount_cents`, explicit timezone) over strings the tool must guess at.
5. **Return less, structured.** Return the fields the next step needs, not the raw API payload. Use
   human-meaningful values (names, not only UUIDs). For lists: a `limit` (default 10-20, capped), an
   opaque `cursor`/`next_cursor`, and a `total` or `has_more`. Truncate long text with an explicit marker
   (`"truncated": true, "chars_omitted": 18234`) and say how to get more. In MCP, return
   `structuredContent` with an `outputSchema` plus a short text summary.
6. **Make errors actionable.** Report bad input as a tool result the model can read (MCP `isError: true`),
   saying what was wrong and how to fix it: `"date must be YYYY-MM-DD, got 12/19/2026"`,
   `"ticket T-99 not found; use search_tickets to find the id"`. Distinguish retryable (timeout, rate
   limit: say when to retry) from permanent errors. Never return stack traces or secrets.
7. **Separate reads from writes.** Read tools have no side effects and can run freely. Each write tool
   does one thing. Destructive or external-effect tools (delete, send, transfer, pay, publish, deploy)
   take `dry_run` (default `true`) returning a preview, and require approval **outside the model**: the
   client or a gate pauses for a human with the exact arguments
   ([human-approval-gates](../../11-ai-security/human-approval-gates/SKILL.md)). A `confirm` parameter
   only documents intent; the model can set it itself, so it is never the control. In MCP, also set
   `readOnlyHint` / `destructiveHint` / `idempotentHint` annotations (hints, not enforcement).
8. **Make retries safe.** Writes with external effects accept an `idempotency_key` and return the first
   result on repeat. Stateful flows return an opaque handle (`basket_id`) and state its lifetime in the
   description; an unknown or expired handle returns an error saying to create a new one.
9. **Version deliberately.** Tool definitions are an API contract that cached prompts, evals and approval
   lists depend on. Add optional parameters freely; for breaking changes add `search_tickets_v2`, keep the
   old tool for a deprecation window, and say in the old description which one to use. Keep the list
   order stable (better prompt caching) and pin reviewed definitions
   (`mcp_tool_pin.py` in mcp-server-security-audit) so changes are visible.
10. **Lint the definitions:**
    ```bash
    python scripts/tool_lint.py assets/good-tools.json      # Anthropic format: PASS, 0 findings
    python scripts/tool_lint.py assets/bad-tools.json       # OpenAI format: FAIL, 3 errors, 15 warnings
    python scripts/tool_lint.py tools_list.json --json      # MCP tools/list result, for CI
    ```
    Formats are auto-detected (MCP `inputSchema`, OpenAI `function.parameters` or Responses-API flat
    `parameters`, Anthropic `input_schema`; a list, `{"tools": [...]}` or a JSON-RPC response).
    | Rule | Severity | Fix |
    |---|---|---|
    | `name-invalid`, `name-duplicate`, `required-unknown`, `description-missing`, `schema-missing` | error | Rename, dedupe, define or drop the parameter, write the description |
    | `name-vague`, `description-short` | warn | `verb_object` name; what / when / returns |
    | `param-no-description`, `param-no-type`, `param-free-object`, `schema-open` | warn | Type and describe every parameter, define object properties |
    | `param-should-enum` | warn | Closed set (name like `format`/`status`, or "one of" in the text) as `enum` |
    | `required-missing`, `schema-huge` | warn | Add `required`; split tools over ~20 params or ~4,000 chars |
    | `overlap` | warn | Name+description token Jaccard >= 0.6 (`--overlap`): merge or differentiate |
    | `destructive-no-confirm` | warn | Add `dry_run`/`confirm`, and an approval gate in the client |
    | `list-too-large`, `too-many-tools` | warn | Over ~8,000 tokens (chars/4) or 30 tools: cut or load on demand |
    | `description-no-when`, `no-pagination`, `no-idempotency-key`, `description-long` | info | Add when-to-use, `limit`/`cursor`, `idempotency_key` |
    Exit 0 = no findings at or above `--fail-on` (default `warn`), 1 = findings, 2 = bad input.
11. **Evaluate with tasks, not by reading.** Run the 10-20 tasks from "Inputs" through the agent (N >= 3
    each) and record per task: right tool chosen first, arguments valid, number of calls, tokens returned,
    and success. Read the transcripts where it failed; fix the description or schema that misled it; re-run.
    Keep the tasks as a regression suite (see this repo's `tools/skillctl/eval.py` or any eval harness).

## Verification
- `tool_lint.py` passes at `--fail-on warn` (or every remaining warning is a documented decision).
- On the task suite: the first tool chosen is correct for >= 90% of tasks, no invented parameters or ids,
  no task needs more than one retry after an error, and no single tool result exceeds your token budget.
- Every destructive tool, called by the agent in a test, produced a dry-run preview and an approval
  request rather than an action.
- A deliberately bad argument returns an error message that led the model to a correct second call.

## Common mistakes
- One tool per REST endpoint (60 tools), so the model chains five calls and picks the wrong one.
- Descriptions that repeat the name (`"get_user: gets a user"`) with no when-to-use or return shape.
- `query: string` where `status: enum` was meant; `data: object` "options" bags.
- Returning the whole API response or file: the next turns run out of context or lose the instruction.
- Errors like `"Error 400"` or a stack trace: the model retries the same call or gives up.
- Trusting a `confirm: true` argument as human approval.
- Overlapping tools (`send_email` and `email_send`, `search` and `find`) that differ only in history.
- Renaming or changing a tool's meaning in place, silently breaking evals, caches and approvals.

## Security notes
- Fewer, narrower tools are also the main defence against excessive agency: no generic `run_sql`,
  `http_request` or `shell` when a specific tool will do. Review the result with
  [excessive-agency-review](../../11-ai-security/excessive-agency-review/SKILL.md).
- Validate every argument in the tool code too; a schema is a hint to the model, not enforcement.
- Tool results are model input: mark untrusted content (web pages, emails, documents) as data and never
  echo it as instructions ([indirect-injection-defense](../../11-ai-security/indirect-injection-defense/SKILL.md)).
- Do not return secrets, tokens or more personal data than the task needs; redact in the tool.
- `tool_lint.py` reads one JSON file (max 5 MiB, 1,000 tools) and executes nothing; findings quote tool
  names only, never descriptions.

## References
- [references/tool-design-checklist.md](references/tool-design-checklist.md): review checklist with
  before/after examples and a task-based evaluation template.
- Anthropic, *Writing effective tools for agents* (2025) and tool-use documentation; OpenAI function-calling
  guide (best practices for defining functions).
- MCP specification 2026-07-28, Tools: names, `inputSchema`/`outputSchema`, `structuredContent`,
  `isError`, annotations, stateful-tool handles (modelcontextprotocol.io).
- OWASP Top 10 for LLM Applications 2025, LLM06 Excessive Agency; OWASP Top 10 for Agentic Applications
  2026, ASI02 Tool Misuse and Exploitation.
