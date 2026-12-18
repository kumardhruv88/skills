"""Tests for tools/mcp/aiforge_mcp.py (AIFORGE skills discovery MCP server, stdio)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "tools/mcp/aiforge_mcp.py"
spec = importlib.util.spec_from_file_location("aiforge_mcp", SCRIPT)
mcp = importlib.util.module_from_spec(spec)
sys.modules["aiforge_mcp"] = mcp
spec.loader.exec_module(mcp)

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"}}


def req(i, method, params=None):
    m = {"jsonrpc": "2.0", "id": i, "method": method}
    if params is not None:
        m["params"] = params
    return json.dumps(m)


class InProcess(unittest.TestCase):
    def setUp(self):
        self.srv = mcp.Server(mcp.Catalogue(REPO))

    def call(self, method, params=None, i=1):
        return self.srv.handle_line(req(i, method, params))

    def tool(self, name, args):
        r = self.call("tools/call", {"_meta": META, "name": name, "arguments": args})
        return r["result"]

    def test_discover(self):
        r = self.call("server/discover", {"_meta": META})["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["supportedVersions"], ["2026-07-28"])
        self.assertIn("tools", r["capabilities"])
        self.assertEqual(r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "aiforge-skills")
        self.assertIn("ttlMs", r)

    def test_unsupported_version(self):
        meta = dict(META, **{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})
        r = self.call("tools/list", {"_meta": meta})
        self.assertEqual(r["error"]["code"], -32022)
        self.assertEqual(r["error"]["data"]["requested"], "1900-01-01")
        self.assertIn("2026-07-28", r["error"]["data"]["supported"])
        self.assertEqual(self.call("server/discover", {"_meta": meta})["error"]["code"], -32022)

    def test_missing_meta_without_legacy_session(self):
        self.assertEqual(self.call("tools/list", {})["error"]["code"], -32602)
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
        self.assertEqual(self.call("tools/list", {"_meta": meta})["error"]["code"], -32602)

    def test_tools_list_schema(self):
        r = self.call("tools/list", {"_meta": META})["result"]
        names = [t["name"] for t in r["tools"]]
        self.assertEqual(names, ["search_skills", "get_skill", "list_domains"])
        for t in r["tools"]:
            self.assertRegex(t["name"], r"^[a-zA-Z0-9_-]{1,64}$")
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["description"])
            for p in t["inputSchema"].get("properties", {}).values():
                self.assertTrue(p.get("description"))

    def test_search_and_get(self):
        r = self.tool("search_skills", {"query": "prompt injection", "limit": 3})
        self.assertFalse(r["isError"])
        names = [h["name"] for h in r["structuredContent"]["results"]]
        self.assertIn("prompt-injection-defense", names)
        self.assertEqual(json.loads(r["content"][0]["text"])["count"], len(names))
        r = self.tool("search_skills", {"query": "vram", "domain": "gpu-distributed"})
        self.assertEqual(r["structuredContent"]["results"][0]["name"], "vram-estimation")
        r = self.tool("get_skill", {"name": "vram-estimation"})
        self.assertTrue(r["content"][0]["text"].startswith("---\nname: vram-estimation"))
        self.assertIn("scripts/vram_estimate.py", r["content"][1]["text"])
        r = self.tool("get_skill", {"name": "vram-estimation", "file": "scripts/vram_estimate.py"})
        self.assertFalse(r["isError"])

    def test_list_domains(self):
        r = self.tool("list_domains", {})
        doms = {d["domain"]: d["skills"] for d in r["structuredContent"]["domains"]}
        self.assertGreaterEqual(doms["11-ai-security"], 20)

    def test_tool_errors_are_results(self):
        bad = [("get_skill", {"name": "nope-not-a-skill"}), ("get_skill", {"name": "vram-estimation", "file": "../x"}),
               ("get_skill", {"name": "vram-estimation", "file": "/etc/passwd"}),
               ("get_skill", {"name": "vram-estimation", "file": "..\\..\\README.md"}),
               ("get_skill", {"name": "../../etc"}), ("search_skills", {"query": "!!!"}),
               ("search_skills", {"query": "x", "limit": True}), ("search_skills", {"query": "x", "limit": 99}),
               ("search_skills", {"query": "x", "type": "magic"}), ("search_skills", {"query": "x", "bogus": 1}),
               ("search_skills", {})]
        for name, args in bad:
            with self.subTest(name=name, args=args):
                self.assertTrue(self.tool(name, args)["isError"])

    def test_protocol_errors(self):
        self.assertEqual(self.call("tools/call", {"_meta": META, "name": "rm_rf"})["error"]["code"], -32602)
        self.assertEqual(self.call("resources/list", {"_meta": META})["error"]["code"], -32601)
        self.assertEqual(self.srv.handle_line("{not json")["error"]["code"], -32700)
        self.assertEqual(self.srv.handle_line("[]")["error"]["code"], -32600)
        self.assertEqual(self.srv.handle_line('{"jsonrpc":"2.0","id":true,"method":"x"}')["error"]["code"], -32600)
        self.assertIsNone(self.srv.handle_line('{"jsonrpc":"2.0","method":"notifications/cancelled"}'))

    def test_legacy_session(self):
        r = self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "old", "version": "1"}})["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertEqual(r["serverInfo"]["name"], "aiforge-skills")
        self.assertIsNone(self.srv.handle_line('{"jsonrpc":"2.0","method":"notifications/initialized"}'))
        r = self.call("tools/list", {})["result"]
        self.assertNotIn("resultType", r)
        self.assertEqual(len(r["tools"]), 3)
        self.assertEqual(self.call("ping")["result"], {})
        srv2 = mcp.Server(mcp.Catalogue(REPO))
        r = srv2.handle_line(req(1, "initialize", {"protocolVersion": "2099-01-01", "capabilities": {}}))
        self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")


class OverStdio(unittest.TestCase):
    def test_subprocess_round_trip(self):
        lines = [req(1, "server/discover", {"_meta": META}),
                 '{"jsonrpc":"2.0","method":"notifications/cancelled","params":{}}',
                 req(2, "tools/call", {"_meta": META, "name": "search_skills", "arguments": {"query": "lora"}}),
                 req("x", "tools/list", {"_meta": META})]
        p = subprocess.run([sys.executable, str(SCRIPT)], input="\n".join(lines) + "\n", capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual([m["id"] for m in out], [1, 2, "x"])
        self.assertIn("lora-qlora-finetuning",
                      [h["name"] for h in out[1]["result"]["structuredContent"]["results"]])
        self.assertIn("skills from", p.stderr)


if __name__ == "__main__":
    unittest.main()
