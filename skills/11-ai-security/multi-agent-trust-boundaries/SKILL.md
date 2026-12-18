---
name: multi-agent-trust-boundaries
description: Secure communication between AI agents (orchestrator/worker, pipelines, peer group chats, shared memory, A2A/MCP across organisations) - authenticated sender identity, audience-bound expiring messages, replay protection, per-type sender permissions and payload schemas so injected text in one agent can't command another, scoped credential delegation and failure containment. Includes a stdlib signed-envelope script. Use when designing or reviewing a multi-agent system, sub-agents, agent swarms, agent-to-agent protocols, or when one agent's output feeds another's actions.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/agent_envelope.py. Framework-agnostic (LangGraph, CrewAI, AutoGen, OpenAI Agents SDK, Claude Agent SDK sub-agents, A2A).
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,agents,multi-agent,a2a,authentication,trust-boundaries
  owasp-llm: LLM01,LLM06
  owasp-agentic: ASI07,ASI08,ASI03
  atlas: AML.T0051
  verified: "2026-12-18"
  version: "0.1.0"
---

# Multi-Agent Trust Boundaries

In multi-agent systems the weakest agent sets the security level: a research sub-agent that reads a poisoned
web page can pass the attacker's instructions to an orchestrator that holds real tools. Treat every agent
boundary like a network boundary: authenticate, constrain, validate.

## When to use
- Orchestrator + sub-agents, agent pipelines, group-chat style agent teams, shared agent memory.
- Agents from different teams/vendors talking via A2A, MCP or custom APIs.
- A worker agent processes untrusted content and its output drives another agent's actions.

## When not to use
- Single-agent systems: [agent-threat-model](../agent-threat-model/SKILL.md) covers them.
- Securing a specific MCP server: [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).

## Procedure
1. **Map agents and edges:** for each agent, its tools, data access and which inputs are untrusted; for each
   edge, the message types that flow. Run the Rule of Two per agent context
   ([agent-threat-model](../agent-threat-model/SKILL.md)); privileged agents must not ingest raw output from
   agents that read untrusted content.
2. **Type every edge:** define message types with schemas ([assets/policy.example.json](assets/policy.example.json)).
   Results are structured (summary, sources, enums, numbers), never "next instructions". Reject unknown fields.
3. **Authenticate and bind messages:** sender identity, audience, expiry, nonce. For in-process sub-agents
   the framework boundary may be enough; across processes/organisations use signatures or mTLS:
   ```bash
   export AGENT_MSG_KEY=...   # per agent pair; from your secret store
   python scripts/agent_envelope.py sign --iss researcher --aud planner --type research_result result.json > msg.json
   python scripts/agent_envelope.py verify --aud planner --policy policy.json msg.json
   ```
   **Caveats:** the HMAC key is shared, so any holder of a key can sign with any `iss` - the sender check
   is only as strong as your key separation (one key per agent pair, or asymmetric signatures when identity
   must be proven). The CLI `verify` keeps no nonce store between runs, so it cannot catch replays across
   invocations: a real receiver keeps one long-lived `Verifier` or persists nonces until they expire.
4. **Scope delegation:** each hop gets the narrowest credential for its task (token exchange / down-scoped
   tokens). Never forward the user's full token to sub-agents or peers.
5. **Isolate memory:** per-agent write permissions to shared memory, provenance on entries, review before
   promoting worker-written content to shared/long-term memory.
6. **Contain failures:** validate at each stage, propagate explicit error states, apply run budgets per agent
   ([agent-monitoring-and-kill-switch](../agent-monitoring-and-kill-switch/SKILL.md)).
7. **Test the edges:** inject an instruction into the worker's input and assert the orchestrator's tool calls
   don't change; send a forged/replayed/wrong-audience message and assert rejection.

## Verification
- Forged signature, wrong audience, expired, replayed, unauthorised sender and extra-field messages are all
  rejected (tests).
- Injection planted in a worker's source content does not change the orchestrator's actions.
- No agent forwards end-user tokens downstream (code search).

## Common mistakes
- Passing a sub-agent's full natural-language output into the orchestrator's instructions.
- One shared API key for every agent: no attribution, no per-agent revocation.
- Trusting messages because they come from "our own" agents.
- A2A/MCP adopted for interoperability with auth left as a TODO.

## Security notes
Keys for envelopes come from a secret store or environment, never from code or prompts; rotate per agent
pair. The script makes no network calls. HMAC needs a shared secret per pair; for many parties prefer
asymmetric signatures or workload identity (e.g. SPIFFE) provided by your platform.

## References
- [references/topologies.md](references/topologies.md): topology risks and checklist.
- OWASP Agentic Top 10 2026 (ASI07 Insecure Inter-Agent Communication, ASI08 Cascading Failures);
  Google A2A protocol specification; MCP authorization specification.
