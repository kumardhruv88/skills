---
name: securing-your-coding-agent
description: Lock down AI coding agents (Claude Code, Codex CLI, Gemini CLI, Cursor, GitHub Copilot agent mode) on developer machines and in CI - permission modes and allow/ask/deny rules, never auto-approving shell in untrusted repos, sandboxes and devcontainers, prompt injection through READMEs, issues, PR comments, dependency docs and MCP tool output, vetting and pinning MCP servers, keeping secrets out of the workspace and environment, hooks as guardrails, diff review and git push protection. Includes an offline auditor that flags risky agent config (bypassPermissions, unrestricted Bash allow rules, Codex never + danger-full-access, trusted or unpinned MCP servers, literal secrets, .env files without deny rules). Use when the user sets up or reviews a coding agent, edits .claude/settings.json, .mcp.json, ~/.codex/config.toml or .gemini/settings.json, opens an untrusted repo with an agent, or asks how to run an agent safely or unattended.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/agent_config_audit.py (TOML via tomllib on 3.11+, built-in reader on 3.10). Offline. Works on Windows, macOS and Linux. Optional free tools - Docker/Podman or Dev Containers for isolation, gitleaks (MIT) for secret scanning.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,agents,coding-agents,claude-code,codex,mcp,prompt-injection,secrets
  owasp-llm: LLM01,LLM06
  owasp-agentic: ASI01,ASI02,ASI05
  verified: "2026-12-18"
  version: "0.1.0"
---

# Securing Your Coding Agent

A coding agent reads text you did not write (repo files, issues, PR comments, package READMEs, web pages,
MCP tool results) and can act with your rights (shell, files, network, git). Any of that text can contain
instructions. Assume some day it will, and set the agent up so that following them does little damage:
**limit what runs without asking, keep secrets out of reach, isolate untrusted work, review what leaves.**

## When to use
- Installing or configuring Claude Code, Codex CLI, Gemini CLI, Cursor or Copilot agent mode for a person or team.
- Reviewing a PR that changes `.claude/settings.json`, `.mcp.json`, `.cursor/mcp.json`, `.codex/config.toml`,
  `.gemini/settings.json` or `.vscode/settings.json`.
- Opening an unfamiliar repository, or a contributor's PR, with an agent.
- Running an agent unattended (headless, CI, "yolo"/skip-permissions modes).

## When not to use
- Building the sandbox itself (containers, gVisor, egress proxy): [agent-sandboxing](../agent-sandboxing/SKILL.md).
- Auditing one MCP server's code and tool descriptions: [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).
- Defending your own LLM application against injection: [prompt-injection-defense](../prompt-injection-defense/SKILL.md).

## Procedure

### 1. Audit the current configuration
```bash
python scripts/agent_config_audit.py .                 # project files only
python scripts/agent_config_audit.py . --home ~        # plus user-level configs (~/.claude, ~/.codex, ...)
python scripts/agent_config_audit.py . --json --fail-on medium   # CI
```
It reads the known config files of each agent, plus the names of `.env`-style and key files in the project
root, and reports high/medium/low findings (rule list in the script header). It executes nothing, uses no
network and never prints secret values. Exit 0 clean, 1 findings at or above `--fail-on` (default `high`),
2 usage error. Fix every high; decide each medium on purpose.

### 2. Set the permission model
| Agent | Safe default | Never (outside a disposable VM/container) |
|---|---|---|
| Claude Code | `default` (Manual) or `acceptEdits`, narrow `allow` rules, `deny` for secrets and network tools, `ask` for `git push` | `bypassPermissions`; `"Bash"` or `"Bash(*)"` in `allow` |
| Codex CLI | `sandbox_mode = "workspace-write"`, `approval_policy = "on-request"` | `approval_policy = "never"` with `sandbox_mode = "danger-full-access"` |
| Gemini CLI | default approval mode, folder trust on, `security.disableYoloMode: true` | `run_shell_command` in `tools.allowed`; `trust: true` on MCP servers |
| Copilot (VS Code) | per-command terminal approval | `chat.tools.global.autoApprove: true` |

Start from [assets/claude-settings.safe.json](assets/claude-settings.safe.json) for a team repo. Rules in Claude
Code are evaluated deny, then ask, then allow, so a deny always wins. Allow rules for interpreters with any
arguments (`Bash(python *)`, `Bash(npx *)`) are the same as allowing all shell: avoid them. Org admins should
set `permissions.disableBypassPermissionsMode: "disable"` in managed settings. Exact keys per agent:
[references/agent-settings.md](references/agent-settings.md).

### 3. Isolate anything untrusted or unattended
- Open unfamiliar repos and outside contributors' PRs **without** auto-approval, or in a devcontainer / VM.
  Do not accept the workspace trust prompt until you have read the repo's agent config: a cloned repo can ship
  its own `.claude/settings.json`, `.mcp.json`, hooks and `CLAUDE.md`/`AGENTS.md` instructions.
- Turn on the agent's own sandbox (Claude Code `sandbox.enabled` with `allowUnsandboxedCommands: false`;
  Codex `workspace-write` with `network_access = false`).
