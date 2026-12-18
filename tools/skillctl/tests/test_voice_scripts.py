"""Tests for scripts in the voice-agent skills."""

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lb = load("skills/13-voice-agents/voice-latency-budget/scripts/latency_budget.py", "latency_budget")
LB_ASSETS = REPO / "skills/13-voice-agents/voice-latency-budget/assets"


class LatencyBudgetTests(unittest.TestCase):
    BUDGET = {"stages": {"llm": {"from": "a", "to": "b", "p95_ms": 500}},
              "total": {"from": "a", "to": "c", "p50_ms": 800}}

    def test_percentile_matches_numpy_linear(self):
        vals = [10, 20, 30, 40]
        self.assertEqual(lb.percentile(vals, 50), 25)
        self.assertAlmostEqual(lb.percentile(vals, 95), 38.5)
        self.assertEqual(lb.percentile([7], 95), 7)
        with self.assertRaises(ValueError):
            lb.percentile([], 50)

    def test_pass_and_fail(self):
        ok = [{"a": 0, "b": 300, "c": 700}, {"a": 0, "b": 400, "c": 750}]
        self.assertTrue(lb.evaluate(ok, self.BUDGET)["ok"])
        slow = ok + [{"a": 0, "b": 2000, "c": 2100}]
        rep = lb.evaluate(slow, self.BUDGET)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("llm: p95_ms" in p for p in rep["problems"]))

    def test_negative_span_fails_not_hidden(self):
        rep = lb.evaluate([{"a": 100, "b": 50, "c": 900}], self.BUDGET)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["stages"][0]["negative"], 1)

    def test_missing_and_min_turns(self):
        rep = lb.evaluate([{"a": 0, "c": 500}, {"a": 0, "b": "x", "c": 500}], self.BUDGET, min_turns=1)
        self.assertEqual(rep["stages"][0]["missing"], 2)
        self.assertFalse(rep["ok"])  # llm stage has 0 usable turns
        rep2 = lb.evaluate([{"a": 0, "b": 10, "c": 20}], self.BUDGET, min_turns=5)
        self.assertFalse(rep2["ok"])

    def test_bool_and_nan_not_numbers(self):
        rep = lb.evaluate([{"a": True, "b": float("nan"), "c": 5}], self.BUDGET)
        self.assertEqual(rep["stages"][0]["missing"], 1)

    def test_bad_budget(self):
        for bad in ({}, {"stages": {"x": {"from": "a"}}}, {"stages": {"x": {"from": "a", "to": "b", "p95_ms": -1}}},
                    {"stages": []}, []):
            with self.assertRaises(ValueError):
                lb.validate_budget(bad)

    def test_cli_example_assets_pass_and_exit_codes(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = lb.main([str(LB_ASSETS / "turns.example.jsonl"), "--budget", str(LB_ASSETS / "budget.example.json"),
                          "--min-turns", "20"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("RESULT: PASS", out.getvalue())
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "t.jsonl"
            bad.write_text('{"a": 1}\nnot json\n', encoding="utf-8")
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(lb.main([str(bad), "--budget", str(LB_ASSETS / "budget.example.json")]), 2)
            tight = Path(d) / "b.json"
            tight.write_text(json.dumps({"total": {"from": "user_speech_end", "to": "bot_audio_start", "p95_ms": 100}}))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(lb.main([str(LB_ASSETS / "turns.example.jsonl"), "--budget", str(tight)]), 1)


if __name__ == "__main__":
    unittest.main()
