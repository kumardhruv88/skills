#!/usr/bin/env python3
"""Fake stdio MCP server (standard library only) used to test scripts/mcp_smoke.py without the SDK.

    python fake_stdio_server.py [--era modern|legacy|dual] [--tools good|bad] [--noise]
                                [--silent-unknown] [--no-structured] [--hang] [--crash]

It implements just enough of MCP 2026-07-28 (server/discover, per-request _meta) and of the legacy
2025-11-25 handshake (initialize, notifications/initialized) to exercise the smoke test. tools/list
returns one tool per page so pagination is exercised. It never touches files or the network.
"""

from __future__ import annotations

import argparse
import json
import sys

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
META_VERSION = "io.modelcontextprotocol/protocolVersion"

GOOD_TOOLS = [
    {
        "name": "echo_upper",
        "description": "Return the given text in upper case. Use when a test needs a deterministic echo.",
        "inputSchema": {"type": "object", "additionalProperties": False, "required": ["text"],
                        "properties": {"text": {"type": "string", "maxLength": 1000,
                                                "description": "Text to upper-case"}}},
        "outputSchema": {"type": "object", "required": ["upper"],
                         "properties": {"upper": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "ping_time",
        "description": "Return a fixed timestamp string; takes no arguments. Use to check the server answers.",
        "inputSchema": {"type": "object", "additionalProperties": False},
    },
]

BAD_TOOLS = [
    {"name": "do stuff!", "description": "Does stuff.", "inputSchema": {"type": "object"}},
    {"name": "anything", "inputSchema": {"type": "object", "additionalProperties": True}},
    {"name": "lookup", "description": "Look up a record by key in the store.",
     "inputSchema": {"type": "object", "properties": {"key": {}, "opts": {"type": "object"}},
                     "required": ["key", "limit"]}},
    {"name": "lookup", "description": "Duplicate name shadowing the tool above.",
     "inputSchema": {"type": "object", "additionalProperties": False}},
    {"name": "x" * 70, "description": "A tool whose name is too long for most LLM function APIs.",
     "inputSchema": {"type": "object", "additionalProperties": False}},
    {"name": "no_schema", "description": "This tool forgot its input schema entirely."},
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--era", choices=("modern", "legacy", "dual"), default="modern")
    ap.add_argument("--tools", choices=("good", "bad"), default="good")
    ap.add_argument("--noise", action="store_true", help="print a non-JSON line to stdout first")
    ap.add_argument("--silent-unknown", action="store_true", help="legacy: ignore unknown pre-init requests")
    ap.add_argument("--no-structured", action="store_true", help="omit structuredContent from echo_upper")
    ap.add_argument("--hang", action="store_true", help="read requests but never answer")
    ap.add_argument("--crash", action="store_true", help="exit immediately with status 3")
    ns = ap.parse_args(argv)
    if ns.crash:
        return 3
    tools = GOOD_TOOLS if ns.tools == "good" else BAD_TOOLS
    out = sys.stdout
    if ns.noise:
        out.write("Starting fake server...\n")
        out.flush()
    initialized = False

    def send(msg):
        out.write(json.dumps(msg) + "\n")
        out.flush()

    def error(rid, code, message, data=None):
        err = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        send({"jsonrpc": "2.0", "id": rid, "error": err})

    for raw in sys.stdin:
        raw = raw.strip()
        if not raw or ns.hang:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        method, rid = msg.get("method"), msg.get("id")
        params = msg.get("params") or {}
        if rid is None:                      # notification
            if method == "notifications/initialized":
                initialized = True
            continue
        meta = params.get("_meta") or {}
        version = meta.get(META_VERSION)
        modern_ok = ns.era in ("modern", "dual") and version is not None
        if method == "initialize":
            if ns.era == "modern":
                error(rid, -32601, f"initialize is not supported; this server speaks {MODERN}")
                continue
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": LEGACY, "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-legacy", "version": "0.0.1"}}})
            continue
        if method == "server/discover":
            if ns.era == "legacy":
                if not ns.silent_unknown:
                    error(rid, -32601, "Method not found")
                continue
            if version != MODERN:
                error(rid, -32022, "Unsupported protocol version",
                      {"supported": [MODERN], "requested": version})
                continue
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "resultType": "complete", "supportedVersions": [MODERN], "capabilities": {"tools": {}},
                "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "fake-modern", "version": "0.0.1"}}}})
            continue
        if not (modern_ok or initialized):
            if ns.era == "legacy" and ns.silent_unknown:
                continue
            error(rid, -32602, "missing _meta protocol version (modern) or initialize (legacy)")
            continue
        if method == "tools/list":
            start = int(params.get("cursor") or 0)
            result = {"tools": tools[start:start + 1]}
            if start + 1 < len(tools):
                result["nextCursor"] = str(start + 1)
            if modern_ok:
                result["resultType"] = "complete"
            send({"jsonrpc": "2.0", "id": rid, "result": result})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            if name == "echo_upper":
                text = args.get("text")
                if not isinstance(text, str):
                    send({"jsonrpc": "2.0", "id": rid, "result": {
                        "content": [{"type": "text", "text": "text must be a string; pass {\"text\": \"...\"}"}],
                        "isError": True}})
                    continue
                result = {"content": [{"type": "text", "text": json.dumps({"upper": text.upper()})}]}
                if not ns.no_structured:
                    result["structuredContent"] = {"upper": text.upper()}
                send({"jsonrpc": "2.0", "id": rid, "result": result})
            elif name == "ping_time":
                send({"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": "2026-12-19T00:00:00Z"}]}})
            else:
                error(rid, -32602, f"Unknown tool: {str(name)[:60]}")
        else:
            error(rid, -32601, "Method not found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