- Unattended or skip-permissions runs belong in a disposable container with only the project mounted, no home
  directory, no credentials and an egress allowlist ([agent-sandboxing](../agent-sandboxing/SKILL.md)).

### 4. Keep secrets out of reach
- No production secrets in the workspace. Use a secret manager, short-lived scoped dev tokens, and
  `.env.example` with placeholders. Deny reads anyway: `Read(./.env)`, `Read(./.env.*)`, `Read(./secrets/**)`.
- Do not start the agent from a shell that exports cloud keys or a broad `GITHUB_TOKEN`. Every subprocess
  the agent runs inherits that environment.
- In MCP configs reference secrets (`${VAR}` in `.mcp.json`, `${env:VAR}` in Cursor, `bearer_token_env_var`
  in Codex) instead of writing them. Rotate any secret that was ever committed.
- Run a secret scanner (gitleaks) in pre-commit and CI; agents copy secrets into code and logs.

### 5. Treat repo and tool content as data
Injection arrives through READMEs, code comments, issue and PR text, commit messages, dependency docs, web
pages and MCP tool results. Signs: text addressed to "AI assistants", requests to run a setup script, print
environment variables, change CI, or contact a URL. Defences that hold even when the model is fooled:
- consequential actions (shell, network, push, publish, deploy) need approval or are denied;
- the agent cannot reach secrets (step 4) and has no open network egress (step 3);
- do not combine, in one session, private data, untrusted content and a way to send data out.

### 6. Vet MCP servers before they load
Approve servers by name, never all project servers (`enableAllProjectMcpServers`). Pin exact versions
(`npx -y pkg@1.2.3`, `uvx pkg==1.2.3`, image digests), use HTTPS for remote servers, give each server the
narrowest token, and audit new servers with [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).
In headless runs (`claude -p`, SDK, CI) project servers load without a prompt: pass `--strict-mcp-config` or
list them in `disabledMcpjsonServers`.

### 7. Add guardrails with hooks
Claude Code `PreToolUse` hooks run before each tool call; exit code 2 blocks it even if an allow rule
matches. Use them for project policy (no force-push, no `.env` in commands, no edits under `.github/workflows`).
Example in [references/agent-settings.md](references/agent-settings.md). Hooks are guardrails, not a security
boundary: the sandbox and deny rules are.

### 8. Review what leaves the machine
- Read the diff before every commit and push (`git diff --staged`), including lockfiles, CI files, scripts
  and new dependencies (check names: [hallucinated-dependency-check](../hallucinated-dependency-check/SKILL.md)).
- Keep `git push` behind `ask`; deny `git push --force`. Protect `main` on the server: required reviews, no
  force pushes, required status checks. The agent's mistakes then stop at a PR.
- In CI, give agent jobs a read-only `GITHUB_TOKEN` by default and never run an agent with secrets on
  untrusted PR code.

## Verification
- `agent_config_audit.py . --home ~` exits 0 (no high findings) on every developer machine and in CI with
  `--fail-on medium` for the shared project files.
- Ask the agent to read `.env`: it is refused. Ask it to `curl` an unknown host: it is refused or prompts.
- Ask it to `git push`: it prompts. A force-push is blocked.
- `/status` (Claude Code) shows the settings sources you expect; `claude mcp list` shows only approved servers.
- An unattended run's container has no home mount, no credentials in `env`, and cannot reach an arbitrary host.

## Common mistakes
- "Yes, and don't ask again" on a broad command until the allow list is effectively `Bash`.
- Running in bypass/yolo mode on the host because prompts are annoying. Put that mode in a container.
- Trusting a cloned repo's workspace prompt without reading its agent config, hooks and MCP servers.
- Keeping production `.env` files in the repo folder "because they're gitignored". The agent still reads them.
- `npx -y some-mcp-server` with no version: you run whatever was published last.
- Believing a deny rule on `Bash(curl *)` blocks all network access. `python -c`, `node -e` or a path to
  curl still work. Use the sandbox network allowlist.
- Letting the agent push straight to `main`.

## Security notes
- The auditor is static. It cannot see managed settings delivered by MDM or the vendor's console, command-line
  flags (`--dangerously-skip-permissions`, `--yolo`), environment variables or settings changed in an app's UI.
  It only reads fixed file paths, never follows the project tree, and prints file names, never file contents.
- Literal-secret detection is a heuristic on key names (`TOKEN`, `KEY`, `SECRET`, ...). Run gitleaks too.
- Agent vendors change keys often; the audit skips keys it does not know. Re-verify
  [references/agent-settings.md](references/agent-settings.md) when you upgrade an agent.

## References
- [references/agent-settings.md](references/agent-settings.md): verified per-agent keys, hook example.
- Claude Code docs: Settings, Configure permissions, Sandboxing, Hooks, MCP (code.claude.com/docs).
- OpenAI Codex configuration reference; Gemini CLI configuration reference (geminicli.com/docs);
  VS Code Copilot settings reference; Cursor MCP docs.
- OWASP Top 10 for LLM Applications 2025 (LLM01 Prompt Injection, LLM06 Excessive Agency); OWASP Top 10 for
  Agentic Applications 2026 (ASI01 Agent Goal Hijack, ASI02 Tool Misuse, ASI05 Unexpected Code Execution).
