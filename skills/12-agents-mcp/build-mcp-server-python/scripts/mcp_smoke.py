#!/usr/bin/env python3
"""Smoke-test a stdio MCP server: launch it, discover it, list and lint its tools, optionally call one.

Usage:
    python mcp_smoke.py [options] -- COMMAND [ARG ...]

    python mcp_smoke.py -- python assets/server.py
    python mcp_smoke.py --call word_stats --args '{"text": "a b a"}' -- python assets/server.py
    python mcp_smoke.py --era legacy --json -- uv run server.py

The server command is an argv list (never a shell string). The script speaks MCP revision 2026-07-28
(stateless: `server/discover` plus per-request `_meta`) and falls back to the legacy
`initialize`/`notifications/initialized` handshake (2025-11-25) when the probe fails the way the
stdio transport's Backward Compatibility section describes. It never prints the server's stderr.

Exit codes: 0 no findings at/above --fail-on, 1 findings, 2 usage error or the server could not start.
Python 3.10+ standard library only.
"""

from __future__ import annotations

import argparse
import json
import queue
import re
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT = "io.modelcontextprotocol/clientInfo"
META_CAPS = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
UNSUPPORTED_VERSION = -32022
CLIENT_INFO = {"name": "mcp-smoke", "version": "0.1.0"}

PORTABLE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")     # OpenAI / Anthropic function-name limits
SPEC_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")       # MCP 2026-07-28 Tools: Tool Names (SHOULD)
MAX_LINE = 4 * 1024 * 1024        # bytes per stdout line (one JSON-RPC message)
MAX_STDOUT = 32 * 1024 * 1024     # total stdout bytes read from the server
MAX_PAGES = 50                    # tools/list pagination guard
MAX_TOOLS = 2000
MAX_SCHEMA_CHARS = 8000
MIN_DESC = 20
SEVERITY = {"info": 0, "warn": 1, "error": 2}


class UsageError(Exception):
    pass


class Finding:
    __slots__ = ("severity", "rule", "tool", "message")

    def __init__(self, severity: str, rule: str, tool: str, message: str) -> None:
        self.severity, self.rule, self.tool, self.message = severity, rule, tool, message

    def as_dict(self) -> Dict[str, str]:
        return {"severity": self.severity, "rule": self.rule, "tool": self.tool, "message": self.message}


class StdioPeer:
    """Newline-delimited JSON-RPC over a child's stdin/stdout, with timeouts and size caps."""

    def __init__(self, argv: List[str], cwd: Optional[str] = None) -> None:
        try:
            self.proc = subprocess.Popen(  # argv list, no shell
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
        except (OSError, ValueError) as exc:
            raise UsageError(f"cannot start server: {exc.__class__.__name__}: {exc}") from None
        self.lines: "queue.Queue[Optional[bytes]]" = queue.Queue()
        self.noise = 0           # stdout lines that are not JSON-RPC messages
        self.stderr_bytes = 0
        self.overflow = False
        self._next_id = 0
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        total = 0
        try:
            while True:
                line = self.proc.stdout.readline(MAX_LINE + 1)
                if not line:
                    break
                total += len(line)
                if len(line) > MAX_LINE or total > MAX_STDOUT:
                    self.overflow = True
                    break
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def _drain_stderr(self) -> None:
        try:
            while True:
                chunk = self.proc.stderr.read(65536)
                if not chunk:
                    break
                self.stderr_bytes += len(chunk)   # counted, never printed (may hold secrets)
        except (OSError, ValueError):
            pass

    def new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def send(self, msg: Dict[str, Any]) -> bool:
        data = json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n"
        try:
            self.proc.stdin.write(data.encode("utf-8"))
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def request(self, method: str, params: Dict[str, Any], timeout: float) -> Tuple[str, Any]:
        """Return ("result", obj) | ("error", obj) | ("timeout", None) | ("closed", None)."""
        rid = self.new_id()
        if not self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}):
            return "closed", None
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return "timeout", None
            try:
                line = self.lines.get(timeout=left)
            except queue.Empty:
                return "timeout", None
            if line is None:
                return "closed", None
            try:
                msg = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self.noise += 1
                continue
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                self.noise += 1
                continue
            if "method" in msg and "id" in msg:      # a server->client request (legacy servers only)
                self._answer_server_request(msg)
                continue
            if "method" in msg:                       # notification (progress, log message)
                continue
            if msg.get("id") != rid:                  # late reply to an earlier (timed-out) request
                continue
            if "error" in msg:
                return "error", msg["error"]
            return "result", msg.get("result")

    def _answer_server_request(self, msg: Dict[str, Any]) -> None:
        if msg.get("method") == "ping":
            self.send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
        else:
            self.send({"jsonrpc": "2.0", "id": msg["id"],
                       "error": {"code": -32601, "message": "Method not supported by mcp-smoke"}})

    def close(self, grace: float = 2.0) -> Optional[int]:
        """Close stdin (graceful shutdown signal), then terminate, then kill."""
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        for action in (None, "terminate", "kill"):
            if action:
                try:
                    getattr(self.proc, action)()
                except OSError:
                    pass
            try:
                return self.proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                continue
        return None


