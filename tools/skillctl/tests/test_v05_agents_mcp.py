"""Tests for skills/12-agents-mcp: build-mcp-server-python (mcp_smoke.py) and tool-design-for-agents (tool_lint.py).

The MCP SDK is not needed: a stdlib fake stdio server (evals/fake_stdio_server.py) is launched with
sys.executable.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BUILD = REPO / "skills/12-agents-mcp/build-mcp-server-python"
DESIGN = REPO / "skills/12-agents-mcp/tool-design-for-agents"
FAKE = str(BUILD / "evals/fake_stdio_server.py")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


smoke = load("mcp_smoke", BUILD / "scripts/mcp_smoke.py")
tlint = load("tool_lint", DESIGN / "scripts/tool_lint.py")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


def smoke_json(*fake_args, opts=()):
    argv = ["--json", "--timeout", "10", "--probe-timeout", "2", *opts, "--", sys.executable, FAKE, *fake_args]
    rc, out, err = run(smoke, argv)
    return rc, json.loads(out)


def rules(report):
    return {f["rule"] for f in report["findings"]}


class SmokeModern(unittest.TestCase):
    def test_modern_good_server_passes_and_paginates(self):
        rc, r = smoke_json(opts=("--call", "echo_upper", "--args", '{"text": "hi"}'))
        self.assertEqual(rc, 0, r["findings"])
        self.assertEqual(r["era"], "modern")
        self.assertEqual(r["protocolVersion"], "2026-07-28")
        self.assertEqual(r["tools"], ["echo_upper", "ping_time"])  # two pages of one tool each
        self.assertEqual(r["serverInfo"]["name"], "fake-modern")
        self.assertTrue(r["call"]["hasStructuredContent"])
        self.assertIn("HI", r["call"]["text"])
        self.assertEqual(r["exitCode"], 0)  # child closed cleanly on stdin EOF

    def test_dual_era_server_stays_modern(self):
        rc, r = smoke_json("--era", "dual")
        self.assertEqual((rc, r["era"]), (0, "modern"))

    def test_forced_modern_against_legacy_fails(self):
        rc, r = smoke_json("--era", "legacy", opts=("--era", "modern"))
        self.assertEqual(rc, 1)
        self.assertIn("protocol", rules(r))

    def test_missing_structured_content(self):
        rc, r = smoke_json("--no-structured", opts=("--call", "echo_upper", "--args", '{"text": "x"}'))
        self.assertEqual(rc, 1)
        self.assertIn("structured-missing", rules(r))

    def test_tool_error_is_warning_only(self):
        rc, r = smoke_json(opts=("--call", "echo_upper", "--args", '{"text": 5}'))
        self.assertEqual(rc, 0)
        self.assertTrue(r["call"]["isError"])
        self.assertIn("call-tool-error", rules(r))
        rc, _ = smoke_json(opts=("--call", "echo_upper", "--args", '{"text": 5}', "--fail-on", "warn"))
        self.assertEqual(rc, 1)

    def test_unknown_tool_call(self):
        rc, r = smoke_json(opts=("--call", "nope"))
        self.assertEqual(rc, 1)
        self.assertIn("call-unknown-tool", rules(r))


class SmokeLegacy(unittest.TestCase):
    def test_legacy_error_falls_back_to_initialize(self):
        rc, r = smoke_json("--era", "legacy")
        self.assertEqual(rc, 0)
        self.assertEqual(r["era"], "legacy")
        self.assertEqual(r["protocolVersion"], "2025-11-25")
        self.assertIn("legacy-only", rules(r))
        self.assertEqual(r["tools"], ["echo_upper", "ping_time"])

    def test_silent_legacy_falls_back_after_probe_timeout(self):
        t0 = time.monotonic()
        rc, r = smoke_json("--era", "legacy", "--silent-unknown", opts=("--probe-timeout", "0.5"))
        self.assertEqual((rc, r["era"]), (0, "legacy"))
        self.assertLess(time.monotonic() - t0, 30)

    def test_forced_legacy_on_dual_server(self):
        rc, r = smoke_json("--era", "dual", opts=("--era", "legacy"))
        self.assertEqual((rc, r["era"]), (0, "legacy"))
        self.assertIn("legacy-forced", rules(r))


class SmokeProblems(unittest.TestCase):
    def test_bad_tools_reported(self):
        rc, r = smoke_json("--tools", "bad")
        self.assertEqual(rc, 1)
        got = rules(r)
        for rule in ("name-invalid", "description-missing", "schema-too-broad", "param-no-description",
                     "param-no-type", "param-free-object", "required-unknown", "name-not-portable",
                     "input-schema-missing", "name-duplicate"):
            self.assertIn(rule, got)

    def test_stdout_noise(self):
        rc, r = smoke_json("--noise")
        self.assertEqual(rc, 1)
        self.assertIn("stdout-noise", rules(r))

    def test_crash_and_hang(self):
        rc, r = smoke_json("--crash")
        self.assertEqual(rc, 1)
        self.assertIn("protocol", rules(r))
        t0 = time.monotonic()
        rc, _, _ = run(smoke, ["--json", "--timeout", "1", "--probe-timeout", "0.5", "--",
                            sys.executable, FAKE, "--hang"])
        self.assertEqual(rc, 1)
        self.assertLess(time.monotonic() - t0, 20)  # child killed, no hang

    def test_usage_errors(self):
        self.assertEqual(run(smoke, [])[0], 2)
        self.assertEqual(run(smoke, ["--help"])[0], 0)
        self.assertEqual(run(smoke, ["--bogus", "--", sys.executable, FAKE])[0], 2)
        self.assertEqual(run(smoke, ["--args", "[1]", "--", sys.executable, FAKE])[0], 2)
        self.assertEqual(run(smoke, ["--args", "{bad", "--", sys.executable, FAKE])[0], 2)
        self.assertEqual(run(smoke, ["--timeout", "0", "--", sys.executable, FAKE])[0], 2)
        self.assertEqual(run(smoke, ["--", str(REPO / "no-such-binary-xyz")])[0], 2)

    def test_lint_tool_unit(self):
        f = []
        smoke.lint_tool({"name": "ok_tool", "description": "A tool that is described well enough.",
                         "inputSchema": {"type": "object", "additionalProperties": False}}, f)
        self.assertEqual(f, [])
        f = []
        smoke.lint_tool({"name": "a.b", "description": "Dots are legal in MCP but not portable.",
                         "inputSchema": {"type": "array"}}, f)
        self.assertEqual({x.rule for x in f}, {"name-not-portable", "input-schema-type", "schema-open-empty"})


class ToolLint(unittest.TestCase):
    def test_good_assets_clean(self):
        rc, out, _ = run(tlint, [str(DESIGN / "assets/good-tools.json"), "--json"])
        r = json.loads(out)
        self.assertEqual(rc, 0)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["stats"]["formats"], ["anthropic"])

    def test_bad_assets(self):
        rc, out, _ = run(tlint, [str(DESIGN / "assets/bad-tools.json"), "--json"])
        r = json.loads(out)
        self.assertEqual(rc, 1)
        got = {(f["rule"], f["tool"]) for f in r["findings"]}
        for item in (("name-vague", "do_action"), ("param-should-enum", "do_action.action"),
                     ("param-free-object", "do_action.data"), ("required-missing", "do_action"),
                     ("destructive-no-confirm", "delete_user"), ("destructive-no-confirm", "send_email"),
                     ("name-invalid", "get user info"), ("required-unknown", "get user info"),
                     ("param-should-enum", "export_report.format"), ("name-duplicate", "search"),
                     ("schema-open", "search"), ("overlap", "send_email ~ email_send"),
                     ("no-idempotency-key", "send_email"), ("no-pagination", "search")):
            self.assertIn(item, got)
        self.assertEqual(r["counts"]["error"], 3)

    def write(self, obj):
        d = tempfile.mkdtemp()
        p = Path(d) / "tools.json"
        p.write_text(json.dumps(obj), encoding="utf-8")
        return str(p)

    def test_formats_detected(self):
        mcp = {"jsonrpc": "2.0", "id": 1, "result": {"tools": [
            {"name": "get_weather", "description": "Get current weather for a city. Use when the user asks about weather.",
             "inputSchema": {"type": "object", "properties": {"city": {"type": "string", "description": "City name"}},
                             "required": ["city"]}}]}}
        rc, out, _ = run(tlint, [self.write(mcp), "--json"])
        self.assertEqual((rc, json.loads(out)["stats"]["formats"]), (0, ["mcp"]))
        flat = [{"type": "function", "name": "get_weather", "description": mcp["result"]["tools"][0]["description"],
                 "parameters": mcp["result"]["tools"][0]["inputSchema"]}]
        rc, out, _ = run(tlint, [self.write(flat), "--json"])
        self.assertEqual((rc, json.loads(out)["stats"]["formats"]), (0, ["openai"]))

    def test_destructive_with_dry_run_ok_and_huge(self):
        tools = [{"name": "delete_file", "description": "Delete one file inside the workspace. Use only when asked.",
                  "input_schema": {"type": "object", "required": ["path"], "additionalProperties": False,
                                   "properties": {"path": {"type": "string", "description": "Relative path"},
                                                  "dry_run": {"type": "boolean", "description": "Preview only"}}}}]
        rc, out, _ = run(tlint, [self.write(tools), "--json"])
        self.assertEqual(rc, 0, out)
        props = {f"p{i}": {"type": "string", "description": "x"} for i in range(25)}
        big = [{"name": "configure_widget", "description": "Configure a widget. Use when the user changes settings.",
                "input_schema": {"type": "object", "properties": props, "required": ["p0"]}}]
        rc, out, _ = run(tlint, [self.write(big), "--json"])
        self.assertIn("schema-huge", {f["rule"] for f in json.loads(out)["findings"]})

    def test_many_tools_and_size(self):
        tools = [{"name": f"tool_{i}_{'abcdefghij'[i % 10]}", "description": "D" * 900,
                  "input_schema": {"type": "object", "additionalProperties": False}} for i in range(40)]
        rc, out, _ = run(tlint, [self.write(tools), "--json", "--overlap", "1.0"])
        got = {f["rule"] for f in json.loads(out)["findings"]}
        self.assertTrue({"too-many-tools", "list-too-large"} <= got)
        self.assertEqual(rc, 1)

    def test_input_errors(self):
        self.assertEqual(run(tlint, [str(REPO / "nope.json")])[0], 2)
        self.assertEqual(run(tlint, [self.write({"x": 1})])[0], 2)
        self.assertEqual(run(tlint, [self.write([])])[0], 2)
        self.assertEqual(run(tlint, [self.write([]), "--overlap", "5"])[0], 2)
        self.assertEqual(run(tlint, ["--help"])[0], 0)
        self.assertEqual(run(tlint, [])[0], 2)
        d = tempfile.mkdtemp()
        p = Path(d) / "bad.json"
        p.write_text("{not json", encoding="utf-8")
        self.assertEqual(run(tlint, [str(p)])[0], 2)

    def test_unrecognised_entry(self):
        rc, out, _ = run(tlint, [self.write([42]), "--json"])
        self.assertEqual(rc, 1)
        self.assertIn("unrecognised-tool", {f["rule"] for f in json.loads(out)["findings"]})


if __name__ == "__main__":
    unittest.main()
