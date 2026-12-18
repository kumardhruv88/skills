---
name: agent-sandboxing
description: Run AI agents and agent-generated code in a real sandbox - container hardening (no network or allowlisted egress, read-only root, non-root user, dropped capabilities, resource limits), gVisor/microVM options, no host home or credentials mounted, secrets kept out via a broker, disposable environments for coding agents. Includes a compose/devcontainer/docker-run auditor and a hardened template. Use when an agent executes code or shell commands, a coding agent runs on a developer machine or CI, the user builds a code interpreter or tool-execution service, or asks how to isolate an agent.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/sandbox_audit.py. Docker or Podman (free) for the template; optional gVisor (Apache-2.0) or Firecracker/Kata for stronger isolation.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,agents,sandbox,containers,code-execution,secrets,egress
  owasp-llm: LLM06,LLM05
  owasp-agentic: ASI05,ASI03,ASI10
  verified: "2026-12-18"
  version: "0.1.0"
---

# Agent Sandboxing

If an agent can run code, assume the code is hostile some of the time: prompt injection, a bad package, or
just a confused model can produce `rm`, a crypto miner or a credential grab. The sandbox decides how much that
costs you. A "sandbox" that mounts your home directory and has open internet is just your machine.

## When to use
- Code-interpreter features, notebook/execution tools, agents with shell access.
- Coding agents (Claude Code, Codex, Gemini CLI, Cursor, Copilot agents) running unattended or on untrusted repos.
- CI jobs where an agent edits code or runs tests from PRs.

## When not to use
- Agents with no execution or file tools: focus on [human-approval-gates](../human-approval-gates/SKILL.md) and
  [agent-threat-model](../agent-threat-model/SKILL.md).

## Procedure
1. **Pick the isolation level** from [references/isolation-options.md](references/isolation-options.md):
   hardened container as the floor; gVisor or microVMs for multi-tenant or internet-sourced code.
2. **Start from the template** [assets/sandbox-compose.yml](assets/sandbox-compose.yml): `network_mode: none`,
   `read_only` + tmpfs, non-root user, `cap_drop: [ALL]`, `no-new-privileges`, memory/CPU/PID limits, and only
   the task's scratch directory mounted.
3. **Audit your actual definition** (compose file, devcontainer.json, or the `docker run` line your code builds):
   ```bash
   python scripts/sandbox_audit.py docker-compose.yml .devcontainer/devcontainer.json   # exit 1 = high risk
   ```
   Fix every HIGH (privileged, Docker socket, host network, home/credential mounts, dangerous capabilities).
4. **Control egress:** no network by default; if needed, an internal network whose only exit is an allowlisting
   proxy; block cloud metadata endpoints; log requests.
5. **Keep secrets out:** no credentials in env or files inside the sandbox; a broker outside performs
   authenticated calls after a policy check, or inject short-lived, single-purpose tokens per task.
6. **Make it disposable:** fresh sandbox per task/session, time limit, destroy afterwards; copy out only
   reviewed artifacts or diffs.
7. **Test escape paths:** from inside, try reading `~/.ssh`, reaching `169.254.169.254` and an external host,
   writing outside `/work`, forking 1000 processes. All must fail.

## Verification
- `sandbox_audit.py` reports no HIGH findings on every sandbox definition in use.
- The escape-path tests in step 7 fail inside the sandbox (script them; run in CI).
- No secret is readable from inside (env, files, metadata service).

## Common mistakes
- Mounting the Docker socket "so the agent can build images": that's root on the host.
- Mounting the whole repo with `.env` and git credentials into an agent container.
- Network "needed for pip": install dependencies in the image build, run the task offline.
- Long-lived sandboxes that accumulate state and credentials across tasks.

## Security notes
The auditor is static and line-based; it can miss settings expressed differently (e.g. in an orchestrator).
It executes nothing and makes no network calls. Containers share the host kernel; for hostile multi-tenant
code prefer gVisor or microVMs and keep hosts patched.

## References
- [references/isolation-options.md](references/isolation-options.md): isolation levels, coding-agent setup, secrets broker, egress.
- OWASP Agentic Top 10 2026 (ASI05 Unexpected Code Execution); Docker security docs; gVisor docs.
