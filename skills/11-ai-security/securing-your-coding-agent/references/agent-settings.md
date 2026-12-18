# Coding-agent security settings, per tool

Keys checked against each vendor's documentation on 2026-12-18. Agents change fast: re-check the linked docs
before relying on a key, and prefer the vendor's managed/enterprise policy files for anything that must hold.

## Claude Code (code.claude.com/docs: Settings, Configure permissions, MCP)
| Where | Purpose |
|---|---|
| `~/.claude/settings.json` | user settings, every project |
| `.claude/settings.json` | shared project settings (committed) |
| `.claude/settings.local.json` | personal project overrides (kept out of git) |
| managed settings (`managed-settings.json`, MDM, server-managed) | organization policy; cannot be overridden |
| `.mcp.json` | project MCP servers; `~/.claude.json` holds user/local-scope servers |

- `permissions.allow` / `ask` / `deny`: evaluated **deny, then ask, then allow**; the first match wins and an
  allow rule cannot carve an exception out of a deny rule. A bare `Bash` (or `Bash(*)`) allow rule
  pre-approves every command.
- `permissions.defaultMode`: `default` (labelled Manual), `acceptEdits`, `plan`, `auto`, `dontAsk`,
  `bypassPermissions`. `auto` and `bypassPermissions` do not take effect from project or local files
  (v2.1.257+); set them only in user or managed settings, and use `bypassPermissions` only in an isolated
  container or VM.
- `permissions.disableBypassPermissionsMode: "disable"` and `permissions.disableAutoMode: "disable"`: block
  those modes (most useful in managed settings).
- Project `permissions.allow` rules and `additionalDirectories` apply only after you accept the workspace
  trust dialog; `deny` and `ask` rules apply immediately.
- `Read(./.env)`, `Read(./.env.*)`, `Read(./secrets/**)` deny rules block Claude's file tools and the file
  commands Claude Code recognises in Bash (`cat`, `head`, `tail`, `sed`, `tee`). They do not stop every
  program a shell can run: pair them with the sandbox.
- Bash argument patterns are fragile (`Bash(curl http://github.com/*)` does not cover every spelling). Deny
  network tools, use `WebFetch(domain:...)` for allowed hosts, and enable the sandbox network allowlist.
- `sandbox.enabled`, `sandbox.allowUnsandboxedCommands` (set `false` to forbid retrying outside the sandbox),
  `sandbox.network.allowedDomains`: OS-level sandbox for Bash (macOS, Linux, WSL2).
- `enableAllProjectMcpServers`: leave unset/false; approve servers with `enabledMcpjsonServers` or the prompt.
  In `claude -p`, Agent SDK and cloud sessions project servers load without a prompt: use
  `disabledMcpjsonServers` or `--strict-mcp-config` there.
- `.mcp.json` supports `${VAR}` and `${VAR:-default}` in `command`, `args`, `env`, `url`, `headers`.
- Hooks: a `PreToolUse` hook that exits with code 2 blocks the call even if an allow rule matches; deny and ask
  rules still apply whatever the hook returns.

Example hook that blocks force-pushes and reads of `.env` through the shell (`.claude/settings.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash",
        "hooks": [ { "type": "command", "command": "python3 .claude/hooks/guard_bash.py" } ] }
    ]
  }
}
```

```python
# .claude/hooks/guard_bash.py - reads the tool call as JSON on stdin; exit 2 blocks it, stderr goes to Claude
import json, re, sys
cmd = json.load(sys.stdin).get("tool_input", {}).get("command", "")
if re.search(r"git\s+push\b.*(--force\b|-f\b)", cmd) or re.search(r"(^|[\s/])\.env\b", cmd):
    print("Blocked by project policy: force-push or .env access", file=sys.stderr)
    sys.exit(2)
```

A hook is a guardrail, not a sandbox: a determined command can be rewritten to slip past a regex. Keep the
sandbox and deny rules as the hard boundary.

## Codex CLI (OpenAI Codex configuration reference)
- `~/.codex/config.toml`; project `.codex/config.toml` is loaded only for trusted projects
  (`[projects."<path>"] trust_level = "trusted"`); profiles are `$CODEX_HOME/<name>.config.toml`.
- `approval_policy`: `on-request`, `never`, or a `granular` table (`untrusted` is no longer supported;
  `on-failure` is deprecated).
- `sandbox_mode`: `read-only`, `workspace-write`, `danger-full-access`.
- `[sandbox_workspace_write] network_access = false` (default) keeps the sandbox offline; `writable_roots`
  adds writable paths.
- `[mcp_servers.<name>]`: `command`, `args`, `env`, or `url` + `bearer_token_env_var` / `http_headers`,
  `enabled_tools` / `disabled_tools`.
- Never combine `approval_policy = "never"` with `sandbox_mode = "danger-full-access"` outside a disposable VM.

## Gemini CLI (geminicli.com/docs, configuration reference)
Unpaid-tier and Google One users were moved from Gemini CLI to Antigravity CLI on 2026-06-18; Gemini CLI remains
for Gemini Code Assist Standard/Enterprise (check the project README for other access paths). Antigravity CLI
settings are not covered here (not verified).
- `~/.gemini/settings.json`, `.gemini/settings.json`, and a system file that overrides both.
- `general.defaultApprovalMode`: `default`, `auto_edit`, `plan`. YOLO mode is enabled only by a command-line
  flag; `security.disableYoloMode: true` blocks it.
- `tools.allowed`: tools that skip confirmation. `run_shell_command` there approves every shell command.
- `mcpServers.<name>.trust: true` bypasses all tool-call confirmations for that server; `includeTools` /
  `excludeTools` limit what a server exposes.
- `security.folderTrust.enabled` (default true) stops untrusted folders from loading their own settings.

## VS Code / GitHub Copilot agent mode (code.visualstudio.com: Copilot settings reference)
- `chat.tools.global.autoApprove` (default false) auto-approves every tool and disables critical protections.
- `chat.tools.terminal.autoApprove`: per-command rules; the default requires confirmation for commands such
  as `rm`, `curl` and `chmod`. Keep it narrow.
- MCP servers live in `.vscode/mcp.json` under `servers`.

## Cursor (cursor.com/docs: MCP)
- `.cursor/mcp.json` (project) and `~/.cursor/mcp.json` (global), `mcpServers` with `command`/`args`/`env` or
  `url`/`headers`; `${env:NAME}` interpolation in those fields.
- Keep terminal auto-run off or limited to an allowlist in Cursor's agent settings (configured in the app;
  the setting names are not covered by the audit script).
