# Signals, alerts and incident runbook

## What to record per agent run (OpenTelemetry GenAI conventions where possible)
run id, user/tenant, agent version, model + version, prompt/policy hash, each tool call (name, argument hash,
duration, ok/error), tokens and cost per step, approvals requested/granted, guardrail flags, halt reason.
Free stacks: OpenTelemetry + Langfuse (MIT, self-hosted) or Phoenix (Elastic-2.0, free self-hosted).

## Signals that something is wrong
| Signal | Possible cause | Response |
|---|---|---|
| Same tool+args repeated | Loop, stuck planner, tool returning an unhelpful error | Halt run (loop) |
| Tool outside the agent's declared set | Injection, misconfiguration, rogue behaviour (ASI10) | Halt, alert security |
| Consecutive tool errors | Dependency outage; cascading failure (ASI08) | Circuit-break, back off, degrade gracefully |
| Cost/tokens per run above p99 | Loop, prompt bloat, abuse (LLM10) | Halt run; rate-limit user |
| Spike in approval requests or denials | Injection campaign or bad release | Alert; consider pausing the agent |
| Guardrail/sanitiser flags from one source | Targeted indirect injection | Block source, review runs that read it |
| Output to new external domains | Exfiltration attempt | Block, alert, review |
| Agent writes to its own config/policy/memory unusually | Persistence attempt | Halt, restore from known good |

## Cascading failures (ASI08)
- Validate every step's output before the next step consumes it (schema, ranges, non-empty).
- Bound retries with exponential backoff and jitter; never retry non-idempotent actions automatically.
- Multi-agent pipelines: one agent's failure must not be passed downstream as "data"; propagate an error state.
- Timeouts on every external call; a global run deadline.

## Kill switch levels
1. **Run:** guard halts one run (automatic).
2. **Agent/feature:** flag or file that stops all runs of one agent (`kill_switch_file`/`kill_switch_env`),
   checked before every tool call.
3. **Credentials:** revoke the agent's tokens/virtual keys at the gateway (works even if the code ignores flags).
4. **Platform:** disable the model route at the gateway for everyone.
Practise each level; know who may pull it and how long it takes to take effect.

## Incident runbook (agent misbehaviour)
1. Pull the narrowest kill switch that stops the harm; revoke credentials if actions continue.
2. Preserve logs and traces (run ids, inputs, tool calls); don't let retention delete them.
3. Identify the trigger: which input/source, which tool, which version.
4. Contain: block the source, fix policy/limits, add the case to regression evals.
5. Review blast radius: what data/actions occurred; notify per your obligations.
6. Restore gradually (canary), watching the signals above.
