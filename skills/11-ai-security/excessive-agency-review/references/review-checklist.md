# Excessive agency review checklist

Work through every tool. Record a decision for each line: keep, narrow, remove, or accept with a reason.

## Functionality (does the agent need this tool at all?)
- [ ] A named task needs the tool. "Might be useful" is not a task.
- [ ] The tool does one thing. A tool that can run any command, any SQL, any URL or any file path is
      open-ended: replace it with tools for the specific operations the tasks need.
- [ ] Plugins and MCP servers expose only the tools you use. If neither the server nor the client lets you
      enable a subset, filter the tool list in your own code before the model sees it.
- [ ] Arguments that choose a target (path, URL, host, recipient, account) are limited by an enum or pattern
      in the schema, and the same limit is enforced in the tool code.

## Permissions (what can the credential behind the tool do?)
- [ ] The credential has only the scopes the tool needs: read-only for read jobs; no `*`, admin, owner or
      full-access scopes.
- [ ] The tool acts with the end user's own delegated credential where it touches user data, so the agent
      can never do more than the user could.
- [ ] Shared service identities are scoped to one resource set and cannot reach other users' data.
- [ ] Database tools use a role with only the needed tables and statements.
- [ ] Credentials for removed tools are revoked, not left provisioned.

## Autonomy (what happens without a human?)
- [ ] Delete, send, publish, payment, permission and deploy actions need human approval enforced in code,
      showing the exact arguments.
- [ ] Rate limits and spending caps exist for actions that can repeat.
- [ ] Authorization is checked by the downstream system for every call (complete mediation), not decided by
      the model or a prompt rule.

## MCP tool annotations
Annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) describe a tool's
behaviour. The specification says clients must treat them as untrusted unless they come from trusted servers.
When absent, the spec's defaults are the cautious ones: not read-only, destructive, not idempotent,
open-world. Use annotations to decide where to ask for approval, never to skip a control: a malicious or
buggy server can mark anything read-only.

## Fix patterns
| Found | Replace with |
|---|---|
| `run_shell_command(command)` | `restart_service(name: enum)`, `tail_log(service: enum, lines: int <= 500)` |
| `execute_sql(query)` | `get_order(order_id: pattern)`, `list_orders(customer_id, since)` with a read-only DB role |
| `http_request(url, method, body)` | `get_weather(city)`, or an HTTP tool whose code allow-lists hosts and blocks private addresses |
| `read_file(path)` | `read_doc(name: enum)` or a path resolved under one directory, rejecting `..` and links |
| `send_email(to, body)` with free `to` | `to` limited to the user's contacts or domain, plus approval for anything else |
| Admin token on a "read" tool | A read-only token, or the user's own delegated token |

## What the script cannot see
- Behaviour hidden behind a bland name (`sync`, `process`, `handle`).
- What the backing credential really allows; it only sees the scope names you list in `grants.json`.
- Chains: two harmless tools that together exfiltrate data (read a secret, then fetch a URL with it). Use
  [agent-threat-model](../../agent-threat-model/SKILL.md) for that.