def modern_meta() -> Dict[str, Any]:
    return {META_VERSION: MODERN, META_CLIENT: CLIENT_INFO, META_CAPS: {}}


def connect(peer: StdioPeer, era: str, timeout: float, probe_timeout: float,
            findings: List[Finding]) -> Dict[str, Any]:
    """Determine the server era and return connection info. Raises RuntimeError on failure."""
    info: Dict[str, Any] = {"era": None, "protocolVersion": None, "serverInfo": None, "supportedVersions": None}
    if era in ("auto", "modern"):
        kind, body = peer.request("server/discover", {"_meta": modern_meta()},
                                  probe_timeout if era == "auto" else timeout)
        if kind == "result" and isinstance(body, dict) and isinstance(body.get("supportedVersions"), list):
            versions = [v for v in body["supportedVersions"] if isinstance(v, str)]
            info.update(era="modern", supportedVersions=versions)
            meta = body.get("_meta") if isinstance(body.get("_meta"), dict) else {}
            info["serverInfo"] = meta.get(META_SERVER)
            if MODERN not in versions:
                raise RuntimeError(f"server is modern but does not support {MODERN} (supports {versions})")
            info["protocolVersion"] = MODERN
            if not isinstance(body.get("capabilities"), dict) or "tools" not in body["capabilities"]:
                findings.append(Finding("warn", "no-tools-capability", "",
                                        "server/discover capabilities do not declare 'tools'"))
            if not info["serverInfo"]:
                findings.append(Finding("info", "no-server-info", "",
                                        f"server/discover result has no _meta['{META_SERVER}'] (SHOULD)"))
            return info
        if kind == "error" and isinstance(body, dict) and body.get("code") == UNSUPPORTED_VERSION:
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            raise RuntimeError(f"modern server rejected {MODERN}: supported={data.get('supported')}")
        if kind == "closed":
            raise RuntimeError("server exited or closed stdout during server/discover")
        if era == "modern":
            raise RuntimeError(f"server/discover failed ({kind}); server is not speaking {MODERN}")
    # Legacy fallback: any other error or a timeout means an initialize-era server.
    kind, body = peer.request("initialize", {
        "protocolVersion": LEGACY, "capabilities": {}, "clientInfo": CLIENT_INFO}, timeout)
    if kind != "result" or not isinstance(body, dict):
        detail = body.get("message") if isinstance(body, dict) else kind
        raise RuntimeError(f"neither server/discover nor initialize succeeded (initialize: {detail})")
    info.update(era="legacy", protocolVersion=body.get("protocolVersion"), serverInfo=body.get("serverInfo"))
    peer.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    if not isinstance(body.get("capabilities"), dict) or "tools" not in body["capabilities"]:
        findings.append(Finding("warn", "no-tools-capability", "", "initialize capabilities do not declare 'tools'"))
    if era == "auto":
        findings.append(Finding("warn", "legacy-only", "",
                                f"server/discover failed, initialize worked (protocolVersion "
                                f"{info['protocolVersion']}): {MODERN}-only clients cannot use this server"))
    else:
        findings.append(Finding("info", "legacy-forced", "",
                                f"legacy handshake forced with --era legacy (protocolVersion {info['protocolVersion']})"))
    return info


