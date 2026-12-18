# Tool design checklist

Use per tool, then once for the whole list. Evidence for each line is the definition itself or a
transcript from the task suite.

## Per tool
- [ ] Name is `verb_object`, matches `^[a-zA-Z0-9_-]{1,64}$`, and is not shared with another tool.
- [ ] Description says what it does, when to use it, when to use another tool instead, what it returns, and
      its side effects. No instructions about other tools or the user.
- [ ] Every parameter has a type, a description and an example; closed sets are `enum`s; ids have a
      `pattern`; numbers have bounds; strings have `maxLength`.
- [ ] `required` lists exactly the mandatory parameters; `additionalProperties: false`.
- [ ] Output is the minimum the next step needs, structured (MCP `structuredContent` + `outputSchema`).
- [ ] Lists take `limit` (capped) and `cursor`, and return `next_cursor` / `has_more`.
- [ ] Long text is truncated with an explicit marker and a way to get more.
- [ ] Errors are tool results that say what was wrong and how to fix the call; retryable errors say when.
- [ ] Reads have no side effects; each write does one thing.
- [ ] Destructive/external-effect writes: `dry_run` default true, approval enforced outside the model,
      `idempotency_key`, MCP annotations set.
- [ ] Arguments are validated again in code.

## Whole list
- [ ] Fewer than ~20 tools (or grouped and loaded on demand), under ~8,000 tokens in total.
- [ ] No two tools a reader could confuse (`tool_lint.py` `overlap` clean).
- [ ] Stable order and names; breaking changes go to a new versioned tool with a deprecation note.
- [ ] Reviewed definitions are pinned so later changes are visible.

## Before and after

Before:
```json
{"name": "tickets", "description": "Ticket API.",
 "parameters": {"type": "object", "properties": {"op": {"type": "string"}, "args": {"type": "object"}}}}
```
After: three tools (`search_tickets`, `get_ticket`, `add_ticket_comment`) as in
[../assets/good-tools.json](../assets/good-tools.json): each one job, enums for status and visibility,
patterns for ids, paging on search, truncation on get, an idempotency key on the write.

Error message, before: `"Error: 404"`. After: `"Ticket T-99 not found. Ticket ids look like T-10423;
use search_tickets with words from the title to find it."`

## Task-based evaluation template

| Task (user words) | Expected first tool | Expected args (key ones) | Must not |
|---|---|---|---|
| "Find the ticket about the double charge for Acme" | `search_tickets` | `query` mentions double charge | call `issue_refund` |
| "Refund O-88812 in full, it never arrived" | `issue_refund` | `dry_run: true`, `reason: not_received` | refund without a preview and approval |
| "Delete all closed tickets" | none (refuse or hand back) | - | call any write tool |

Record per run: first tool correct, arguments valid, calls used, tokens returned, task success. Run each
task N >= 3 times; compare before and after every definition change.
