"""Tests for scripts in the LLMOps skills."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
GW = REPO / "skills/10-llmops-gateways/llm-gateway-setup"


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gc = load("skills/10-llmops-gateways/llm-gateway-setup/scripts/gateway_check.py", "gateway_check")


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class GatewayLintTests(unittest.TestCase):
    def rules(self, text):
        return {(f.severity, f.rule) for f in gc.lint_text(text)}

    def test_example_config_is_clean(self):
        rc, out, _ = run(gc.main, ["lint", str(GW / "assets/litellm-config.yaml")])
        self.assertEqual(rc, 0, out)
        self.assertEqual(gc.lint_text((GW / "assets/litellm-config.yaml").read_text(encoding="utf-8")), [])

    def test_bad_config_findings(self):
        rules = self.rules((GW / "evals/bad-config.yaml").read_text(encoding="utf-8"))
        for expected in [("high", "literal-secret"), ("high", "default-master-key"),
                         ("medium", "wildcard-model"), ("medium", "prompts-in-logs"),
                         ("medium", "no-fallbacks"), ("medium", "no-timeout"), ("low", "no-retries")]:
            self.assertIn(expected, rules)
        rc, out, _ = run(gc.main, ["lint", str(GW / "evals/bad-config.yaml")])
        self.assertEqual(rc, 1)
        self.assertNotIn("sk-fake", out, "secret values must not be printed")

    def test_missing_master_key_is_high(self):
        self.assertIn(("high", "no-master-key"), self.rules("model_list: []\n"))

    def test_env_refs_and_comments_are_not_secrets(self):
        text = ("general_settings:\n  master_key: \"os.environ/KEY\"  # sk-1234 in a comment\n"
                "  database_url: ${DATABASE_URL}\n# api_key: sk-commented-out\n"
                "router_settings:\n  timeout: 30\n  num_retries: 1\n  fallbacks: [{\"a\": [\"b\"]}]\n")
        self.assertEqual(gc.lint_text(text), [])

    def test_hash_inside_quotes_is_not_a_comment(self):
        rules = self.rules("general_settings:\n  master_key: \"abc#def\"\n")
        self.assertIn(("high", "literal-secret"), rules)

    def test_fail_on_threshold_and_json(self):
        path = GW / "assets/litellm-config.yaml"
        rc, out, _ = run(gc.main, ["lint", str(path), "--fail-on", "low", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["failing"], 0)

    def test_usage_errors(self):
        self.assertEqual(run(gc.main, ["lint", str(GW / "missing.yaml")])[0], 2)
        self.assertEqual(run(gc.main, [])[0], 2)
        with mock.patch.dict(os.environ, {"GATEWAY_KEY": ""}):
            self.assertEqual(run(gc.main, ["smoke", "--base-url", "http://127.0.0.1:1", "--model", "m"])[0], 2)
        with mock.patch.dict(os.environ, {"GATEWAY_KEY": "k"}):
            self.assertEqual(run(gc.main, ["smoke", "--base-url", "file:///etc", "--model", "m"])[0], 2)


class _StubGateway(BaseHTTPRequestHandler):
    good_key = "sk-good"
    require_auth = True

    def log_message(self, *args):  # keep test output quiet
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        return not self.require_auth or self.headers.get("Authorization") == f"Bearer {self.good_key}"

    def do_GET(self):
        if self.path == "/health/liveliness":
            return self._send(200, "I'm alive!")
        if self.path == "/v1/models":
            if not self._authed():
                return self._send(401, {"error": {"message": "auth"}})
            return self._send(200, {"data": [{"id": "chat-default"}, {"id": "chat-small"}]})
        self._send(404, {})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        if not self._authed():
            return self._send(401, {"error": {"message": "auth"}})
        self._send(200, {"model": body["model"], "choices": [{"message": {"role": "assistant", "content": "OK"}}]})


class GatewaySmokeTests(unittest.TestCase):
    def serve(self, require_auth=True):
        handler = type("H", (_StubGateway,), {"require_auth": require_auth})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def test_locked_down_gateway_passes(self):
        url = self.serve()
        with mock.patch.dict(os.environ, {"GATEWAY_KEY": "sk-good"}):
            rc, out, _ = run(gc.main, ["smoke", "--base-url", url + "/v1/", "--model", "chat-default"])
        self.assertEqual(rc, 0, out)
        self.assertIn("5/5 checks passed", out)
        self.assertNotIn("sk-good", out)

    def test_open_gateway_fails(self):
        url = self.serve(require_auth=False)
        with mock.patch.dict(os.environ, {"GATEWAY_KEY": "sk-good"}):
            rc, out, _ = run(gc.main, ["smoke", "--base-url", url, "--model", "chat-default", "--json"])
        self.assertEqual(rc, 1)
        failed = {r["check"] for r in json.loads(out)["results"] if not r["ok"]}
        self.assertEqual(failed, {"rejects-no-key", "rejects-wrong-key"})

    def test_unknown_alias_and_unreachable(self):
        url = self.serve()
        with mock.patch.dict(os.environ, {"GATEWAY_KEY": "sk-good"}):
            rc, out, _ = run(gc.main, ["smoke", "--base-url", url, "--model", "nope", "--skip-chat"])
            self.assertEqual(rc, 1)
            self.assertIn("not visible", out)
            rc, out, _ = run(gc.main, ["smoke", "--base-url", "http://127.0.0.1:9", "--model", "m",
                                       "--timeout", "2", "--skip-chat"])
        self.assertEqual(rc, 1)
        self.assertIn("request failed", out)


if __name__ == "__main__":
    unittest.main()
