# Secure agent design patterns

From *Design Patterns for Securing LLM Agents against Prompt Injections* (Beurer-Kellner et al., 2025,
arXiv:2506.08837), Google DeepMind's CaMeL (Debenedetti et al., 2025, arXiv:2503.18813) and Meta's
*Agents Rule of Two* (2025). The principle shared by all of them: **once an agent has read untrusted input, that
input must not be able to choose consequential actions.**

| Pattern | How it works | Gives up | Good for |
|---|---|---|---|
| Action-selector | Model only picks from a fixed menu of actions; never reads tool output back | Flexibility | Customer-service routers, intent → API |
| Plan-then-execute | Model fixes the plan (tool sequence) **before** seeing untrusted data; data can fill arguments but not add steps | Adaptive plans | Email/calendar assistants |
| LLM map-reduce | Untrusted items each go to an isolated sub-model that returns a constrained value (bool, enum, number); an aggregator sees only those values | Rich summaries | Screening many documents/CVs/reviews |
| Dual LLM | Privileged LLM plans and holds tools but only sees *symbolic references* ($VAR1) to untrusted content; a quarantined LLM processes the content with no tools | Simplicity | General assistants |
| Code-then-execute (CaMeL) | Privileged LLM writes a program; an interpreter tracks data provenance (capabilities) and blocks flows that violate policy (e.g. data from an untrusted email to an external recipient) | Engineering effort | High-assurance agents |
| Context minimisation | Remove the user's original prompt (or untrusted text) from context before later steps | Context | Multi-step pipelines |

## Rule of Two in one table
| Has | Then |
|---|---|
| A + B (untrusted + sensitive), no C | Can't leak or act externally. Watch for side channels: rendered images/links are C. |
| A + C, no B | Can be hijacked to spam/act, but has nothing secret to send. Rate-limit and scope. |
| B + C, no A | Inputs are trusted; normal access control applies. |
| A + B + C | Not autonomous. Human approval on every C, or split contexts using a pattern above. |

## Hidden legs people miss
- **[A] untrusted input:** tool *results* (search, web fetch, file read of user uploads, tickets, PR comments,
  calendar invites, MCP tool descriptions), images and audio, other agents' messages, long-term memory written
  by earlier sessions.
- **[B] sensitive access:** the system prompt, environment variables, a shell in a repo with `.env`, a browser
  with logged-in sessions, an MCP server with a broad token.
- **[C] external effect:** rendering Markdown images or links (the browser fetches the URL), writing files that
  are later deployed, opening PRs, creating calendar invites with attendees, DNS lookups from a sandbox.

## Approval gates that actually work
- Show the **exact** arguments (recipient, amount, file diff), not the model's summary of them.
- Approve per action, not per session. Batch approval invites rubber-stamping (ASI09).
- Default to deny on timeout. Log approver, time and arguments.
