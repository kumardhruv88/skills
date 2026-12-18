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


vt = load("skills/13-voice-agents/voice-agent-threat-model/scripts/voice_threat_check.py", "voice_threat_check")
VT_ASSETS = REPO / "skills/13-voice-agents/voice-agent-threat-model/assets"


class VoiceThreatCheckTests(unittest.TestCase):
    def rules(self, design):
        return {f["rule"] for f in vt.check(design)}

    def test_example_flags_expected_highs(self):
        design = json.loads((VT_ASSETS / "design.example.json").read_text(encoding="utf-8"))
        highs = {f["rule"] for f in vt.check(design) if f["severity"] == "high"}
        self.assertEqual(highs, {"voiceprint-only-auth", "unconfirmed-action", "recording-without-notice",
                                 "clone-without-consent"})

    def test_hardened_is_clean_and_cli_codes(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(vt.main([str(VT_ASSETS / "design.hardened.json")]), 0)
            self.assertEqual(vt.main([str(VT_ASSETS / "design.example.json")]), 1)

    def test_unauthenticated_sensitive_and_secrets(self):
        r = self.rules({"auth": {"method": "none"}, "public_entry": False, "ai_disclosure": True,
                        "tools": [{"name": "lookup", "sensitive_data": True}], "secrets_in_prompt": True})
        self.assertEqual(r, {"unauthenticated-sensitive-data", "secrets-in-prompt"})

    def test_voiceprint_with_second_factor_ok(self):
        r = self.rules({"auth": {"method": "voiceprint", "second_factor": True}, "public_entry": False,
                        "ai_disclosure": True, "tools": [{"name": "t", "side_effect": True, "confirmation": "human"}]})
        self.assertEqual(r, set())

    def test_verbal_confirmation_only_flagged_for_risky(self):
        base = {"auth": {"method": "otp"}, "public_entry": False, "ai_disclosure": True}
        low = dict(base, tools=[{"name": "book", "side_effect": True, "confirmation": "verbal"}])
        risky = dict(base, tools=[{"name": "pay", "side_effect": True, "irreversible": True, "confirmation": "verbal"}])
        self.assertEqual(self.rules(low), set())
        self.assertEqual(self.rules(risky), {"verbal-only-confirmation"})

    def test_public_default_and_limits(self):
        r = self.rules({"ai_disclosure": True, "limits": {"max_call_seconds": True}})
        self.assertIn("missing-limit-max-call-seconds", r)  # bool is not a number
        self.assertIn("missing-limit-max-concurrent-calls", r)

    def test_string_booleans_rejected(self):
        for bad in ({"ai_disclosure": "true"}, {"tools": [{"name": "x", "side_effect": "false"}]},
                    {"recording": {"audio": True, "consent_prompt": "yes"}}, {"auth": {"method": "otp", "second_factor": 1}},
                    {"auth": {"method": "fingerprint"}}, {"tools": [{"name": "x", "confirmation": "maybe"}]},
                    {"tools": "x"}, []):
            with self.assertRaises(ValueError, msg=bad):
                vt.check(bad)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "d.json"
            p.write_text('{"ai_disclosure": "true"}', encoding="utf-8")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(vt.main([str(p)]), 2)

    def test_retention(self):
        rec = {"audio": True, "consent_prompt": True}
        self.assertIn("no-retention-limit", self.rules({"public_entry": False, "ai_disclosure": True, "recording": rec}))
        self.assertIn("long-retention", self.rules({"public_entry": False, "ai_disclosure": True,
                                                     "recording": dict(rec, retention_days=800)}))


st = load("skills/13-voice-agents/stt-selection/scripts/stt_score.py", "stt_score")
ST_ASSETS = REPO / "skills/13-voice-agents/stt-selection/assets"


class SttScoreTests(unittest.TestCase):
    def row(self, rep, system, lang="ALL"):
        return next(r for r in rep["results"] if r["system"] == system and r["lang"] == lang)

    def test_align_counts(self):
        self.assertEqual(st.align("a b c".split(), "a b c".split()), (0, 0, 0))
        self.assertEqual(st.align("a b c".split(), "a x c".split()), (1, 0, 0))
        self.assertEqual(st.align("a b c".split(), "a c".split()), (0, 1, 0))
        self.assertEqual(st.align("a b c".split(), "a b c d".split()), (0, 0, 1))
        self.assertEqual(st.align([], ["x"]), (0, 0, 1))
        self.assertEqual(sum(st.align(list("kitten"), list("sitting"))), 3)

    def test_normalize_keeps_indic_marks_and_strips_punct(self):
        self.assertEqual(st.normalize("Hello, World!  It\u2019s OK."), "hello world its ok")
        self.assertEqual(st.normalize("चाहिए।"), "चाहिए")
        self.assertEqual(st.normalize("\uff21\uff22"), "ab")  # NFKC full-width

    def test_corpus_level_not_average(self):
        rows = [{"ref": "a", "hyps": {"s": "b"}}, {"ref": "a b c d e f g h i j", "hyps": {"s": "a b c d e f g h i j"}}]
        r = self.row(st.score(rows), "s")
        self.assertAlmostEqual(r["wer"], 1 / 11, places=4)  # average of rates would be 0.5

    def test_hallucination_keywords_and_missing(self):
        rows = [{"ref": "", "hyps": {"s": "thanks for watching", "t": ""}},
                {"ref": "call 4521 now", "hyps": {"s": "call 4521 now"}, "keywords": ["4521"]}]
        rep = st.score(rows)
        s, t = self.row(rep, "s"), self.row(rep, "t")
        self.assertEqual((s["hallucinations"], s["silence_clips"]), (1, 1))
        self.assertEqual(s["keyword_recall"], 1.0)
        self.assertEqual((t["hallucinations"], t["missing"]), (0, 1))
        self.assertEqual(len(rep["results"]), 2)  # single language: no duplicate per-language rows

    def test_example_and_gate(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(st.main([str(ST_ASSETS / "results.example.jsonl")]), 0)
        self.assertIn("faster-whisper-small-int8", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(st.main([str(ST_ASSETS / "results.example.jsonl"), "--system", "vosk-small-en", "--max-wer", "0.2"]), 1)
            self.assertEqual(st.main([str(ST_ASSETS / "results.example.jsonl"), "--system", "faster-whisper-small-int8", "--max-wer", "0.25"]), 0)
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(st.main([str(ST_ASSETS / "results.example.jsonl"), "--system", "nope", "--max-wer", "0.2"]), 2)

    def test_bad_input(self):
        with tempfile.TemporaryDirectory() as d:
            for content in ('{"ref": "a"}', '{"ref": "a", "hyps": {"s": 1}}', '{"ref": 3, "hyps": {"s": "a"}}', "",
                            '{"ref": "a", "hyps": {"s": "a"}, "keywords": "a"}'):
                p = Path(d) / "r.jsonl"
                p.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError, msg=content):
                    st.load(p)


pf = load("skills/13-voice-agents/build-voice-agent-pipecat/scripts/preflight.py", "preflight")


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PreflightTests(unittest.TestCase):
    def test_python_version(self):
        self.assertTrue(pf.check_python((3, 11, 0))["ok"])
        self.assertFalse(pf.check_python((3, 10, 9))["ok"])

    def test_ollama_root_and_model_match(self):
        self.assertEqual(pf._ollama_root("http://localhost:11434/v1"), "http://localhost:11434")
        self.assertEqual(pf._ollama_root("http://h:1/v1/"), "http://h:1")
        with self.assertRaises(ValueError):
            pf._ollama_root("file:///etc/passwd")
        self.assertTrue(pf.model_matches("llama3.2", ["llama3.2:latest"]))
        self.assertTrue(pf.model_matches("llama3.2:3b", ["llama3.2:3b"]))
        self.assertFalse(pf.model_matches("llama3.2:3b", ["llama3.2:1b"]))

    def test_check_ollama_up_down(self):
        body = json.dumps({"models": [{"name": "llama3.2:3b"}]}).encode()
        seen = []
        def ok(url, timeout):
            seen.append(url)
            return _Resp(body)
        res = pf.check_ollama("http://localhost:11434/v1", "llama3.2:3b", opener=ok)
        self.assertEqual(seen, ["http://localhost:11434/api/tags"])
        self.assertTrue(all(r["ok"] for r in res))
        self.assertFalse(pf.check_ollama("http://localhost:11434/v1", "qwen3:8b", opener=ok)[1]["ok"])
        def down(url, timeout):
            raise pf.urllib.error.URLError("refused")
        self.assertFalse(pf.check_ollama("http://localhost:11434/v1", "x", opener=down)[0]["ok"])
        self.assertFalse(pf.check_ollama("ftp://x", "x", opener=ok)[0]["ok"])

    def test_extras(self):
        res = pf.check_extras(find_spec=lambda m: None)
        self.assertTrue(all(not r["ok"] and "pipecat-ai[" in r["detail"] for r in res))


if __name__ == "__main__":
    unittest.main()
