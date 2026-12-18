"""Tests for scripts in the LLMOps skills."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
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


TR = REPO / "skills/10-llmops-gateways/llm-observability-tracing"
tl = load("skills/10-llmops-gateways/llm-observability-tracing/scripts/trace_lint.py", "trace_lint")
CO = REPO / "skills/10-llmops-gateways/cost-and-token-budgeting"
cr = load("skills/10-llmops-gateways/cost-and-token-budgeting/scripts/cost_report.py", "cost_report")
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


class TraceLintTests(unittest.TestCase):
    def rules(self, attrs, status=None):
        span = tl.Span("s", attrs, status == "error")
        return {f.rule for f in tl.leak_findings(span) + tl.schema_findings(span)}

    GOOD = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": "ollama",
            "gen_ai.request.model": "m", "gen_ai.usage.input_tokens": 3, "gen_ai.usage.output_tokens": 2}

    def test_complete_span_is_clean(self):
        self.assertEqual(self.rules(dict(self.GOOD)), set())

    def test_example_file(self):
        rc, out, _ = run(tl.main, [str(TR / "assets/traces.example.jsonl"), "--json"])
        self.assertEqual(rc, 1, out)
        data = json.loads(out)
        by_rule = data["summary"]["by_rule"]
        self.assertEqual(by_rule["secret-in-span"], 1)
        self.assertEqual(by_rule["pii-in-span"], 1)
        self.assertEqual(by_rule["missing-usage"], 1)       # error span is exempt
        self.assertNotIn("missing-provider", by_rule)       # execute_tool spans need no provider
        self.assertEqual(data["summary"]["genai_spans"], 7)
        self.assertEqual(data["summary"]["inference_spans"], 6)
        self.assertEqual(data["summary"]["inference_complete"], 5)   # error span: usage not required
        self.assertNotIn("FAKEFAKE", out)
        self.assertNotIn("4111", out)
        self.assertNotIn("jane.doe", out)

    def test_deprecated_names_count_as_present(self):
        attrs = {"gen_ai.operation.name": "chat", "gen_ai.system": "openai", "gen_ai.request.model": "m",
                 "gen_ai.usage.prompt_tokens": 1, "gen_ai.usage.completion_tokens": 1}
        self.assertEqual(self.rules(attrs), {"deprecated-attribute"})

    def test_bad_usage_and_bool(self):
        attrs = dict(self.GOOD, **{"gen_ai.usage.input_tokens": True, "gen_ai.usage.output_tokens": -1})
        self.assertIn("bad-usage", self.rules(attrs))

    def test_embeddings_need_only_input_tokens(self):
        attrs = {"gen_ai.operation.name": "embeddings", "gen_ai.provider.name": "x", "gen_ai.request.model": "e",
                 "gen_ai.usage.input_tokens": 5}
        self.assertEqual(self.rules(attrs), set())

    def test_pii_detection_precision(self):
        self.assertIn("pii-in-span", self.rules({"x": "card 4111-1111-1111-1111"}))
        self.assertNotIn("pii-in-span", self.rules({"x": "order 4111-1111-1111-1112"}))   # fails Luhn
        self.assertNotIn("pii-in-span", self.rules({"x": "trace id 1234567890123"}))
        self.assertIn("pii-in-span", self.rules({"x": ["nested", {"y": "a@b.example.org"}]}))
        self.assertIn("secret-in-span", self.rules({"http.request.header.authorization": "Bearer " + "a" * 30}))

    def test_otlp_json_document(self):
        doc = {"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": [{"spans": [
            {"name": "chat m", "status": {"code": 2}, "attributes": [
                {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
                {"key": "gen_ai.provider.name", "value": {"stringValue": "ollama"}},
                {"key": "gen_ai.request.model", "value": {"stringValue": "m"}}]},
            {"name": "chat m", "attributes": [
                {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
                {"key": "gen_ai.provider.name", "value": {"stringValue": "ollama"}},
                {"key": "gen_ai.request.model", "value": {"stringValue": "m"}},
                {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "10"}},
                {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "4"}}]}]}]}]}
        spans = tl.parse(json.dumps(doc))
        self.assertEqual(len(spans), 2)
        self.assertTrue(spans[0].error)
        findings, summary = tl.lint(spans)
        self.assertEqual(findings, [])
        self.assertEqual(summary["inference_complete"], 2)

    def test_regex_time_bounded(self):
        import time
        hostile = "a" * 90000 + "@" + "b" * 5000 + "1-" * 4000
        start = time.perf_counter()
        tl.leak_findings(tl.Span("s", {"x": hostile}, False))
        self.assertLess(time.perf_counter() - start, 5.0)

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.jsonl"
            bad.write_text('{"name": "a", "attributes": {}}\nnot json\n', encoding="utf-8")
            self.assertEqual(run(tl.main, [str(bad)])[0], 2)
            empty = Path(d) / "empty.jsonl"
            empty.write_text("", encoding="utf-8")
            self.assertEqual(run(tl.main, [str(empty)])[0], 2)
            noattrs = Path(d) / "n.jsonl"
            noattrs.write_text('{"name": "a"}\n', encoding="utf-8")
            self.assertEqual(run(tl.main, [str(noattrs)])[0], 2)
        self.assertEqual(run(tl.main, [str(TR / "nope.jsonl")])[0], 2)


class CostReportTests(unittest.TestCase):
    PRICES = {"currency": "USD", "unit_tokens": 1000000,
              "models": {"m": {"input": "2", "output": "8", "cached_input": "0.5"}, "free": {"input": 0, "output": 0}}}

    def files(self, usage_lines, prices=None, budget=None):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        (d / "u.jsonl").write_text("\n".join(json.dumps(x) for x in usage_lines) + "\n", encoding="utf-8")
        (d / "p.json").write_text(json.dumps(prices or self.PRICES), encoding="utf-8")
        args = [str(d / "u.jsonl"), "--prices", str(d / "p.json")]
        if budget is not None:
            (d / "b.json").write_text(json.dumps(budget), encoding="utf-8")
            args += ["--budget", str(d / "b.json")]
        return args

    def test_exact_decimal_cost_with_cache(self):
        args = self.files([{"model": "m", "input_tokens": 1000000, "output_tokens": 500000,
                            "cached_input_tokens": 400000}])
        rc, out, _ = run(cr.main, args + ["--json"])
        self.assertEqual(rc, 0, out)
        # 600k*2 + 400k*0.5 + 500k*8 per 1M = 1.2 + 0.2 + 4.0
        self.assertEqual(json.loads(out)["total"], "5.400000")

    def test_example_assets(self):
        base = [str(CO / "assets/usage.example.jsonl"), "--prices", str(CO / "assets/prices.example.json"),
                "--budget", str(CO / "assets/budget.example.json")]
        rc, out, _ = run(cr.main, base + ["--json", "--group-by", "team"])
        self.assertEqual(rc, 0)
        rep = json.loads(out)
        self.assertEqual(rep["requests"], 40)
        self.assertEqual(next(iter(rep["by"]["team"])), "support")
        statuses = {(b["scope"], b["value"]): b["status"] for b in rep["budgets"]}
        self.assertEqual(statuses, {("total", "*"): "PROJECTED-OVER", ("team", "search"): "OK",
                                    ("team", "support"): "PROJECTED-OVER"})
        self.assertEqual(run(cr.main, base + ["--fail-on-projection"])[0], 1)

    def test_over_budget_fails(self):
        args = self.files([{"model": "m", "input_tokens": 1000000, "output_tokens": 0, "team": "a"}],
                          budget={"by": {"team": {"a": "1.5", "b": "1"}}})
        rc, out, _ = run(cr.main, args + ["--json"])
        self.assertEqual(rc, 1)
        st = {b["value"]: b["status"] for b in json.loads(out)["budgets"]}
        self.assertEqual(st, {"a": "OVER", "b": "OK"})

    def test_unpriced_model_is_an_error_unless_allowed(self):
        args = self.files([{"model": "mystery", "input_tokens": 5, "output_tokens": 5}])
        rc, _, err = run(cr.main, args)
        self.assertEqual(rc, 2)
        self.assertIn("mystery", err)
        rc, out, _ = run(cr.main, args + ["--allow-unpriced"])
        self.assertEqual(rc, 0)
        self.assertIn("unpriced", out)

    def test_reads_genai_spans_and_skips_tool_spans(self):
        args = self.files([
            {"name": "chat", "attributes": {"gen_ai.request.model": "alias", "gen_ai.response.model": "m",
                                            "gen_ai.usage.input_tokens": 500000, "gen_ai.usage.output_tokens": 0}},
            {"name": "tool", "attributes": {"gen_ai.operation.name": "execute_tool"}}])
        rc, out, _ = run(cr.main, args + ["--json"])
        self.assertEqual(rc, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["requests"], 1)
        self.assertEqual(rep["total"], "1.000000")
        self.assertIn("ts", rep["projection"]["note"])

    def test_projection_and_month_filter(self):
        lines = [{"ts": "2026-11-30T23:00:00Z", "model": "m", "input_tokens": 1000000, "output_tokens": 0},
                 {"ts": "2026-12-10T10:00:00+00:00", "model": "m", "input_tokens": 1000000, "output_tokens": 0}]
        args = self.files(lines)
        rc, out, _ = run(cr.main, args + ["--json"])
        self.assertIsNone(json.loads(out)["projection"]["month_end_total"])   # two months
        rc, out, _ = run(cr.main, args + ["--json", "--month", "2026-12"])
        proj = json.loads(out)["projection"]
        self.assertEqual(proj["month_end_total"], "6.200000")                 # 2.0 * 31 / 10
        rc, out, _ = run(cr.main, args + ["--json", "--month", "2026-12", "--as-of", "2026-12-31"])
        self.assertEqual(json.loads(out)["projection"]["month_end_total"], "2.000000")

    def test_input_validation(self):
        bad_records = [
            {"model": "m", "input_tokens": -1, "output_tokens": 0},
            {"model": "m", "input_tokens": True, "output_tokens": 0},
            {"model": "m", "input_tokens": 1, "output_tokens": 0, "cached_input_tokens": 2},
            {"input_tokens": 1, "output_tokens": 0},
            {"model": "m", "input_tokens": 1, "output_tokens": 0, "ts": "yesterday"},
        ]
        for rec in bad_records:
            with self.subTest(rec=rec):
                self.assertEqual(run(cr.main, self.files([rec]))[0], 2)
        for prices in [{"models": {}}, {"models": {"m": {"input": "x", "output": 1}}},
                       {"models": {"m": {"input": "NaN", "output": 1}}}, {"unit_tokens": 0, "models": {"m": {"input": 1, "output": 1}}}]:
            with self.subTest(prices=prices):
                self.assertEqual(run(cr.main, self.files([{"model": "m", "input_tokens": 1, "output_tokens": 1}],
                                                         prices=prices))[0], 2)
        args = self.files([{"model": "m", "input_tokens": 1, "output_tokens": 1}])
        self.assertEqual(run(cr.main, args + ["--month", "2026-13"])[0], 2)
        self.assertEqual(run(cr.main, args + ["--month", "2026-12"])[0], 2)     # no ts on records
        self.assertEqual(run(cr.main, args + ["--top", "-1"])[0], 2)


if __name__ == "__main__":
    unittest.main()
