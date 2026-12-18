---
name: agent-monitoring-and-kill-switch
description: Keep autonomous agents bounded and observable in production - per-run budgets (steps, tokens, cost, time), loop detection, circuit breakers for cascading tool failures, out-of-scope tool alerts, layered kill switches (run, agent, credentials, platform), tracing and an incident runbook. Includes a stdlib runtime guard that also replays recorded traces. Use when deploying an agent, when an agent looped or ran up cost, failed in a cascade, acted outside its mandate, or when the user asks how to monitor, limit or stop an AI agent.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/agent_guard.py; works with any agent framework. Optional free tracing - OpenTelemetry, Langfuse (MIT), Phoenix.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,agents,monitoring,observability,kill-switch,reliability,cost
  owasp-llm: LLM10,LLM06
  owasp-agentic: ASI08,ASI10
  atlas: AML.T0034
  verified: "2026-12-18"
  version: "0.1.0"
---

# Agent Monitoring and Kill Switch

Agents fail in new ways: they loop, retry into cascades, wander outside their task, or get steered by injected
content. You need limits that stop a run automatically, signals that tell you it is happening across runs,
and a switch that stops everything quickly when it matters.

## When to use
- Putting an agent into production or giving it a schedule/trigger (no human watching each run).
- After an incident: a loop, a cost spike, a cascade of failures, an action outside the agent's mandate.
- The user asks how to monitor, rate-limit, cap or shut down an agent.

## When not to use
- Per-action human approval: [human-approval-gates](../human-approval-gates/SKILL.md).
- Gateway-level spend and rate limits across apps: [llm-security-gateway](../llm-security-gateway/SKILL.md)
  (use both: the gateway caps the account, the guard caps each run).

## Procedure
1. **Declare the agent's scope:** allowed tools, expected steps/tokens/cost per run (measure p50/p95 from
   test runs), maximum wall time. Copy [assets/limits.example.json](assets/limits.example.json).
2. **Wrap the loop with the guard** (in the process that executes tools, not in the prompt):
   ```python
   from agent_guard import AgentGuard, Halt
   guard = AgentGuard(limits, log_path="agent-events.jsonl")
   try:
       guard.before_tool(name, args); result = call(name, args); guard.after_tool(ok=True)
   except Halt as h:
       stop_run(reason=h.reason)          # tell the user, keep partial results, alert if needed
   ```
   It halts on step/token/cost/time budgets, identical repeated calls (loops), consecutive errors (circuit
   breaker), tools outside `allowed_tools`, and the kill switch file/env var.
3. **Tune limits on real traces:** `python scripts/agent_guard.py trace.jsonl --limits limits.json` replays a
   recorded run and says whether and why it would halt (example trace in [assets/](assets/)).
4. **Trace everything** with run ids (see [references/signals-and-runbook.md](references/signals-and-runbook.md))
   and alert on the cross-run signals: out-of-scope tools, cost outliers, approval spikes, new external domains.
5. **Contain cascades:** validate each step's output, bounded retries with backoff, never auto-retry
   non-idempotent actions, propagate errors instead of passing failures downstream as data.
6. **Layer kill switches:** run (guard), agent (flag/file checked before each tool call), credentials (revoke
   at the gateway), platform (disable the route). Test each and time how long it takes to bite.
7. **Write the incident runbook** and rehearse it once.

## Verification
- Replaying a loop trace and a cost-blowup trace halts with the right reason (tests).
- Creating the kill-switch file stops the next tool call of a running agent.
- Dashboards/alerts exist for out-of-scope tool use and cost per run.
- Revoking the agent's gateway key stops it even if the code ignores the flag.

## Common mistakes
- Only a global monthly budget: one looping run burns it before anyone notices.
- Limits enforced by asking the model to "stop after 10 steps".
- Kill switch that requires a redeploy.
- Retrying failed payments/sends automatically.

## Security notes
Keep the kill-switch file, limits and logs outside anything the agent can write. Event logs include tool
arguments: restrict access and set retention. The script makes no network calls and executes nothing it reads.

## References
- [references/signals-and-runbook.md](references/signals-and-runbook.md): signals, cascades, kill-switch levels, incident runbook.
- OWASP Agentic Top 10 2026 (ASI08 Cascading Failures, ASI10 Rogue Agents); OWASP LLM10:2025; OpenTelemetry GenAI semantic conventions.
