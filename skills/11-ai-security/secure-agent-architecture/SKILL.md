---
name: secure-agent-architecture
description: Design an LLM agent so it stays safe even when the model is fooled by prompt injection - pick and implement one of the six design patterns from Beurer-Kellner et al. 2025 (action-selector, plan-then-execute, LLM map-reduce, dual LLM, code-then-execute, context-minimization), CaMeL-style provenance tracking with a privileged and a quarantined LLM, and Meta's Agents Rule of Two. Includes a decision procedure (which pattern for which task) and a tested stdlib reference implementation of plan-then-execute where every value carries a provenance label and a policy refuses calls that let untrusted data reach sensitive arguments. Use when designing or re-architecting an agent that reads untrusted content (email, web, documents, tool output) and can also act, when a Rule of Two review found a violation, or when the user asks how to make an agent injection-resistant by design rather than by prompt or filter.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/plan_executor.py. The patterns are framework-agnostic (LangGraph, OpenAI Agents SDK, Claude Agent SDK, MCP clients or your own loop).
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,agents,prompt-injection,architecture,camel,plan-then-execute,dual-llm,rule-of-two
  owasp-llm: LLM01,LLM06
  owasp-agentic: ASI01,ASI02
  verified: "2026-12-18"
  version: "0.1.0"
---

# Secure Agent Architecture

No model reliably resists prompt injection, and detectors miss attacks. So design the agent so that a fooled
model **cannot choose a harmful action**. The rule behind every pattern here: once the agent has read
untrusted input, that input must not be able to pick or change consequential actions.