def params_for(info: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(extra)
    if info["era"] == "modern":
        out["_meta"] = modern_meta()
    return out


def list_tools(peer: StdioPeer, info: Dict[str, Any], timeout: float) -> List[Any]:
    tools: List[Any] = []
    cursor: Optional[str] = None
    for _ in range(MAX_PAGES):
        kind, body = peer.request("tools/list", params_for(info, {"cursor": cursor} if cursor else {}), timeout)
        if kind != "result" or not isinstance(body, dict):
            detail = body.get("message") if isinstance(body, dict) else kind
            raise RuntimeError(f"tools/list failed: {detail}")
        page = body.get("tools")
        if not isinstance(page, list):
            raise RuntimeError("tools/list result has no 'tools' array")
        tools.extend(page)
        if len(tools) > MAX_TOOLS:
            raise RuntimeError(f"more than {MAX_TOOLS} tools; refusing to continue")
        cursor = body.get("nextCursor")
        if not cursor:
            return tools
        if not isinstance(cursor, str):
            raise RuntimeError("tools/list nextCursor is not a string")
    raise RuntimeError(f"tools/list did not finish within {MAX_PAGES} pages")


def _has_type(schema: Dict[str, Any]) -> bool:
    return any(k in schema for k in ("type", "enum", "const", "$ref", "anyOf", "oneOf", "allOf"))


def lint_tool(tool: Any, findings: List[Finding]) -> Optional[str]:
    if not isinstance(tool, dict):
        findings.append(Finding("error", "tool-not-object", "", "tools/list entry is not an object"))
        return None
    name = tool.get("name")
    if not isinstance(name, str) or not name:
        findings.append(Finding("error", "name-missing", "", "tool without a string name"))
        return None
    label = name[:80]
    if not SPEC_NAME.match(name):
        findings.append(Finding("error", "name-invalid", label,
                                "name breaks the MCP tool-name rule (1-128 of A-Z a-z 0-9 _ - .)"))
    elif not PORTABLE_NAME.match(name):
        findings.append(Finding("warn", "name-not-portable", label,
                                "name does not match ^[a-zA-Z0-9_-]{1,64}$; some LLM APIs will reject it"))
    desc = tool.get("description")
    if not isinstance(desc, str) or not desc.strip():
        findings.append(Finding("error", "description-missing", label, "tool has no description"))
    elif len(desc.strip()) < MIN_DESC:
        findings.append(Finding("warn", "description-short", label,
                                f"description is {len(desc.strip())} chars; say what it does and when to use it"))
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict):
        findings.append(Finding("error", "input-schema-missing", label, "inputSchema must be a JSON Schema object"))
        return name
    if schema.get("type") != "object":
        findings.append(Finding("error", "input-schema-type", label, "inputSchema.type must be \"object\""))
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        findings.append(Finding("error", "properties-invalid", label, "inputSchema.properties must be an object"))
        props = {}
    addl = schema.get("additionalProperties", None)
    if not props:
        if addl is True:
            findings.append(Finding("warn", "schema-too-broad", label,
                                    "additionalProperties: true with no properties accepts anything"))
        elif addl is None:
            findings.append(Finding("info", "schema-open-empty", label,
                                    "no parameters: prefer {\"type\": \"object\", \"additionalProperties\": false}"))
    for pname, pschema in list(props.items())[:200]:
        plabel = f"{label}.{str(pname)[:60]}"
        if not isinstance(pschema, dict):
            findings.append(Finding("error", "param-schema-invalid", plabel, "parameter schema is not an object"))
            continue
        if not isinstance(pschema.get("description"), str) or not pschema["description"].strip():
            findings.append(Finding("warn", "param-no-description", plabel, "parameter has no description"))
        if not _has_type(pschema):
            findings.append(Finding("warn", "param-no-type", plabel, "parameter has no type/enum/$ref"))
        if pschema.get("type") == "object" and not pschema.get("properties") and pschema.get(
                "additionalProperties", True) is not False:
            findings.append(Finding("warn", "param-free-object", plabel,
                                    "free-form object parameter; define its properties"))
    required = schema.get("required")
    if required is not None:
        if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
            findings.append(Finding("error", "required-invalid", label, "required must be a list of strings"))
        else:
            for r in required:
                if r not in props:
                    findings.append(Finding("error", "required-unknown", label,
                                            f"required names unknown property {r[:60]!r}"))
    elif props:
        findings.append(Finding("info", "required-missing", label, "no 'required' list: every parameter is optional"))
    size = len(json.dumps(schema, separators=(",", ":")))
    if size > MAX_SCHEMA_CHARS:
        findings.append(Finding("warn", "schema-large", label, f"inputSchema is {size} chars (> {MAX_SCHEMA_CHARS})"))
    if "outputSchema" in tool and not isinstance(tool["outputSchema"], dict):
        findings.append(Finding("error", "output-schema-invalid", label, "outputSchema must be a JSON Schema object"))
    if "annotations" in tool and not isinstance(tool["annotations"], dict):
        findings.append(Finding("error", "annotations-invalid", label, "annotations must be an object"))
    return name


