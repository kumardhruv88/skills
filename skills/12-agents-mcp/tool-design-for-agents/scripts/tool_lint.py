#!/usr/bin/env python3
"""Lint tool definitions that an LLM agent will see.

Usage:
    python tool_lint.py TOOLS.json [--fail-on warn|error] [--overlap 0.6] [--json]

Accepted input (auto-detected, a list or an object with "tools", also a JSON-RPC tools/list response):
  - MCP:        {"name", "description", "inputSchema"}
  - OpenAI:     {"type": "function", "function": {"name", "description", "parameters"}}  (Chat Completions)
                {"type": "function", "name", "description", "parameters"}                (Responses API)
  - Anthropic:  {"name", "description", "input_schema"}

Checks: names (charset, vague, duplicates), descriptions (missing, short, no when-to-use), parameters
(no description or type, free strings that should be enums, free-form objects, missing required list,
unknown required names), oversized schemas, overlapping tools (token Jaccard), destructive tools without a
confirm/dry_run parameter, list tools without limit/cursor, and the total size of the list.

Exit codes: 0 no findings at/above --fail-on (default warn), 1 findings, 2 usage or input error.
Python 3.10+ standard library only. Reads the file only; executes nothing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

MAX_BYTES = 5 * 1024 * 1024
MAX_TOOLS = 1000
MAX_PARAMS = 200
MAX_TEXT = 20_000            # characters of a description analysed
NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
TOKEN_RE = re.compile(r"[a-z0-9]+")
CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
SEVERITY = {"info": 0, "warn": 1, "error": 2}

MIN_DESC_CHARS = 40
LONG_DESC_CHARS = 2000
SCHEMA_WARN_CHARS = 4000
MAX_PROPS = 20
MAX_DEPTH = 5
LIST_WARN_TOKENS = 8000      # whole tool list, approx tokens (chars / 4)
MANY_TOOLS = 30

VAGUE = {"do", "run", "execute", "exec", "process", "handle", "handler", "helper", "tool", "tools", "action",
         "call", "api", "request", "manage", "util", "utils", "misc", "data", "stuff", "thing", "task", "go",
         "perform", "invoke", "func", "function", "op", "operation", "main", "generic", "general", "query",
         "get", "set", "update", "info", "service"}
DESTRUCTIVE = {"delete", "remove", "drop", "destroy", "purge", "truncate", "wipe", "erase", "send", "transfer",
               "pay", "refund", "withdraw", "charge", "publish", "deploy", "revoke", "terminate", "shutdown",
               "overwrite", "kill", "cancel", "merge", "rollback", "reset", "unsubscribe", "ban", "archive"}
CONFIRM_PARAMS = {"confirm", "confirmed", "confirmation", "dry_run", "dryrun", "preview", "simulate",
                  "plan_only", "force"}
IDEMPOTENT_PARAMS = {"idempotency_key", "idempotencykey", "request_id", "requestid", "client_token",
                     "dedupe_key", "dedup_key"}
EXTERNAL_EFFECT = {"send", "transfer", "pay", "refund", "withdraw", "charge", "create", "post", "publish",
                   "order", "book", "submit", "deploy", "email", "message", "notify"}
LIST_VERBS = {"list", "search", "find", "query", "browse", "scan", "export"}
PAGING_PARAMS = {"limit", "page_size", "pagesize", "max_results", "maxresults", "cursor", "page_token",
                 "pagetoken", "offset", "page", "top_k", "topk", "max_items", "count", "n"}
ENUM_NAMES = {"mode", "type", "kind", "status", "state", "format", "sort", "sort_by", "sortby", "order",
              "order_by", "orderby", "direction", "level", "priority", "severity", "category", "unit", "units",
              "region", "env", "environment", "method", "scope", "visibility", "role", "granularity",
              "interval", "frequency", "currency", "lang", "language", "channel", "tier", "plan",
              "operation", "action", "op", "strategy", "algorithm", "encoding", "output_format", "file_type"}
ONE_OF_RE = re.compile(r"\b(one of|either|must be (?:one of|either)|valid values|allowed values|possible values"
                       r"|options are|can be)\b", re.I)
WHEN_RE = re.compile(r"\b(use (this|it|when|for|to|only|before|after|instead)|when (you|the user|to)|"
                     r"do not use|don't use|not for|instead of|call this|prefer)\b", re.I)
STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "by", "with", "this", "that", "is",
        "are", "be", "it", "its", "use", "when", "from", "as", "at", "if", "returns", "return", "given",
        "tool", "you", "your", "user", "can", "will", "which", "into", "s"}


class InputError(Exception):
    pass


def tokens(text: str) -> List[str]:
    text = CAMEL_RE.sub(r"\1 \2", text[:MAX_TEXT])
    return TOKEN_RE.findall(text.lower())


def normalise(raw: Any) -> List[Dict[str, Any]]:
    """Return [{name, description, schema, format, index}] from any supported container."""
    if isinstance(raw, dict):
        if isinstance(raw.get("result"), dict) and "tools" in raw["result"]:   # JSON-RPC tools/list response
            raw = raw["result"]
        if "tools" in raw:
            raw = raw["tools"]
        elif "name" in raw or "function" in raw:
            raw = [raw]
    if not isinstance(raw, list):
        raise InputError("expected a list of tools or an object with a 'tools' list")
    if len(raw) > MAX_TOOLS:
        raise InputError(f"more than {MAX_TOOLS} tools")
    out = []
    for i, t in enumerate(raw):
        if not isinstance(t, dict):
            out.append({"index": i, "format": "unknown", "name": None, "description": None, "schema": None})
            continue
        if isinstance(t.get("function"), dict):
            f = t["function"]
            out.append({"index": i, "format": "openai", "name": f.get("name"), "description": f.get("description"),
                        "schema": f.get("parameters"), "has_schema_key": "parameters" in f})
        elif "input_schema" in t:
            out.append({"index": i, "format": "anthropic", "name": t.get("name"), "description": t.get("description"),
                        "schema": t.get("input_schema"), "has_schema_key": True})
        elif "inputSchema" in t:
            out.append({"index": i, "format": "mcp", "name": t.get("name"), "description": t.get("description"),
                        "schema": t.get("inputSchema"), "has_schema_key": True})
        elif "parameters" in t or t.get("type") == "function":
            out.append({"index": i, "format": "openai", "name": t.get("name"), "description": t.get("description"),
                        "schema": t.get("parameters"), "has_schema_key": "parameters" in t})
        else:
            out.append({"index": i, "format": "unknown", "name": t.get("name"), "description": t.get("description"),
                        "schema": None, "has_schema_key": False})
    return out


def depth(node: Any, level: int = 0) -> int:
    if level > 50:
        return level
    if isinstance(node, dict):
        return max([depth(v, level + 1) for v in node.values()] + [level])
    if isinstance(node, list):
        return max([depth(v, level + 1) for v in node] + [level])
    return level


def has_type(p: Dict[str, Any]) -> bool:
    return any(k in p for k in ("type", "enum", "const", "$ref", "anyOf", "oneOf", "allOf"))


def lint(tools: List[Dict[str, Any]], overlap: float) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
    findings: List[Dict[str, str]] = []

    def add(sev: str, rule: str, tool: str, msg: str) -> None:
        findings.append({"severity": sev, "rule": rule, "tool": tool, "message": msg})

    seen: Dict[str, int] = {}
    bags: List[Tuple[str, Set[str]]] = []
    for t in tools:
        name = t["name"]
        label = name[:80] if isinstance(name, str) and name else f"#{t['index']}"
        if t["format"] == "unknown" and t["schema"] is None and not isinstance(name, str):
            add("error", "unrecognised-tool", label, "entry is not an MCP, OpenAI or Anthropic tool definition")
            continue
        # ---- name
        if not isinstance(name, str) or not name:
            add("error", "name-missing", label, "tool has no name")
            name = ""
        elif not NAME_RE.match(name):
            add("error", "name-invalid", label, "name must match ^[a-zA-Z0-9_-]{1,64}$ to work across LLM APIs")
        name_toks = tokens(name)
        if name and (not name_toks or all(tok in VAGUE for tok in name_toks)):
            add("warn", "name-vague", label, "name says nothing specific; use verb_object, e.g. search_invoices")
        key = name.lower()
        if key:
            seen[key] = seen.get(key, 0) + 1
        # ---- description
        desc = t["description"]
        if not isinstance(desc, str) or not desc.strip():
            add("error", "description-missing", label, "no description: the model cannot tell when to call it")
            desc = ""
        else:
            d = desc.strip()
            if len(d) < MIN_DESC_CHARS:
                add("warn", "description-short", label,
                    f"description is {len(d)} chars; state what it does, when to use it and what it returns")
            elif not WHEN_RE.search(d[:MAX_TEXT]):
                add("info", "description-no-when", label, "description has no when-to-use / when-not-to-use guidance")
            if len(d) > LONG_DESC_CHARS:
                add("info", "description-long", label, f"description is {len(d)} chars; move detail to examples or docs")
        # ---- schema
        schema = t["schema"]
        props: Dict[str, Any] = {}
        if schema is None:
            if t.get("has_schema_key") or t["format"] in ("mcp", "anthropic"):
                add("error", "schema-missing", label, "input schema is null or missing")
            else:
                add("warn", "schema-missing", label, "no parameters schema; declare one even if empty")
        elif not isinstance(schema, dict):
            add("error", "schema-invalid", label, "input schema must be a JSON Schema object")
        else:
            if schema.get("type") != "object":
                add("error", "schema-not-object", label, "top-level schema type must be \"object\"")
            raw_props = schema.get("properties", {})
            if isinstance(raw_props, dict):
                props = raw_props
            else:
                add("error", "properties-invalid", label, "properties must be an object")
            if not props and schema.get("additionalProperties") is True:
                add("warn", "schema-open", label, "additionalProperties: true with no properties accepts anything")
            req = schema.get("required")
            if props and req is None:
                add("warn", "required-missing", label, "no 'required' list: say which parameters are mandatory")
            elif req is not None:
                if not isinstance(req, list) or not all(isinstance(r, str) for r in req):
                    add("error", "required-invalid", label, "required must be a list of strings")
                else:
                    for r in req[:MAX_PARAMS]:
                        if r not in props:
                            add("error", "required-unknown", label, f"required names undefined parameter {r[:60]!r}")
            size = len(json.dumps(schema, separators=(",", ":")))
            if size > SCHEMA_WARN_CHARS or len(props) > MAX_PROPS or depth(schema) > MAX_DEPTH * 2:
                add("warn", "schema-huge", label,
                    f"schema is large ({size} chars, {len(props)} params, depth {depth(schema)}); split the tool "
                    f"or simplify parameters")
            for pname, p in list(props.items())[:MAX_PARAMS]:
                plabel = f"{label}.{str(pname)[:60]}"
                if not isinstance(p, dict):
                    add("error", "param-invalid", plabel, "parameter schema is not an object")
                    continue
                pdesc = p.get("description")
                if not isinstance(pdesc, str) or not pdesc.strip():
                    add("warn", "param-no-description", plabel, "parameter has no description (format, units, example)")
                    pdesc = ""
                if not has_type(p):
                    add("warn", "param-no-type", plabel, "parameter has no type")
                if p.get("type") == "string" and "enum" not in p and "const" not in p:
                    lname = str(pname).lower()
                    if lname in ENUM_NAMES or ONE_OF_RE.search(pdesc[:2000]):
                        add("warn", "param-should-enum", plabel,
                            "free-form string for what looks like a closed set; use an enum")
                if p.get("type") == "object" and not p.get("properties") and p.get("additionalProperties", True) \
                        is not False:
                    add("warn", "param-free-object", plabel, "free-form object; define its properties")
        # ---- behaviour
        pnames = {str(k).lower() for k in props}
        destructive = sorted(set(name_toks) & DESTRUCTIVE) or sorted(set(tokens(desc[:120])[:3]) & DESTRUCTIVE)
        if destructive and not pnames & CONFIRM_PARAMS:
            add("warn", "destructive-no-confirm", label,
                f"'{destructive[0]}' looks destructive or external-effect; add dry_run/confirm and gate it on "
                f"human approval")
        if set(name_toks) & EXTERNAL_EFFECT and not pnames & IDEMPOTENT_PARAMS:
            add("info", "no-idempotency-key", label, "write with external effect: accept an idempotency_key so "
                                                     "retries do not repeat it")
        if name_toks and name_toks[0] in LIST_VERBS and not pnames & PAGING_PARAMS:
            add("info", "no-pagination", label, "list/search tool without limit or cursor: results may flood context")
        bag = {tok for tok in name_toks + tokens(desc) if tok not in STOP and len(tok) > 1}
        bags.append((label, bag))
    for key, count in seen.items():
        if count > 1:
            add("error", "name-duplicate", key[:80], f"{count} tools share this name (case-insensitive)")
    for i in range(len(bags)):
        for j in range(i + 1, len(bags)):
            a, b = bags[i][1], bags[j][1]
            if len(a) < 3 or len(b) < 3 or bags[i][0].lower() == bags[j][0].lower():
                continue
            jac = len(a & b) / len(a | b)
            if jac >= overlap:
                add("warn", "overlap", f"{bags[i][0]} ~ {bags[j][0]}",
                    f"name+description token overlap {jac:.2f}: merge them or make the difference explicit")
    stats = {"tools": len(tools)}
    return findings, stats


def approx_tokens(raw_text: str) -> int:
    return (len(raw_text) + 3) // 4


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tool_lint.py", description="Lint LLM tool definitions (MCP/OpenAI/Anthropic).")
    ap.add_argument("path", help="JSON file with the tool list ('-' for standard input)")
    ap.add_argument("--fail-on", choices=("warn", "error"), default="warn")
    ap.add_argument("--overlap", type=float, default=0.6, help="Jaccard threshold for overlapping tools (default 0.6)")
    ap.add_argument("--json", action="store_true", help="machine-readable report")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
    try:
        ns = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        if not (0.1 <= ns.overlap <= 1.0):
            raise InputError("--overlap must be between 0.1 and 1.0")
        if ns.path == "-":
            text = sys.stdin.read(MAX_BYTES + 1)
        else:
            p = Path(ns.path)
            if not p.is_file():
                raise InputError(f"not a file: {ns.path}")
            if p.stat().st_size > MAX_BYTES:
                raise InputError(f"file larger than {MAX_BYTES} bytes")
            text = p.read_text(encoding="utf-8-sig")
        if len(text) > MAX_BYTES:
            raise InputError(f"input larger than {MAX_BYTES} bytes")
        try:
            raw = json.loads(text)
        except ValueError as exc:
            raise InputError(f"invalid JSON: {exc}") from None
        tools = normalise(raw)
        if not tools:
            raise InputError("no tools found")
    except (InputError, OSError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    findings, stats = lint(tools, ns.overlap)
    # Size of what the model actually sees: the tool objects, compactly serialised.
    seen_text = json.dumps([{"name": t["name"], "description": t["description"], "schema": t["schema"]}
                            for t in tools], separators=(",", ":"), ensure_ascii=False)
    stats["approx_tokens"] = approx_tokens(seen_text)
    stats["formats"] = sorted({t["format"] for t in tools})
    if stats["approx_tokens"] > LIST_WARN_TOKENS:
        findings.append({"severity": "warn", "rule": "list-too-large", "tool": "",
                         "message": f"tool list is ~{stats['approx_tokens']} tokens; it is sent with every request"})
    if len(tools) > MANY_TOOLS:
        findings.append({"severity": "warn", "rule": "too-many-tools", "tool": "",
                         "message": f"{len(tools)} tools; selection accuracy drops as the list grows, "
                                    f"group or load tools on demand"})
    threshold = SEVERITY[ns.fail_on]
    failed = any(SEVERITY[f["severity"]] >= threshold for f in findings)
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in ("error", "warn", "info")}
    if ns.json:
        print(json.dumps({"stats": stats, "counts": counts, "findings": findings, "passed": not failed}, indent=2))
    else:
        print(f"{stats['tools']} tool(s), format {','.join(stats['formats'])}, ~{stats['approx_tokens']} tokens")
        for f in findings:
            where = f" [{f['tool']}]" if f["tool"] else ""
            print(f"{f['severity'].upper():5} {f['rule']}{where}: {f['message']}")
        print(f"{counts['error']} error(s), {counts['warn']} warning(s), {counts['info']} info: "
              f"{'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
