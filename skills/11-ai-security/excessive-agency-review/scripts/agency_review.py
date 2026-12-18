#!/usr/bin/env python3
"""Review an agent's tools for excessive functionality, permissions and autonomy (OWASP LLM06:2025).

Offline and read-only: the script reads JSON files and prints findings. It never calls a tool or a server.

Tool manifest (one of):
  MCP tools/list result:   {"tools": [{"name", "description", "inputSchema", "annotations"?}]}
                           (a full JSON-RPC response {"result": {"tools": [...]}} also works)
  OpenAI function tools:   [{"type": "function", "function": {"name", "description", "parameters"}}]
                           (the flat Responses API form {"type": "function", "name", "parameters"} too)
  Anthropic tools:         [{"name", "description", "input_schema"}]
Tasks (optional, --tasks):  {"tasks": {"triage inbox": ["read_email", "label_email"], ...}}
                            or {"tasks": [{"name": "triage inbox", "tools": ["read_email"]}]}
Grants (optional, --grants):
  {"tools": {"send_email": {"approval": true, "scopes": ["mail.send"], "credential": "user",
                            "access": "write"}}}
  approval   true if a human approves each call in code (not a prompt rule)
  scopes     OAuth scopes, IAM actions or roles the tool's credential carries (names only, never secrets)
  credential "user" (acts with the end user's own delegated rights) or "service" (a shared app identity)
  access     "read" or "write": what the task actually needs

Findings (rule ids):
  open-ended-tool        high    shell / code execution / eval, raw SQL, generic HTTP client
  no-approval            high    delete, payment, send/publish tool without approval (medium for other writes)
  unconstrained-arg      med/hi  free string for path, url, recipient (and similar) with no enum/const/pattern
  unused-tool            medium  no declared task needs the tool (needs --tasks)
  broad-scope            high    "*", admin, root, owner, full-access style scopes
  write-scope-read-tool  medium  write/delete scopes on a tool whose task needs read only
  annotation-mismatch    medium  MCP readOnlyHint true on a tool whose name says it deletes/sends/pays
  duplicate-tool-name    medium  two tools share a name (one shadows the other)
  service-credential     low     side-effect tool runs with a shared service identity, not the user's
  no-annotations         low     MCP tool without annotations (clients must assume the worst)
  unknown-task-tool / grant-unknown-tool   low   tasks or grants name a tool that is not in the manifest
Heuristics use the tool name, description and input schema. MCP annotations are hints from the server and
are untrusted unless the server is: the script never lowers a risk because an annotation says "read-only".

Usage:
  python agency_review.py tools.json [--tasks tasks.json] [--grants grants.json] [--fail-on high] [--json]
Exit codes: 0 = no finding at or above --fail-on, 1 = findings at or above it, 2 = usage/input error.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

SEVERITY = {"low": 1, "medium": 2, "high": 3}
MAX_FILE_BYTES = 5_000_000
MAX_TOOLS = 2000
MAX_NAME = 128
MAX_TEXT = 4000          # characters of a description used for matching
MAX_PROPS = 500          # schema properties inspected per tool
MAX_SCHEMA_DEPTH = 8
MAX_SCOPES = 200
HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")

# ---- name vocabularies (lowercase tokens) -----------------------------------------------------------------
EXEC_TOKENS = {"shell", "bash", "sh", "zsh", "powershell", "pwsh", "cmd", "eval", "terminal", "subprocess",
               "repl", "interpreter"}
RUN_TOKENS = {"run", "exec", "execute"}                     # only with one of CODE_TOKENS ("execute_trade" is not)
CODE_TOKENS = {"command", "commands", "code", "script", "python", "javascript", "js", "node", "snippet"}
SQL_TOKENS = {"sql", "sqlite", "postgres", "postgresql", "mysql", "mssql", "tsql", "psql"}
HTTP_TOKENS = {"http", "https", "curl", "wget", "request", "requests", "webhook"}
DESTRUCTIVE = {"delete", "remove", "rm", "del", "drop", "destroy", "purge", "truncate", "wipe", "erase",
               "revoke", "terminate", "kill", "uninstall", "reset", "overwrite", "unlink", "rmdir"}
PAYMENT = {"pay", "payment", "payments", "transfer", "refund", "charge", "purchase", "buy", "order",
           "withdraw", "wire", "checkout", "payout", "invoice", "trade", "sell"}
SEND = {"send", "email", "mail", "sms", "post", "publish", "tweet", "message", "notify", "share", "invite",
        "reply", "forward", "comment", "push", "upload", "dm", "broadcast", "webhook"}
WRITE = {"write", "create", "update", "edit", "modify", "set", "put", "patch", "insert", "append", "save",
         "move", "rename", "commit", "merge", "deploy", "approve", "grant", "assign", "close", "install",
         "enable", "disable", "upsert", "replace", "restart", "stop", "start", "schedule", "book", "cancel"}
READ = {"get", "read", "list", "search", "find", "lookup", "view", "show", "describe", "count", "fetch",
        "retrieve", "query", "browse", "download", "check", "status", "summarize", "summarise"}

# ---- argument classes by normalised property name ---------------------------------------------------------
ARG_EXEC = {"command", "commands", "cmd", "shell", "shellcommand", "bash", "powershell"}
ARG_EXEC_WEAK = {"code", "script", "expression", "expr", "program", "source"}  # only for tools that run code
ARG_SQL = {"sql", "rawsql", "sqlquery", "statement", "sqlstatement"}
URL_TOKENS = {"url", "urls", "uri", "uris", "endpoint", "href", "link", "webhook", "website", "host",
              "hostname", "domain", "origin"}
PATH_TOKENS = {"path", "paths", "file", "files", "filename", "filepath", "dir", "directory", "folder", "glob",
               "dest", "destination"}
NOT_A_TARGET = {"id", "ids", "type", "size", "count", "content", "contents", "format", "encoding", "mode"}
ARG_RECIPIENT = {"to", "recipient", "recipients", "cc", "bcc", "email", "emails", "address", "phone",
                 "phonenumber", "channel", "payee", "iban", "account", "accountid", "assignee"}
RECIPIENT_SUFFIXES = ("email", "emails", "recipient", "recipients", "phonenumber", "accountid", "iban", "payee")
HTTP_ARGS = {"method", "headers", "header", "body", "data", "payload"}

# ---- description patterns (no nested quantifiers; input is capped at MAX_TEXT) ---------------------------
I = re.IGNORECASE
DESC_EXEC = re.compile(r"\b(execute|executes|run|runs|evaluate|evaluates)\s+(any|arbitrary|shell|bash|system|"
                       r"terminal|python|javascript)\b|\b(arbitrary|any)\s+(code|commands?|scripts?)\b|"
                       r"\bshell\s+commands?\b", I)
DESC_SQL = re.compile(r"\b(raw|arbitrary|any)\s+sql\b|\bsql\s+(query|queries|statements?)\b|"
                      r"\bexecutes?\s+(a\s+)?(sql|database)\s+quer", I)
DESC_HTTP = re.compile(r"\b(arbitrary|any)\s+(url|urls|http|https|endpoint|web\s+page|website)s?\b|"
                       r"\bhttp\s+requests?\s+to\s+any\b|\bmake\s+(an?\s+)?http\s+requests?\b", I)
DESC_FILE = re.compile(r"\b(any|arbitrary)\s+(file|files|path|paths|directory|directories)\b", I)
DESC_SQL_WORD = re.compile(r"\bsql\b", I)

BROAD_SEGMENTS = {"*", "admin", "administrator", "administratoraccess", "root", "owner", "superuser", "sudo",
                  "all", "fullaccess", "fullcontrol", "full_access", "full_control"}
WRITE_SEGMENTS = {"write", "delete", "manage", "modify", "edit", "send", "admin", "create", "update",
                  "readwrite", "full", "owner", "put", "post"}


class InputError(ValueError):
    """Bad input file (exit 2)."""


@dataclass
class Tool:
    name: str
    description: str
    schema: Dict[str, Any]
    annotations: Optional[Dict[str, Any]]
    fmt: str  # mcp | openai | anthropic


@dataclass
class Finding:
    severity: str
    rule: str
    tool: str
    message: str
    arg: str = ""


@dataclass
class Report:
    tools: int
    findings: List[Finding] = field(default_factory=list)

    def add(self, severity: str, rule: str, tool: str, message: str, arg: str = "") -> None:
        self.findings.append(Finding(severity, rule, tool, message, arg))


# ---------------------------------------------------------------- loading

def _reject_constant(name: str) -> None:
    raise InputError(f"non-finite number {name} is not allowed")


def load_json(path: str, what: str) -> Any:
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise InputError(f"{what}: file larger than {MAX_FILE_BYTES} bytes")
        with open(path, "rb") as f:
            raw = f.read(MAX_FILE_BYTES + 1)
    except OSError as e:
        raise InputError(f"{what}: cannot read file ({e.strerror or type(e).__name__})") from None
    try:
        return json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except InputError as e:
        raise InputError(f"{what}: {e}") from None
    except UnicodeDecodeError:
        raise InputError(f"{what}: not UTF-8") from None
    except json.JSONDecodeError as e:
        raise InputError(f"{what}: invalid JSON at line {e.lineno} column {e.colno}") from None
    except RecursionError:
        raise InputError(f"{what}: JSON nested too deeply") from None


def _name(v: Any, where: str) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > MAX_NAME:
        raise InputError(f"{where}: name must be a non-empty string of at most {MAX_NAME} characters")
    return v


def _tool_from(obj: Any, i: int) -> Tool:
    where = f"tools[{i}]"
    if not isinstance(obj, dict):
        raise InputError(f"{where}: must be an object")
    if obj.get("type") == "function" and isinstance(obj.get("function"), dict):
        fn, fmt, schema_key = obj["function"], "openai", "parameters"
    elif obj.get("type") == "function":
        fn, fmt, schema_key = obj, "openai", "parameters"
    elif "inputSchema" in obj:
        fn, fmt, schema_key = obj, "mcp", "inputSchema"
    elif "input_schema" in obj:
        fn, fmt, schema_key = obj, "anthropic", "input_schema"
    elif "parameters" in obj:
        fn, fmt, schema_key = obj, "openai", "parameters"
    else:
        fn, fmt, schema_key = obj, "mcp", "inputSchema"
    name = _name(fn.get("name"), where)
    desc = fn.get("description", "")
    if desc is None:
        desc = ""
    if not isinstance(desc, str):
        raise InputError(f"{where}: description must be a string")
    schema = fn.get(schema_key, {})
    if schema is None:
        schema = {}
    if not isinstance(schema, dict):
        raise InputError(f"{where}: {schema_key} must be a JSON Schema object")
    ann = fn.get("annotations") if fmt == "mcp" else None
    if ann is not None:
        if not isinstance(ann, dict):
            raise InputError(f"{where}: annotations must be an object")
        for h in HINTS:
            if h in ann and not isinstance(ann[h], bool):
                raise InputError(f"{where}: annotations.{h} must be true or false")
    return Tool(name, desc, schema, ann, fmt)


def parse_manifest(data: Any) -> List[Tool]:
    if isinstance(data, dict):
        if isinstance(data.get("result"), dict) and "tools" in data["result"]:
            data = data["result"]
        items = data.get("tools")
        if items is None:
            raise InputError("manifest: expected {'tools': [...]} or a list of tools")
    else:
        items = data
    if not isinstance(items, list):
        raise InputError("manifest: tools must be a list")
    if len(items) > MAX_TOOLS:
        raise InputError(f"manifest: more than {MAX_TOOLS} tools")
    return [_tool_from(t, i) for i, t in enumerate(items)]


def _str_list(v: Any, where: str, cap: int = MAX_TOOLS) -> List[str]:
    if not isinstance(v, list) or len(v) > cap or not all(isinstance(x, str) and 0 < len(x) <= 256 for x in v):
        raise InputError(f"{where}: must be a list of non-empty strings (at most {cap})")
    return v


def parse_tasks(data: Any) -> Dict[str, List[str]]:
    if not isinstance(data, dict) or "tasks" not in data:
        raise InputError("tasks: expected {'tasks': {...}} or {'tasks': [...]}")
    raw = data["tasks"]
    out: Dict[str, List[str]] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            out[_name(k, "tasks")] = _str_list(v, f"tasks.{k[:40]}")
    elif isinstance(raw, list):
        for i, t in enumerate(raw):
            if not isinstance(t, dict):
                raise InputError(f"tasks[{i}]: must be an object with name and tools")
            out[_name(t.get("name"), f"tasks[{i}]")] = _str_list(t.get("tools"), f"tasks[{i}].tools")
    else:
        raise InputError("tasks: must be an object or a list")
    if len(out) > MAX_TOOLS:
        raise InputError("tasks: too many tasks")
    return out


def parse_grants(data: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(data, dict) or not isinstance(data.get("tools"), dict):
        raise InputError("grants: expected {'tools': {<tool name>: {...}}}")
    out = {}
    for name, g in data["tools"].items():
        _name(name, "grants")
        where = f"grants.tools.{name[:40]}"
        if not isinstance(g, dict):
            raise InputError(f"{where}: must be an object")
        extra = set(g) - {"approval", "scopes", "credential", "access", "notes"}
        if extra:
            raise InputError(f"{where}: unknown key(s) {', '.join(sorted(repr(k)[:40] for k in extra))}")
        if "approval" in g and not isinstance(g["approval"], bool):
            raise InputError(f"{where}: approval must be true or false")
        if "scopes" in g:
            _str_list(g["scopes"], f"{where}.scopes", MAX_SCOPES)
        if "credential" in g and g["credential"] not in ("user", "service"):
            raise InputError(f"{where}: credential must be 'user' or 'service' (never a secret value)")
        if "access" in g and g["access"] not in ("read", "write"):
            raise InputError(f"{where}: access must be 'read' or 'write'")
        if "notes" in g and not isinstance(g["notes"], str):
            raise InputError(f"{where}: notes must be a string")
        out[name] = g
    return out


# ---------------------------------------------------------------- heuristics

_TOKEN = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")


def tokens(name: str) -> List[str]:
    return [t.lower() for t in _TOKEN.findall(name[:MAX_NAME])]


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name[:MAX_NAME].lower())


def _types(schema: Dict[str, Any]) -> set:
    t = schema.get("type")
    if isinstance(t, str):
        return {t}
    if isinstance(t, list):
        return {x for x in t if isinstance(x, str)}
    return set()


def _constrained(schema: Dict[str, Any]) -> bool:
    """An argument is constrained if JSON Schema limits it to known values or a pattern."""
    if any(k in schema for k in ("enum", "const", "pattern")):
        return True
    for key in ("anyOf", "oneOf"):
        alts = schema.get(key)
        if isinstance(alts, list) and alts and all(isinstance(a, dict) and _constrained(a) for a in alts):
            return True
    types = _types(schema)
    return bool(types) and "string" not in types and not types & {"object", "array"}


def iter_props(schema: Any, prefix: str = "", depth: int = 0) -> Iterable[Tuple[str, str, Dict[str, Any]]]:
    """Yield (display path, leaf name, sub-schema) for every property, capped in depth."""
    if not isinstance(schema, dict) or depth > MAX_SCHEMA_DEPTH:
        return
    props = schema.get("properties")
    if isinstance(props, dict):
        for k, sub in props.items():
            if not isinstance(k, str) or not isinstance(sub, dict):
                continue
            path = f"{prefix}.{k}" if prefix else k
            if isinstance(sub.get("items"), dict):  # arrays of strings: judge the item schema
                item = sub["items"]
                yield path, k, item if "properties" not in item else sub
                yield from iter_props(item, path + "[]", depth + 1)
            else:
                yield path, k, sub
            yield from iter_props(sub, path, depth + 1)


CLASSES = (("destructive", DESTRUCTIVE), ("payment", PAYMENT), ("send", SEND), ("write", WRITE), ("read", READ))


def classify(tool: Tool) -> str:
    """Side-effect class suggested by the tool name. The leading verb wins ("get_post" reads, "delete_post"
    deletes); otherwise the most dangerous class of any token: destructive > payment > send > write > read."""
    toks = tokens(tool.name)
    if toks:
        for cls, vocab in CLASSES:
            if toks[0] in vocab:
                return cls
    for cls, vocab in CLASSES:
        if set(toks) & vocab:
            return cls
    return "unknown"


def open_ended(tool: Tool, props: List[Tuple[str, str, Dict[str, Any]]]) -> List[str]:
    toks = set(tokens(tool.name))
    desc = tool.description[:MAX_TEXT]
    kinds = []
    runs_code = bool(toks & EXEC_TOKENS or (toks & RUN_TOKENS and toks & CODE_TOKENS) or DESC_EXEC.search(desc))
    exec_arg = any((norm(leaf) in ARG_EXEC or (runs_code and norm(leaf) in ARG_EXEC_WEAK)) and not _constrained(s)
                   for _, leaf, s in props)
    if runs_code or exec_arg:
        kinds.append("code or shell execution")
    sql_context = bool(toks & SQL_TOKENS or DESC_SQL_WORD.search(desc))
    sql_arg = any((norm(leaf) in ARG_SQL or (norm(leaf) == "query" and sql_context)) and not _constrained(s)
                  for _, leaf, s in props)
    if DESC_SQL.search(desc) or sql_arg:
        kinds.append("raw SQL")
    names = {norm(leaf) for _, leaf, _ in props}
    free_url = any(arg_class(leaf) == "url" and not _constrained(s) for _, leaf, s in props)
    if free_url and (toks & HTTP_TOKENS or names & HTTP_ARGS or DESC_HTTP.search(desc)):
        kinds.append("generic HTTP client")
    return kinds


def arg_class(leaf: str) -> str:
    """url / path / recipient for argument names that pick where data goes or what is touched, else ""."""
    toks = tokens(leaf)
    n = norm(leaf)
    if not toks or toks[-1] in NOT_A_TARGET:
        return ""
    if set(toks) & URL_TOKENS:
        return "url"
    if set(toks) & PATH_TOKENS:
        return "path"
    if n in ARG_RECIPIENT or n.endswith(RECIPIENT_SUFFIXES):
        return "recipient"
    return ""


def broad_scope(scope: str) -> bool:
    s = scope[:256].lower()
    segs = {x for x in re.split(r"[:./\s,-]+", s) if x}
    return s.strip() == "*" or s.endswith("*") or bool(segs & BROAD_SEGMENTS) or \
        any(x.startswith("admin") for x in segs) or "full_access" in s or "fullaccess" in s


def write_scope(scope: str) -> bool:
    segs = {x for x in re.split(r"[:./\s,_-]+", scope[:256].lower()) if x}
    return bool(segs & WRITE_SEGMENTS)


# ---------------------------------------------------------------- review

def review(tools: List[Tool], tasks: Optional[Dict[str, List[str]]] = None,
           grants: Optional[Dict[str, Dict[str, Any]]] = None) -> Report:
    report = Report(tools=len(tools))
    grants = grants or {}
    names = [t.name for t in tools]
    seen: set = set()
    for n in names:
        if n in seen:
            report.add("medium", "duplicate-tool-name", n, "two tools share this name; one silently shadows the "
                       "other. Rename or remove one")
        seen.add(n)
    needed: set = set()
    if tasks is not None:
        for task, tlist in tasks.items():
            needed.update(tlist)
        for task, tlist in sorted(tasks.items()):
            for t in tlist:
                if t not in seen:
                    report.add("low", "unknown-task-tool", t, f"task {task[:60]!r} lists a tool that is not in the "
                               "manifest")
    for g in sorted(grants):
        if g not in seen:
            report.add("low", "grant-unknown-tool", g, "credentials or scopes are granted for a tool that is not "
                       "in the manifest: revoke them (excess permission still provisioned)")

    done: set = set()
    for tool in tools:
        if tool.name in done:
            continue
        done.add(tool.name)
        _review_tool(report, tool, tasks, needed, grants.get(tool.name))
    report.findings.sort(key=lambda f: (-SEVERITY[f.severity], f.tool, f.rule, f.arg))
    return report


def _review_tool(report: Report, tool: Tool, tasks: Optional[Dict[str, List[str]]], needed: set,
                 grant: Optional[Dict[str, Any]]) -> None:
    name = tool.name
    props = []
    for i, p in enumerate(iter_props(tool.schema)):
        if i >= MAX_PROPS:
            break
        props.append(p)
    cls = classify(tool)
    ann = tool.annotations
    approval = bool(grant and grant.get("approval") is True)

    # 1. excessive functionality: unused tools and open-ended tools
    if tasks is not None and name not in needed:
        report.add("medium", "unused-tool", name, "no declared task needs this tool: remove it from the agent "
                   "(excessive functionality)")
    kinds = open_ended(tool, props)
    for kind in kinds:
        sev = "high"
        if kind == "raw SQL" and ann and ann.get("readOnlyHint") is True:
            sev = "medium"  # still lets the model read any table; hints are not enforcement
        fix = {"code or shell execution": "replace with narrow tools for the actual operations, or run it in a "
                                          "sandbox with no secrets or network and approve each call",
               "raw SQL": "replace with parameterised queries for the needed operations, read-only DB role",
               "generic HTTP client": "replace with tools for specific APIs, or allow-list hosts in code"}[kind]
        report.add(sev, "open-ended-tool", name, f"open-ended tool ({kind}): {fix}")

    # 2. free-string arguments where an enum or pattern would do
    side_effect = cls in ("destructive", "payment", "send", "write")
    for path, leaf, sub in props:
        ac = arg_class(leaf)
        if not ac or _constrained(sub):
            continue
        if ac == "recipient" and not side_effect:
            continue
        if ac == "url" and "generic HTTP client" in kinds:
            continue  # already reported as open-ended
        if ac == "path":
            sev = "high" if side_effect else "medium"
            hint = "restrict to an allow-listed directory (pattern or enum) and resolve paths in code"
        elif ac == "url":
            sev = "high" if side_effect else "medium"
            hint = "allow-list hosts (enum or pattern) and block internal addresses in code"
        else:
            sev = "medium"
            hint = "allow-list recipients or domains (enum or pattern) and enforce it in code"
        report.add(sev, "unconstrained-arg", name, f"argument {path!r} is a free string: {hint}", arg=path)

    # 3. excessive autonomy: consequential actions without approval
    reasons = []
    sev = ""
    if cls in ("destructive", "payment", "send"):
        reasons.append(f"name suggests a {cls} action")
        sev = "high"
    elif cls == "write":
        reasons.append("name suggests a write action")
        sev = "medium"
    if ann:
        read_only = ann.get("readOnlyHint") is True
        if not read_only and ann.get("destructiveHint") is True:
            reasons.append("annotations: destructiveHint true")
            sev = "high"
        if not read_only and ann.get("openWorldHint") is True:
            reasons.append("annotations: openWorldHint true")
            sev = sev or "medium"
        if read_only and cls in ("destructive", "payment", "send", "write"):
            report.add("medium", "annotation-mismatch", name, f"readOnlyHint is true but the name suggests a "
                       f"{cls} action; annotations are untrusted hints, verify what the tool does")
    if sev and not approval:
        report.add(sev, "no-approval", name, "no human approval declared (" + "; ".join(reasons) + "): require "
                   "approval in code, showing exact arguments (excessive autonomy)")

    # 4. excessive permissions from grants
    if grant:
        scopes = grant.get("scopes", [])
        broad = [s for s in scopes if broad_scope(s)]
        if broad:
            report.add("high", "broad-scope", name, f"broad scope(s) {', '.join(_safe(s) for s in broad[:5])}: "
                       "grant only the specific scopes the task needs")
        read_need = grant.get("access") == "read" or (grant.get("access") is None and cls == "read")
        if read_need:
            writes = [s for s in scopes if write_scope(s) and s not in broad]
            if writes:
                report.add("medium", "write-scope-read-tool", name, "task needs read access but the credential "
                           f"has {', '.join(_safe(s) for s in writes[:5])}: use a read-only scope")
        if grant.get("credential") == "service" and (side_effect or kinds):
            report.add("low", "service-credential", name, "runs with a shared service identity: prefer the "
                       "user's own delegated, scoped credential so the agent cannot exceed the user's rights")
    if tool.fmt == "mcp" and ann is None:
        report.add("low", "no-annotations", name, "no MCP annotations: clients must assume it may be "
                   "destructive and open-world. Add readOnlyHint/destructiveHint/openWorldHint (as hints only)")


# ---------------------------------------------------------------- output

def _safe(text: str, limit: int = 200) -> str:
    """Escape control and format characters (incl. bidi) so tool names cannot fake report lines."""
    return "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in text[:limit])


def failing(report: Report, fail_on: str) -> int:
    if fail_on == "none":
        return 0
    return sum(1 for f in report.findings if SEVERITY[f.severity] >= SEVERITY[fail_on])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", help="tool list JSON (MCP tools/list, OpenAI or Anthropic tools)")
    parser.add_argument("--tasks", help="JSON listing the tools each task needs")
    parser.add_argument("--grants", help="JSON with approval, scopes and credential per tool")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "none"], default="high")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        tools = parse_manifest(load_json(args.manifest, "manifest"))
        tasks = parse_tasks(load_json(args.tasks, "tasks")) if args.tasks else None
        grants = parse_grants(load_json(args.grants, "grants")) if args.grants else None
    except InputError as e:
        if args.json:
            print(json.dumps({"error": str(e)}))
        else:
            print(f"input error: {e}", file=sys.stderr)
        return 2
    report = review(tools, tasks, grants)
    n_fail = failing(report, args.fail_on)
    counts = {s: sum(1 for f in report.findings if f.severity == s) for s in SEVERITY}
    if args.json:
        print(json.dumps({"tools": report.tools, "counts": counts, "failing": n_fail, "fail_on": args.fail_on,
                          "findings": [asdict(f) for f in report.findings]}, indent=2))
    else:
        for f in report.findings:
            print(f"{f.severity.upper():7} {f.rule:<22} {_safe(f.tool)}: {_safe(f.message, 2000)}")
        print(f"\n{report.tools} tool(s) reviewed: {counts['high']} high, {counts['medium']} medium, "
              f"{counts['low']} low; {n_fail} at or above --fail-on {args.fail_on}")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
