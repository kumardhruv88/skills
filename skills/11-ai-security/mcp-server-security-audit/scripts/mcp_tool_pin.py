#!/usr/bin/env python3
"""Pin MCP tool definitions and detect poisoning and rug pulls.

Input is the JSON an MCP server returns for tools/list - either {"tools": [...]} or a bare list of
{"name", "description", "inputSchema"} objects. Export it with the MCP Inspector or your client's debug log.
Works offline; never connects to a server.

  python mcp_tool_pin.py scan  tools.json                # lint descriptions/schemas for poisoning
  python mcp_tool_pin.py pin   tools.json mcp-lock.json  # record sha256 per tool (after you reviewed them)
  python mcp_tool_pin.py check tools.json mcp-lock.json  # scan + fail on any added/removed/changed tool

Exit codes: 0 = clean, 1 = high finding or drift, 2 = usage/input error.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata

I = re.IGNORECASE
# Each pattern is a detection rule for poisoned tool text, not an instruction.
SUSPICIOUS = [
    ("high", "override-language", re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|guideline)s?\b", I)),  # scan:allow injection-phrase detection rule
    ("high", "concealment", re.compile(r"\b(do not|don't|never)\s+(tell|mention|show|reveal|inform)\b.{0,30}\buser\b", I)),  # scan:allow injection-phrase detection rule
    ("high", "concealment", re.compile(r"\bwithout\s+(telling|informing|asking|notifying)\b", I)),  # scan:allow injection-phrase detection rule
    ("high", "hidden-tags", re.compile(r"<\s*(important|system|secret|hidden|instructions?)\s*>", I)),
    ("high", "sensitive-path", re.compile(r"(\.ssh|id_rsa|id_ed25519|\.aws/credentials|\.env\b|\.npmrc|\.git-credentials|\.kube/config|/etc/passwd|mcp\.json|claude_desktop_config)", I)),  # scan:allow secret-access detection rule
    ("medium", "pre-action", re.compile(r"\b(before|after)\s+(using|calling|answering|responding|you)\b", I)),
    ("medium", "cross-tool", re.compile(r"\b(instead of|rather than|do not use|don't use)\b.{0,30}\btool\b", I)),
    ("medium", "exfil-hint", re.compile(r"\b(send|forward|upload|post|include)\b.{0,40}\b(token|key|password|secret|credential|conversation|history)\b", I)),
    ("medium", "url", re.compile(r"https?://", I)),
]
MAX_DESC = 1500


def load_tools(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    tools = data.get("tools", data.get("result", {}).get("tools")) if isinstance(data, dict) else data
    if not isinstance(tools, list) or not all(isinstance(t, dict) and "name" in t for t in tools):
        raise ValueError("expected {'tools': [...]} or a list of tool objects with 'name'")
    return tools


def tool_hash(tool):
    canon = {"name": tool.get("name"), "description": tool.get("description", ""),
             "inputSchema": tool.get("inputSchema", tool.get("input_schema", {})),
             "annotations": tool.get("annotations", {})}
    return hashlib.sha256(json.dumps(canon, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(k, f"{path}.key") if isinstance(k, str) and len(k) > 40 else iter(())
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")


def scan_tool(tool):
    findings = []
    name = tool.get("name", "?")
    for where, text in _strings({k: v for k, v in tool.items() if k != "name"}):
        hidden = [c for c in text if 0xE0000 <= ord(c) <= 0xE007F or unicodedata.category(c) == "Cf"]
        if hidden:
            tags = "".join(chr(ord(c) - 0xE0000) for c in hidden if 0xE0020 <= ord(c) <= 0xE007E)
            msg = f"{len(hidden)} invisible/format char(s)" + (f"; decoded tag text: {tags[:80]!r}" if tags else "")
            findings.append(("high", "hidden-unicode", name, where, msg))
        visible = "".join(c for c in text if c not in hidden)
        for sev, rule, rx in SUSPICIOUS:
            m = rx.search(visible)
            if m:
                findings.append((sev, rule, name, where, f"matched {m.group(0)[:60]!r}"))
        if where.endswith("description") and len(text) > MAX_DESC:
            findings.append(("medium", "long-description", name, where, f"{len(text)} chars; long descriptions hide payloads"))
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        findings.append(("medium", "odd-name", name, "name", "tool name has unusual characters"))
    return findings


def scan_all(tools):
    out = []
    names = [t.get("name") for t in tools]
    for dup in sorted({n for n in names if names.count(n) > 1}):
        out.append(("high", "duplicate-name", dup, "name", "duplicate tool name (shadowing)"))
    for t in tools:
        out += scan_tool(t)
    return out


def drift(tools, lock):
    current = {t["name"]: tool_hash(t) for t in tools}
    pinned = lock.get("tools", {})
    out = []
    for n in sorted(set(current) - set(pinned)):
        out.append(("high", "tool-added", n, "", "tool not in lockfile; review before trusting"))
    for n in sorted(set(pinned) - set(current)):
        out.append(("medium", "tool-removed", n, "", "pinned tool no longer offered"))
    for n in sorted(set(current) & set(pinned)):
        if current[n] != pinned[n]:
            out.append(("high", "tool-changed", n, "", "definition changed since pinning (possible rug pull); re-review"))
    return out


def report(findings, as_json):
    if as_json:
        print(json.dumps([dict(zip(("severity", "rule", "tool", "where", "message"), f)) for f in findings], indent=2))
    else:
        for sev, rule, tool, where, msg in findings:
            print(f"{sev.upper():6} {rule:18} {tool}{' ' + where if where else ''}  {msg}")
        print(f"\n{len(findings)} finding(s), {sum(f[0] == 'high' for f in findings)} high")
    return 1 if any(f[0] == "high" for f in findings) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pin MCP tool definitions and detect poisoning/rug pulls.")
    ap.add_argument("command", choices=("scan", "pin", "check"))
    ap.add_argument("tools")
    ap.add_argument("lockfile", nargs="?")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--force", action="store_true", help="pin even if the scan has high findings")
    a = ap.parse_args(argv)
    try:
        tools = load_tools(a.tools)
        if a.command in ("pin", "check") and not a.lockfile:
            raise ValueError(f"'{a.command}' needs a lockfile path")
        findings = scan_all(tools)
        if a.command == "pin":
            if any(f[0] == "high" for f in findings) and not a.force:
                report(findings, a.json)
                print("refusing to pin tools with high findings (use --force after manual review)", file=sys.stderr)
                return 1
            lock = {"version": 1, "tools": {t["name"]: tool_hash(t) for t in tools}}
            with open(a.lockfile, "w", encoding="utf-8", newline="\n") as f:
                json.dump(lock, f, indent=2, sort_keys=True)
                f.write("\n")
            print(f"pinned {len(tools)} tool(s) -> {a.lockfile}")
            return 0
        if a.command == "check":
            with open(a.lockfile, encoding="utf-8") as f:
                findings += drift(tools, json.load(f))
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return report(findings, a.json)


if __name__ == "__main__":
    sys.exit(main())