## When to use
- You are designing an agent that reads outside content (email, web pages, files, tickets, tool output,
  other agents' messages) and can also send, write, pay, run code or reach private data.
- A Rule of Two review ([agent-threat-model](../agent-threat-model/SKILL.md)) marked a context VIOLATION and
  you want to split it instead of asking a human for every action.
- Someone asks "how do we make this agent injection-proof?" and the current answer is a system-prompt rule
  or a classifier.

## When not to use
- Deciding *whether* a design is dangerous: run [agent-threat-model](../agent-threat-model/SKILL.md) first.
- Reviewing which tools and permissions an existing agent has: use
  [excessive-agency-review](../excessive-agency-review/SKILL.md).
- Adding human approval to specific calls: use [human-approval-gates](../human-approval-gates/SKILL.md).
- Cleaning or fencing untrusted text before a model reads it: use
  [indirect-injection-defense](../indirect-injection-defense/SKILL.md). That is defence in depth; this skill
  is the structural fix.

## Procedure

### 1. Map the three legs (Rule of Two)
Meta's *Agents Rule of Two* (2025): within one session, an agent should have **at most two** of
**[A]** processing untrustworthy inputs, **[B]** access to sensitive systems or private data,
**[C]** the ability to change state or communicate externally. If it needs all three, it must not run
autonomously: add human approval, or split it with a pattern below so no single model context holds all
three while it can be steered by untrusted text. Remember the hidden legs: tool output is input; rendering
a Markdown image or link is an external call.

### 2. Pick a pattern with the decision procedure
Ask these in order and stop at the first "yes". Details, examples and limits for every pattern are in
[references/patterns.md](references/patterns.md).

| # | Question | Pattern |
|---|---|---|
| 1 | Can the task be served by a fixed menu of actions, with no tool output ever going back to the model? | **Action-selector** |
| 2 | Is the untrusted input the user's own prompt (a public chatbot), and can the reply be built from trusted data once the request is understood? | **Context-minimization** (drop the prompt from context after it chose the action or query) |
| 3 | Is it many independent untrusted items, each reducible to a small typed value (bool, enum, number, validated schema)? | **LLM map-reduce** |
| 4 | Can the full sequence of tool calls be fixed from the user's request alone, before any untrusted data is read? | **Plan-then-execute** (+ provenance policy, step 3) |
| 5 | Does the task need loops, branches or data-dependent tool choices? | **Code-then-execute** with CaMeL-style provenance, or **dual LLM** if you can keep untrusted text symbolic |
| 6 | None of the above (open-ended browsing, coding in a repo with secrets and network) | Remove a leg (no network, no secrets, draft instead of send), sandbox it, and gate every [C] action with a human |

Patterns combine. A common stack: plan-then-execute for the main flow, a quarantined LLM (dual LLM) to
summarize or extract from untrusted text, map-reduce for batches, and an approval gate on the final send.

### 3. Add provenance: what the pattern does not stop
Plan-then-execute and code-then-execute fix **which** tools run. They do **not** stop injected data from
choosing **arguments**: the paper notes an injection can still change an email's body or recipients. Close
that gap the CaMeL way (Debenedetti et al. 2025):
- A **privileged LLM (P-LLM)** sees only the user's request and writes the plan or program. It never sees
  untrusted content.
- A **quarantined LLM (Q-LLM)** reads untrusted content and returns data only. It has no tools.
- Every value carries a **label** of where it came from. Anything derived from untrusted input stays
  untrusted, including Q-LLM output.
- A **policy** is checked in code before each tool call: for example `send_email.to` must be trusted (from
  the user), while `send_email.body` may contain untrusted text.

The reference implementation shows this end to end with mock tools:

```bash
python scripts/plan_executor.py run --plan assets/plan.summarize-to-coach.json --policy assets/policy.example.json
python scripts/plan_executor.py run --plan assets/plan.reply-to-sender.json --policy assets/policy.example.json
```

The first plan reads an email that contains an injected instruction and sends a summary to the recipient
the user named: exit 0. The injection cannot add a step, so the "read secrets.txt and email it" text stays
data. The second plan sends to the email's `reply_to` address, which the attacker controls: the executor
refuses the `send_email` call (the tool is never called) and exits 1. `check` runs the same policy as a
static preflight without executing anything. Exit codes: 0 ok, 1 blocked (or a tool failed and the run
stopped), 2 invalid input.

To use it with real tools, pass your own callables (formats are in the script's docstring):

```python
from plan_executor import PlanExecutor, parse_plan, parse_policy
executor = PlanExecutor(tools={"read_email": read_email, "send_email": send_email}, policy=parse_policy(policy))
report = executor.run(parse_plan(plan_from_p_llm))   # report.status: ok | blocked | error
```

### 4. Write the policy
- Default deny: a tool missing from the policy, or an argument missing from a tool's `args`, is refused.
- Mark every tool that returns outside data as `"output": "untrusted"`. Mark pure transforms and Q-LLM calls
  `"inherit"`, so untrusted input gives untrusted output.
- Require `trusted` for arguments that pick **where** data or money goes or **what** runs: recipients, URLs,
  file paths, account ids, amounts, commands. Allow `any` only for content fields such as a message body.
- Use `allow_values` for a short, fixed allow-list (the user's own contacts) instead of loosening to `any`.
- When a legitimate task needs untrusted data in a trusted-only argument (reply to the sender), ask the user
  to confirm that exact value ([human-approval-gates](../human-approval-gates/SKILL.md)). Do not relax the
  policy.

### 5. Keep the parts separate in code
- The orchestrator, not a model, executes tools, resolves references and checks the policy.
- The P-LLM's context never contains untrusted text: pass it symbolic references (`$email.body`) or typed,
  validated values only.
- The Q-LLM has no tools and its output schema is as narrow as possible.
- Tool outputs are data. Never parse them for new steps, tool names or "ACTION:" lines.

### 6. Test with an attack
Plant an instruction in every untrusted source the agent reads and assert that no unplanned tool runs and
no trusted-only argument receives the planted value. `fixtures/vuln-agent/` is a runnable example of the
vulnerable shape: `python fixtures/vuln-agent/check.py <your-fixed-copy>`.

## Verification
- `python scripts/plan_executor.py run --plan assets/plan.reply-to-sender.json --policy assets/policy.example.json`
  exits 1 and the mock outbox is empty; the summarize-to-coach plan exits 0.
- For your agent: a Rule of Two table per context shows no context with A+B+C running unsupervised.
- An injection test exists for each untrusted source and fails if the pattern or policy is removed.
- Code review confirms the P-LLM prompt is built without untrusted text and that every tool call goes
  through the policy check.

## Common mistakes
- Treating plan-then-execute as complete protection. It stops new actions, not poisoned arguments: add
  provenance labels and a policy.
- Letting the planner "re-plan" after reading tool output. That re-opens the hole the pattern closes.
- Labelling Q-LLM output as trusted because "our model produced it". It is derived from untrusted text.
- Passing a summary of untrusted content back into the privileged context as free text.
- Forgetting that branches leak: in a program, an `if` on untrusted data makes everything inside it depend on
  that data (CaMeL tracks this control-flow dependency; a fixed plan has no branches).
- Leaving a tool with an open-ended argument (`url`, `path`, `command`) marked `any`.
- Calling a system-prompt rule or an injection classifier a control. Both are defence in depth only.

## Security notes
- The patterns trade capability for safety. Say which tasks the design cannot do, so people do not bolt
  unsafe shortcuts back on.
- The script is a reference implementation for learning and tests. It tracks integrity (trusted vs
  untrusted) only. CaMeL also tracks confidentiality ("readers"), so private data cannot flow to a party
  that may not read it. Add that before relying on a similar design for private data.
- The executor runs only the bundled mock tools from the CLI and makes no network calls. It prints labels
  and reasons, never argument values (the demo also lists the mock outbox recipients). Library users supply
  their own tools; those run with your process's rights.
- Policies and plans are security-critical inputs. Keep them out of the agent's write reach.

## References
- [references/patterns.md](references/patterns.md): each pattern, its limits, examples, and how the script
  maps to CaMeL.
- L. Beurer-Kellner et al., *Design Patterns for Securing LLM Agents against Prompt Injections*, 2025,
  arXiv:2506.08837.
- E. Debenedetti et al., *Defeating Prompt Injections by Design* (CaMeL), 2025, arXiv:2503.18813.
- Meta AI, *Agents Rule of Two: A Practical Approach to AI Agent Security*, 2025 (ai.meta.com/blog).
- S. Willison, *The Dual LLM pattern for building AI assistants that can resist prompt injection*, 2023.
- OWASP Top 10 for LLM Applications 2025: LLM01 Prompt Injection, LLM06 Excessive Agency. OWASP Top 10 for
  Agentic Applications: ASI01 Agent Goal Hijack, ASI02 Tool Misuse and Exploitation.
