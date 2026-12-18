# Multi-agent trust: topologies and rules

## Principle
An agent's output is **data from a peer**, never instructions with the authority of the user or the system.
A compromised or injected sub-agent must not be able to raise its privileges by talking to another agent.

| Topology | Main risk | Rule |
|---|---|---|
| Orchestrator → workers | Worker reads untrusted content, returns injected text the orchestrator obeys | Workers return typed results (schemas, enums); the orchestrator never treats result text as instructions |
| Peer-to-peer / group chat | Any agent can steer any other; impersonation | Authenticated sender identity; per-type permissions; no free-text "commands" between peers |
| Pipeline (A → B → C) | Cascading errors; poisoned intermediate data | Validate between stages; propagate error states; provenance on each artifact |
| Shared memory / blackboard | One agent poisons memory read by all | Write permissions per agent; provenance; review before promotion to shared memory |
| Cross-organisation (A2A, MCP between orgs) | Unknown peer, confused deputy, token misuse | mTLS/signed messages, audience-bound tokens, least-privilege delegation, rate limits |

## Checklist
- [ ] Each agent has an identity (key or workload identity), and messages are authenticated (signature/mTLS).
- [ ] Messages are bound to a recipient (audience), expire, and can't be replayed.
- [ ] Each message type has an allowed sender list and a schema; unknown fields rejected.
- [ ] Privileges don't flow through messages: a worker can't ask the orchestrator to use tools on its behalf
      beyond a predefined, policy-checked set.
- [ ] Delegated credentials are scoped down at each hop (never forward the user's full token).
- [ ] Inter-agent traffic is logged with sender, type, and run id; alerts on unexpected senders/types.
- [ ] A failure or Halt in one agent stops dependent work instead of being passed on as data.

## Protocols
Google's Agent2Agent (A2A) protocol and MCP both leave authorisation decisions to you: use their auth hooks
(OAuth, mTLS), validate audience and scopes, and still treat every returned artifact as untrusted data.
