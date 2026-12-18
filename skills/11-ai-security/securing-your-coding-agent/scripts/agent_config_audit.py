#!/usr/bin/env python3
"""Audit coding-agent configuration files in a project (and optionally a home directory) for risky settings.

Standard library only, Python 3.10+ (TOML is read with tomllib on 3.11+, with a small built-in reader on 3.10).
Offline: reads known config paths only, executes nothing, makes no network calls, never prints secret values.

  python agent_config_audit.py .                      # scan the current project
  python agent_config_audit.py . --home ~ --json      # also scan user-level configs
  python agent_config_audit.py repo --fail-on medium

Files read (project root / --home):
  Claude Code   .claude/settings.json, .claude/settings.local.json, .mcp.json   | ~/.claude/settings.json, ~/.claude.json
  Codex CLI     .codex/config.toml                                              | ~/.codex/config.toml, ~/.codex/*.config.toml
  Gemini CLI    .gemini/settings.json                                           | ~/.gemini/settings.json
  Cursor        .cursor/mcp.json                                                | ~/.cursor/mcp.json
  VS Code       .vscode/mcp.json, .vscode/settings.json
  Secret files  .env, .env.*, .envrc, *.pem, *.key, *.p12, *.pfx in the project root (presence only)

Rules:
  high    bypass-permissions       Claude Code permissions.defaultMode "bypassPermissions" (user file; medium in project
                                   files, which Claude Code v2.1.257+ ignores for this value)
  high    unrestricted-shell       allow rule "Bash" / "Bash(*)" / "PowerShell" / "PowerShell(*)"
  high    codex-no-guardrails      Codex approval_policy "never" with sandbox_mode "danger-full-access"
  high    gemini-shell-allowed     Gemini CLI tools.allowed contains "run_shell_command" (every shell command)
  high    vscode-global-autoapprove VS Code chat.tools.global.autoApprove true
  high    literal-secret           secret-looking env/header value written literally (medium in home files)
  high    plaintext-remote-mcp     MCP server URL uses http:// to a non-loopback host
  medium  broad-shell-allow        allow rule letting an interpreter run any code (e.g. "Bash(python *)"), a network or
                                   destructive command with wildcard args (e.g. "Bash(curl *)"), or a publish command
  medium  all-project-mcp-servers  enableAllProjectMcpServers true
  medium  skip-bypass-prompt       skipDangerousModePermissionPrompt true
  medium  codex-full-access        sandbox_mode "danger-full-access"
  medium  gemini-trusted-mcp       Gemini mcpServers.<name>.trust true (skips every confirmation for that server)
  medium  unpinned-mcp-package     MCP server launched with npx/uvx/pipx/bunx/dlx without an exact version, or :latest
  medium  secrets-not-denied       a .env-style file exists but no Claude Code Read deny/ask rule covers .env
  low     webfetch-allowed         bare WebFetch / WebFetch(domain:*) allow rule
  low     codex-never-approve      approval_policy "never" (sandboxed)
  low     codex-sandbox-network    [sandbox_workspace_write] network_access = true
  low     gemini-auto-edit         general.defaultApprovalMode "auto_edit"
  low     gemini-folder-trust-off  security.folderTrust.enabled false
  low     secret-file-in-workspace secret-looking file in the project root (name only)
  low     unparseable-config       a config file could not be parsed

Exit codes: 0 no finding at/above --fail-on, 1 findings at/above --fail-on, 2 usage error.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
import urllib.parse
from dataclasses import asdict, dataclass
from pathlib import Path

try:  # Python 3.11+
    import tomllib as _tomllib
except ModuleNotFoundError:  # Python 3.10
    _tomllib = None

SEVERITY = {"low": 1, "medium": 2, "high": 3}
MAX_BYTES = 10_000_000          # ~/.claude.json can be several MB
MAX_SERVERS = 500
SECRET_NAME_RE = re.compile(
    r"(token|secret|passw(or)?d|passphrase|api[_-]?key|apikey|access[_-]?key|private[_-]?key|credential|"
    r"authorization|(^|[_-])auth($|[_-])|(^|[_-])key$|cookie|session)", re.I)
REF_RE = re.compile(r"\$\{[^}]{1,200}\}|^\$[A-Za-z_][A-Za-z0-9_]{0,100}$|\{env:[^}]{1,200}\}")
PLACEHOLDER_RE = re.compile(r"^<[^>]{0,100}>$|your[_ -]|changeme|placeholder|^x{3,}$|\*{3,}|^(true|false|\d{1,6})$",
                            re.I)
NPM_PINNED_RE = re.compile(r"^(@[a-z0-9][\w.-]{0,213}/)?[a-z0-9][\w.-]{0,213}@v?\d+\.\d+\.\d+([-+][0-9A-Za-z.-]{1,64})?$",
                           re.I)
PY_PINNED_RE = re.compile(r"^[A-Za-z0-9][\w.\-\[\],]{0,213}(==|@)v?\d+(\.\d+){0,3}([.-]?[0-9A-Za-z]{1,32})?$")
NPX_VALUE_FLAGS = {"-p", "--package", "-c", "--call", "--registry", "--cache", "--userconfig"}
UVX_VALUE_FLAGS = {"--from", "--with", "-w", "--with-editable", "--with-requirements", "--python", "-p", "--index",
                   "--index-url", "--extra-index-url", "--default-index", "-c", "--constraints", "--directory",
                   "--cache-dir", "--python-preference", "--spec", "--pip-args", "--project"}
INTERPRETERS = {"python", "python3", "py", "node", "deno", "bun", "npx", "bunx", "uvx", "bash", "sh", "zsh", "pwsh",
                "powershell", "cmd", "perl", "ruby", "php", "eval", "env", "xargs"}
CODE_FLAGS = {"-c", "-e", "--eval", "-p", "--print", "/c", "-command", "-encodedcommand"}
RISKY_COMMANDS = {"curl", "wget", "nc", "ncat", "ssh", "scp", "rsync", "sudo", "rm", "docker", "kubectl", "aws",
                  "gcloud", "az", "gh", "chmod", "chown"}
PUBLISH_COMMANDS = {"git push", "npm publish", "twine upload", "cargo publish", "gh release"}
ENV_FILE_RE = re.compile(r"^\.env(\..+)?$|^\.envrc$", re.I)
ENV_TEMPLATE_RE = re.compile(r"\.(example|sample|template|dist|defaults?)$", re.I)
KEY_FILE_RE = re.compile(r"\.(pem|key|p12|pfx)$", re.I)


@dataclass
class Finding:
    severity: str
    rule: str
    file: str
    where: str
    message: str


# ---------------------------------------------------------------- parsing helpers

def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments and trailing commas outside strings (VS Code / Gemini settings are JSONC)."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    s = "".join(out)
    res: list[str] = []
    in_str = False
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_str:
            res.append(ch)
            if ch == "\\" and i + 1 < n:
                res.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            res.append(ch)
        elif ch == ",":
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "}]":
                i += 1
                continue
            res.append(ch)
        else:
            res.append(ch)
        i += 1
    return "".join(res)


def _split_outside_quotes(s: str, sep: str) -> list[str]:
    parts, buf, quote, depth, i = [], [], None, 0, 0
    while i < len(s):
        ch = s[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(s):
                buf.append(s[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "[{":
            depth += 1
            buf.append(ch)
        elif ch in "]}":
            depth -= 1
            buf.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _strip_toml_comment(line: str) -> str:
    quote, i = None, 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return line[:i]
        i += 1
    return line


def _open_brackets(s: str) -> int:
    """Net count of unclosed [ and { outside quoted strings."""
    depth, quote, i = 0, None, 0
    while i < len(s):
        ch = s[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        i += 1
    return depth


def _toml_key(raw: str) -> list[str]:
    keys = []
    for part in _split_outside_quotes(raw.strip(), "."):
        part = part.strip()
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
            part = part[1:-1]
        keys.append(part)
    return keys


def _toml_value(raw: str):
    v = raw.strip()
    if v.startswith('"') and v.endswith('"') and len(v) >= 2:
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v[1:-1]
    if v.startswith("'") and v.endswith("'") and len(v) >= 2:
        return v[1:-1]
    if v in ("true", "false"):
        return v == "true"
    if re.fullmatch(r"[+-]?\d[\d_]*", v):
        return int(v.replace("_", ""))
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        return [_toml_value(p) for p in _split_outside_quotes(inner, ",") if p.strip()] if inner else []
    if v.startswith("{") and v.endswith("}"):
        table: dict = {}
        for p in _split_outside_quotes(v[1:-1], ","):
            if "=" in p:
                k, _, val = p.partition("=")
                _set_nested(table, _toml_key(k), _toml_value(val))
        return table
    return v


def _set_nested(d: dict, keys: list[str], value) -> None:
    for k in keys[:-1]:
        nxt = d.setdefault(k, {})
        if not isinstance(nxt, dict):
            nxt = d[k] = {}
        d = nxt
    d[keys[-1]] = value


def mini_toml(text: str) -> dict:
    """Small TOML subset reader for Python 3.10: tables, dotted keys, strings, booleans, integers, arrays and
    inline tables (arrays may span lines). Not a validator; good enough to read agent configs."""
    root: dict = {}
    cur = root
    pending = ""
    for raw in text.splitlines():
        line = _strip_toml_comment(raw).strip()
        if pending:
            pending += " " + line
            if _open_brackets(pending) > 0:
                continue
            line, pending = pending, ""
        if not line:
            continue
        if line.startswith("[[") and line.endswith("]]"):
            keys = _toml_key(line[2:-2])
            parent = root
            for k in keys[:-1]:
                parent = parent.setdefault(k, {})
            arr = parent.setdefault(keys[-1], [])
            if isinstance(arr, list):
                cur = {}
                arr.append(cur)
            continue
        if line.startswith("[") and line.endswith("]") and "=" not in line.split("]")[0]:
            cur = root
            for k in _toml_key(line[1:-1]):
                nxt = cur.setdefault(k, {})
                if not isinstance(nxt, dict):
                    nxt = cur[k] = {}
                cur = nxt
            continue
        parts = _split_outside_quotes(line, "=")
        if len(parts) < 2:
            continue
        key, value = parts[0], "=".join(parts[1:])
        if _open_brackets(value) > 0:
            pending = line
            continue
        _set_nested(cur, _toml_key(key), _toml_value(value))
    return root


def load_toml(text: str) -> dict:
    if _tomllib is not None:
        return _tomllib.loads(text)
    return mini_toml(text)


# ---------------------------------------------------------------- rule helpers

def is_loopback(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_literal_secret(name: str, value) -> bool:
    if not isinstance(value, str) or not SECRET_NAME_RE.search(str(name)):
        return False
    v = value.strip()
    if len(v) < 8 or REF_RE.search(v) or PLACEHOLDER_RE.search(v):
        return False
    if re.fullmatch(r"(bearer|basic|token)\s+", v, re.I):
        return False
    return True


def _cmd_name(command: str) -> str:
    base = re.split(r"[\\/]", command.strip())[-1].lower()
    return re.sub(r"\.(cmd|exe|bat|ps1)$", "", base)


def _first_positional(args: list[str], value_flags: set[str]) -> tuple[str | None, dict]:
    flags: dict = {}
    skip = False
    for i, a in enumerate(args):
        if skip:
            skip = False
            continue
        if a == "--":
            return (args[i + 1] if i + 1 < len(args) else None), flags
        if a.startswith("-"):
            name, eq, val = a.partition("=")
            if name in value_flags:
                if eq:
                    flags[name] = val
                elif i + 1 < len(args):
                    flags[name] = args[i + 1]
                    skip = True
            continue
        return a, flags
    return None, flags


def unpinned_package(command: str, args: list[str]) -> str | None:
    """Return the unpinned package spec a runner would fetch, or None if pinned / not a package runner."""
    name = _cmd_name(command)
    args = [str(a) for a in args]
    if name in ("pnpm", "yarn") and args[:1] == ["dlx"]:
        name, args = "npx", args[1:]
    if name in ("npx", "bunx"):
        spec, flags = _first_positional(args, NPX_VALUE_FLAGS)
        spec = flags.get("--package") or flags.get("-p") or spec
        if not spec or spec.startswith((".", "/", "file:")) or re.match(r"^[A-Za-z]:[\\/]", spec):
            return None
        return None if NPM_PINNED_RE.match(spec) else spec
    if name in ("uvx", "pipx"):
        if name == "pipx":
            if args[:1] != ["run"]:
                return None
            args = args[1:]
        spec, flags = _first_positional(args, UVX_VALUE_FLAGS)
        spec = flags.get("--from") or flags.get("--spec") or spec
        if not spec:
            return None
        if spec.startswith("git+"):  # pinned only if the last path segment names a ref (@tag or @commit)
            return None if "@" in spec.rsplit("/", 1)[-1] else spec
        if spec.startswith((".", "/", "file:")) or re.match(r"^[A-Za-z]:[\\/]", spec):
            return None
        return None if PY_PINNED_RE.match(spec) else spec
    if name in ("docker", "podman"):
        for a in args:
            if a.endswith(":latest"):
                return a
    return None


class Auditor:
    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self.files: list[str] = []
        self.claude_secret_rules = False
        self.claude_settings_seen = False

    def add(self, sev: str, rule: str, file: str, where: str, msg: str) -> None:
        self.findings.append(Finding(sev, rule, file, where, msg))

    def read(self, path: Path, label: str):
        """Return parsed content, or None (missing / unreadable; unreadable is reported)."""
        if not path.is_file():
            return None
        try:
            if path.stat().st_size > MAX_BYTES:
                self.add("low", "unparseable-config", label, "", f"larger than {MAX_BYTES} bytes; skipped")
                return None
            text = path.read_text(encoding="utf-8-sig")
            data = load_toml(text) if path.suffix == ".toml" else json.loads(strip_jsonc(text))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            self.add("low", "unparseable-config", label, "", f"could not parse ({exc.__class__.__name__}); review by hand")
            return None
        self.files.append(label)
        return data

    # ---- MCP server entries (all clients)
    def mcp_servers(self, servers, label: str, prefix: str, home: bool, gemini: bool = False) -> None:
        if not isinstance(servers, dict):
            return
        for count, (name, cfg) in enumerate(servers.items()):
            if count >= MAX_SERVERS or not isinstance(cfg, dict):
                continue
            where = f"{prefix}.{name}"
            cmd = cfg.get("command")
            args = cfg.get("args") if isinstance(cfg.get("args"), list) else []
            if isinstance(cmd, str) and cmd.strip():
                parts = cmd.split() if not args and " " in cmd.strip() else [cmd]
                spec = unpinned_package(parts[0], parts[1:] + args)
                if spec:
                    self.add("medium", "unpinned-mcp-package", label, where,
                             f"launches {spec[:80]!r} without an exact version; every start may run new code")
            for key in ("url", "httpUrl", "serverUrl"):
                url = cfg.get(key)
                if isinstance(url, str) and url.lower().startswith("http://") and not REF_RE.search(url):
                    try:
                        host = urllib.parse.urlsplit(url).hostname or ""
                    except ValueError:
                        host = ""
                    if not is_loopback(host):
                        self.add("high", "plaintext-remote-mcp", label, f"{where}.{key}",
                                 "remote MCP server over plain http://; tokens and tool data travel unencrypted")
            for block in ("env", "headers", "http_headers"):
                values = cfg.get(block)
                if isinstance(values, dict):
                    for k, v in values.items():
                        if is_literal_secret(k, v):
                            self.add("medium" if home else "high", "literal-secret", label, f"{where}.{block}.{k}",
                                     "secret written literally (value not shown); reference an environment "
                                     "variable instead and rotate it if this file was ever shared")
            if gemini and cfg.get("trust") is True:
                self.add("medium", "gemini-trusted-mcp", label, f"{where}.trust",
                         "trust: true skips every tool-call confirmation for this server")

    # ---- Claude Code settings
    def claude_settings(self, data, label: str, user_file: bool) -> None:
        if not isinstance(data, dict):
            return
        self.claude_settings_seen = True
        perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
        if perms.get("defaultMode") == "bypassPermissions":
            if user_file:
                self.add("high", "bypass-permissions", label, "permissions.defaultMode",
                         "bypassPermissions skips all permission prompts; use it only inside a disposable container/VM")
            else:
                self.add("medium", "bypass-permissions", label, "permissions.defaultMode",
                         "bypassPermissions in a project file (ignored by Claude Code v2.1.257+, honoured by older "
                         "versions); remove it")
        if data.get("skipDangerousModePermissionPrompt") is True:
            self.add("medium", "skip-bypass-prompt", label, "skipDangerousModePermissionPrompt",
                     "removes the confirmation before entering bypassPermissions mode")
        if data.get("enableAllProjectMcpServers") is True:
            self.add("medium", "all-project-mcp-servers", label, "enableAllProjectMcpServers",
                     "auto-approves every server a repository's .mcp.json declares; approve servers by name instead")
        for kind in ("deny", "ask"):
            rules = perms.get(kind)
            if isinstance(rules, list) and any(isinstance(r, str) and r.startswith("Read(") and ".env" in r
                                               for r in rules):
                self.claude_secret_rules = True
        allow = perms.get("allow") if isinstance(perms.get("allow"), list) else []
        for rule in allow:
            if not isinstance(rule, str):
                continue
            r = rule.strip()
            if r in ("Bash", "Bash(*)", "PowerShell", "PowerShell(*)"):
                self.add("high", "unrestricted-shell", label, f"permissions.allow[{r}]",
                         "pre-approves every shell command; any prompt injection becomes code execution")
                continue
            m = re.fullmatch(r"(Bash|PowerShell)\((.{1,500})\)", r)
            if m:
                tokens = m.group(2).replace(":*", " *").split()
                words = [t for t in tokens if t != "*"]
                prog = _cmd_name(words[0]) if words else ""
                wild = "*" in m.group(2)
                arbitrary_code = prog in INTERPRETERS and (
                    len(words) == 1 or (len(words) > 1 and words[1].lower() in CODE_FLAGS))
                if arbitrary_code or (prog in RISKY_COMMANDS and wild) or " ".join(words[:2]) in PUBLISH_COMMANDS:
                    self.add("medium", "broad-shell-allow", label, f"permissions.allow[{r[:80]}]",
                             "pre-approves a command that can run arbitrary code, reach the network, delete or "
                             "publish; ask for it each time or run inside a sandbox")
            elif r in ("WebFetch", "WebFetch(domain:*)"):
                self.add("low", "webfetch-allowed", label, f"permissions.allow[{r}]",
                         "pre-approves fetching any URL (an exfiltration and injection channel)")
        env = data.get("env")
        if isinstance(env, dict):
            for k, v in env.items():
                if is_literal_secret(k, v):
                    self.add("medium" if user_file else "high", "literal-secret", label, f"env.{k}",
                             "secret written literally in settings (value not shown); use apiKeyHelper or the shell "
                             "environment, and rotate it if this file was committed")

    # ---- Codex CLI
    def codex(self, data, label: str, home: bool, base: dict | None = None) -> None:
        if not isinstance(data, dict):
            return
        tables = [("", {**(base or {}), **data})]
        profiles = data.get("profiles")
        if isinstance(profiles, dict):
            for name, prof in profiles.items():
                if isinstance(prof, dict):
                    tables.append((f"profiles.{name}.", {**(base or {}), **data, **prof}))
        for prefix, t in tables:
            approval, sandbox = t.get("approval_policy"), t.get("sandbox_mode")
            if approval == "never" and sandbox == "danger-full-access":
                self.add("high", "codex-no-guardrails", label, f"{prefix}approval_policy",
                         "never asks and has no sandbox: the agent runs anything with your full user rights")
            elif sandbox == "danger-full-access":
                self.add("medium", "codex-full-access", label, f"{prefix}sandbox_mode",
                         "no filesystem or network sandbox; use workspace-write")
            elif approval == "never":
                self.add("low", "codex-never-approve", label, f"{prefix}approval_policy",
                         "never asks for approval; acceptable only for sandboxed, non-interactive runs")
        sww = data.get("sandbox_workspace_write")
        if isinstance(sww, dict) and sww.get("network_access") is True:
            self.add("low", "codex-sandbox-network", label, "sandbox_workspace_write.network_access",
                     "network access inside the sandbox lets injected instructions exfiltrate data")
        self.mcp_servers(data.get("mcp_servers"), label, "mcp_servers", home)

    # ---- Gemini CLI
    def gemini(self, data, label: str, home: bool) -> None:
        if not isinstance(data, dict):
            return
        general = data.get("general") if isinstance(data.get("general"), dict) else {}
        tools = data.get("tools") if isinstance(data.get("tools"), dict) else {}
        security = data.get("security") if isinstance(data.get("security"), dict) else {}
        if general.get("defaultApprovalMode") == "auto_edit":
            self.add("low", "gemini-auto-edit", label, "general.defaultApprovalMode",
                     "file edits are applied without confirmation; review diffs before committing")
        allowed = tools.get("allowed")
        if isinstance(allowed, list) and "run_shell_command" in allowed:
            self.add("high", "gemini-shell-allowed", label, "tools.allowed",
                     "run_shell_command without a command prefix skips confirmation for every shell command")
        folder = security.get("folderTrust") if isinstance(security.get("folderTrust"), dict) else {}
        if folder.get("enabled") is False:
            self.add("low", "gemini-folder-trust-off", label, "security.folderTrust.enabled",
                     "folder trust is off: untrusted repositories can load their own settings and MCP servers")
        self.mcp_servers(data.get("mcpServers"), label, "mcpServers", home, gemini=True)

    # ---- VS Code
    def vscode_settings(self, data, label: str) -> None:
        if isinstance(data, dict) and data.get("chat.tools.global.autoApprove") is True:
            self.add("high", "vscode-global-autoapprove", label, "chat.tools.global.autoApprove",
                     "auto-approves every agent tool call, including terminal commands")

    # ---- secret-looking files in the project root
    def secret_files(self, root: Path) -> bool:
        env_found = False
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name)[:5000]
        except OSError:
            return False
        for p in entries:
            name = p.name
            is_env = bool(ENV_FILE_RE.match(name)) and not ENV_TEMPLATE_RE.search(name)
            if (is_env or KEY_FILE_RE.search(name)) and (p.is_file() or p.is_symlink()):
                env_found = env_found or is_env
                self.add("low", "secret-file-in-workspace", f"project:{name}", "",
                         "secret-looking file in the agent's workspace (contents not read); keep secrets outside "
                         "the project or deny reads of it")
        return env_found


def audit(project: Path, home: Path | None) -> Auditor:
    a = Auditor()

    def p(rel: str) -> tuple[Path, str]:
        return project / rel, f"project:{rel}"

    for rel in (".claude/settings.json", ".claude/settings.local.json"):
        path, label = p(rel)
        a.claude_settings(a.read(path, label), label, user_file=False)
    for rel, key in ((".mcp.json", "mcpServers"), (".cursor/mcp.json", "mcpServers"), (".vscode/mcp.json", "servers")):
        path, label = p(rel)
        data = a.read(path, label)
        if isinstance(data, dict):
            a.mcp_servers(data.get(key), label, key, home=False)
    path, label = p(".codex/config.toml")
    a.codex(a.read(path, label), label, home=False)
    path, label = p(".gemini/settings.json")
    a.gemini(a.read(path, label), label, home=False)
    path, label = p(".vscode/settings.json")
    a.vscode_settings(a.read(path, label), label)

    if home is not None:
        h = lambda rel: (home / rel, f"home:{rel}")  # noqa: E731
        path, label = h(".claude/settings.json")
        a.claude_settings(a.read(path, label), label, user_file=True)
        path, label = h(".claude.json")
        data = a.read(path, label)
        if isinstance(data, dict):
            a.mcp_servers(data.get("mcpServers"), label, "mcpServers", home=True)
            projects = data.get("projects")
            if isinstance(projects, dict):
                for i, (proj, cfg) in enumerate(projects.items()):
                    if i < MAX_SERVERS and isinstance(cfg, dict):
                        a.mcp_servers(cfg.get("mcpServers"), label, f"projects[{proj}].mcpServers", home=True)
        path, label = h(".codex/config.toml")
        base = a.read(path, label)
        a.codex(base, label, home=True)
        codex_dir = home / ".codex"
        if codex_dir.is_dir():
            for prof in sorted(codex_dir.glob("*.config.toml"))[:50]:
                label = f"home:.codex/{prof.name}"
                a.codex(a.read(prof, label), label, home=True,
                        base={k: v for k, v in (base or {}).items() if k in ("approval_policy", "sandbox_mode")})
        path, label = h(".gemini/settings.json")
        a.gemini(a.read(path, label), label, home=True)
        path, label = h(".cursor/mcp.json")
        data = a.read(path, label)
        if isinstance(data, dict):
            a.mcp_servers(data.get("mcpServers"), label, "mcpServers", home=True)

    env_found = a.secret_files(project)
    if env_found and a.claude_settings_seen and not a.claude_secret_rules:
        a.add("medium", "secrets-not-denied", "project:.claude/settings.json", "permissions.deny",
              'a .env-style file is in the workspace but no Read deny rule covers it; add "Read(./.env)" and '
              '"Read(./.env.*)" to permissions.deny')
    a.findings.sort(key=lambda f: (-SEVERITY[f.severity], f.file, f.where, f.rule))
    return a


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("project", nargs="?", default=".", help="project directory (default: current directory)")
    parser.add_argument("--home", metavar="DIR", help="also audit user-level configs under DIR (e.g. ~)")
    parser.add_argument("--fail-on", choices=list(SEVERITY), default="high")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    project = Path(args.project).expanduser()
    if not project.is_dir():
        print(f"error: {project} is not a directory", file=sys.stderr)
        return 2
    home = None
    if args.home:
        home = Path(args.home).expanduser()
        if not home.is_dir():
            print(f"error: --home {home} is not a directory", file=sys.stderr)
            return 2
    a = audit(project, home)
    failing = [f for f in a.findings if SEVERITY[f.severity] >= SEVERITY[args.fail_on]]
    if args.json:
        print(json.dumps({"project": project.as_posix(), "home": home.as_posix() if home else None,
                          "files_scanned": a.files, "findings": [asdict(f) for f in a.findings],
                          "failing": len(failing)}, indent=2))
    else:
        for f in a.findings:
            where = f" [{f.where}]" if f.where else ""
            print(f"{f.severity.upper():6} {f.rule:26} {f.file}{where}: {f.message}")
        print(f"{len(a.files)} config file(s) read, {len(a.findings)} finding(s), "
              f"{len(failing)} at or above '{args.fail_on}'")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