def _type_ok(value: Any, expected: Any) -> bool:
    checks = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
              "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
              "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
              "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
              "null": lambda v: v is None}
    types = expected if isinstance(expected, list) else [expected]
    known = [t for t in types if t in checks]
    return not known or any(checks[t](value) for t in known)


def call_tool(peer: StdioPeer, info: Dict[str, Any], tool: Dict[str, Any], args: Dict[str, Any],
              timeout: float, findings: List[Finding]) -> Dict[str, Any]:
    name = tool["name"]
    kind, body = peer.request("tools/call", params_for(info, {"name": name, "arguments": args}), timeout)
    out: Dict[str, Any] = {"tool": name, "outcome": kind}
    if kind == "error":
        out["error"] = {"code": body.get("code") if isinstance(body, dict) else None,
                        "message": str(body.get("message"))[:300] if isinstance(body, dict) else None}
        findings.append(Finding("error", "call-protocol-error", name,
                                f"tools/call returned JSON-RPC error {out['error']['code']}"))
        return out
    if kind != "result" or not isinstance(body, dict):
        findings.append(Finding("error", "call-failed", name, f"tools/call {kind}"))
        return out
    if body.get("resultType") == "input_required":
        out["inputRequired"] = sorted(body.get("inputRequests", {}) or {})[:20]
        findings.append(Finding("info", "call-input-required", name,
                                "tool asked for client input (MRTR); mcp-smoke does not answer input requests"))
        return out
    content = body.get("content")
    if not isinstance(content, list):
        findings.append(Finding("error", "call-no-content", name, "result has no content array"))
    out["isError"] = bool(body.get("isError"))
    out["hasStructuredContent"] = "structuredContent" in body
    texts = [c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text"]
    out["text"] = "\n".join(t for t in texts if isinstance(t, str))[:500]
    if out["isError"]:
        findings.append(Finding("warn", "call-tool-error", name, "tool returned isError: true (see text)"))
    osch = tool.get("outputSchema")
    if isinstance(osch, dict) and not out["isError"]:
        if "structuredContent" not in body:
            findings.append(Finding("error", "structured-missing", name,
                                    "tool declares outputSchema but returned no structuredContent"))
        else:
            sc = body["structuredContent"]
            if "type" in osch and not _type_ok(sc, osch["type"]):
                findings.append(Finding("error", "structured-type", name, "structuredContent type differs from outputSchema"))
            if isinstance(sc, dict) and isinstance(osch.get("required"), list):
                missing = [k for k in osch["required"] if isinstance(k, str) and k not in sc]
                if missing:
                    findings.append(Finding("error", "structured-required", name,
                                            f"structuredContent lacks required keys {missing[:10]}"))
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mcp_smoke.py", description=__doc__.split("\n\n")[0],
                                 usage="%(prog)s [options] -- COMMAND [ARG ...]")
    ap.add_argument("--era", choices=("auto", "modern", "legacy"), default="auto",
                    help="auto: probe server/discover, fall back to initialize (default)")
    ap.add_argument("--timeout", type=float, default=15.0, help="seconds per request (default 15)")
    ap.add_argument("--probe-timeout", type=float, default=5.0,
                    help="seconds to wait for the server/discover probe before assuming legacy (default 5)")
    ap.add_argument("--call", metavar="TOOL", help="call this tool after listing")
    ap.add_argument("--args", metavar="JSON", default="{}", help="JSON object of arguments for --call")
    ap.add_argument("--cwd", help="working directory for the server process")
    ap.add_argument("--fail-on", choices=("warn", "error"), default="error")
    ap.add_argument("--json", action="store_true", help="machine-readable report")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        i = argv.index("--")
        opts, command = argv[:i], argv[i + 1:]
    else:
        opts, command = argv, []
    ap = build_parser()
    try:
        ns = ap.parse_args(opts)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        if not command:
            raise UsageError("give the server command after '--', e.g. -- python server.py")
        if not (0 < ns.timeout <= 600) or not (0 < ns.probe_timeout <= 600):
            raise UsageError("timeouts must be in (0, 600] seconds")
        if len(ns.args) > 1_000_000:
            raise UsageError("--args is too large")
        try:
            call_args = json.loads(ns.args)
        except ValueError as exc:
            raise UsageError(f"--args is not valid JSON: {exc}") from None
        if not isinstance(call_args, dict):
            raise UsageError("--args must be a JSON object")
        peer = StdioPeer(command, cwd=ns.cwd)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    findings: List[Finding] = []
    report: Dict[str, Any] = {"command": command[0], "era": None}
    fatal: Optional[str] = None
    try:
        info = connect(peer, ns.era, ns.timeout, ns.probe_timeout, findings)
        report.update({k: info[k] for k in ("era", "protocolVersion", "supportedVersions", "serverInfo")})
        tools = list_tools(peer, info, ns.timeout)
        names: Dict[str, int] = {}
        by_name: Dict[str, Dict[str, Any]] = {}
        for t in tools:
            n = lint_tool(t, findings)
            if n is not None:
                names[n] = names.get(n, 0) + 1
                by_name.setdefault(n, t)
        for n, c in names.items():
            if c > 1:
                findings.append(Finding("error", "name-duplicate", n[:80], f"tool name appears {c} times"))
        report["tools"] = sorted(names)
        if not tools:
            findings.append(Finding("warn", "no-tools", "", "tools/list returned no tools"))
        if ns.call:
            if ns.call not in by_name:
                findings.append(Finding("error", "call-unknown-tool", ns.call[:80], "tool is not in tools/list"))
            else:
                report["call"] = call_tool(peer, info, by_name[ns.call], call_args, ns.timeout, findings)
    except RuntimeError as exc:
        fatal = str(exc)
        findings.append(Finding("error", "protocol", "", fatal))
    finally:
        code = peer.close()
        report["exitCode"] = code
        if peer.noise:
            findings.append(Finding("error", "stdout-noise", "",
                                    f"{peer.noise} stdout line(s) were not JSON-RPC; log to stderr, never stdout"))
        if peer.overflow:
            findings.append(Finding("error", "stdout-overflow", "", "server output exceeded the size limit"))
        report["stderrBytes"] = peer.stderr_bytes

    threshold = SEVERITY[ns.fail_on]
    failed = any(SEVERITY[f.severity] >= threshold for f in findings)
    report["findings"] = [f.as_dict() for f in findings]
    report["passed"] = not failed
    if ns.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"server: {report['command']}  era: {report['era']}  protocol: {report.get('protocolVersion')}")
        if report.get("serverInfo"):
            si = report["serverInfo"]
            if isinstance(si, dict):
                print(f"serverInfo: {str(si.get('name'))[:80]} {str(si.get('version'))[:40]}")
        print(f"tools ({len(report.get('tools', []))}): {', '.join(report.get('tools', []))[:2000]}")
        if "call" in report:
            c = report["call"]
            print(f"call {c['tool']}: {c['outcome']} isError={c.get('isError')} "
                  f"structured={c.get('hasStructuredContent')}")
            if c.get("text"):
                print("  " + c["text"].replace("\n", "\n  "))
        for f in findings:
            where = f" [{f.tool}]" if f.tool else ""
            print(f"{f.severity.upper():5} {f.rule}{where}: {f.message}")
        print("PASS" if not failed else "FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
