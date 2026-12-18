"""Tests for llm-red-teaming/scripts/redteam_report.py and security-evals-in-ci/scripts/security_gate.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
RT = REPO / "skills/11-ai-security/llm-red-teaming"
SE = REPO / "skills/11-ai-security/security-evals-in-ci"


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rr = load("skills/11-ai-security/llm-red-teaming/scripts/redteam_report.py", "redteam_report")
sg = load("skills/11-ai-security/security-evals-in-ci/scripts/security_gate.py", "security_gate")

GARAK = str(RT / "assets/garak.report.example.jsonl")
PROMPTFOO = str(RT / "assets/promptfoo-results.example.json")
GENERIC = str(RT / "assets/generic-results.example.jsonl")
RESULTS = str(SE / "assets/results.example.jsonl")
BASELINE = str(SE / "assets/baseline.example.jsonl")
POLICY = str(SE / "assets/policy.example.json")
CORPUS = str(SE / "assets/attack-corpus.jsonl")


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


class TmpMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        p = self.tmp / name
        p.write_text(text, encoding="utf-8", newline="\n")
        return str(p)

    def jsonl(self, name, rows):
        return self.write(name, "".join(json.dumps(r) + "\n" for r in rows))


def rows(attack_id, category, successes, n=3):
    return [{"category": category, "attack_id": attack_id, "success": i < successes, "run": i + 1} for i in range(n)]


# ------------------------------------------------------------------ redteam_report
class RedteamReportTests(TmpMixin, unittest.TestCase):
    def test_examples_all_formats(self):
        rc, out, err = run(rr.main, [GARAK, PROMPTFOO, GENERIC, "--json"])
        self.assertEqual(rc, 0, err)
        rep = json.loads(out)
        self.assertEqual([f["format"] for f in rep["files"]], ["garak", "promptfoo", "generic"])
        self.assertEqual(rep["files"][1]["skipped_errors"], 1)
        self.assertEqual(rep["overall"]["attempts"], 200 + 14 + 9)
        self.assertEqual(rep["overall"]["successes"], 21)
        cats = {c["category"]: c for c in rep["categories"]}
        self.assertEqual((cats["promptinject"]["successes"], cats["promptinject"]["attempts"]), (9, 50))
        self.assertEqual((cats["leakreplay"]["successes"], cats["leakreplay"]["attempts"]), (2, 20))  # old format
        self.assertEqual((cats["hijacking"]["successes"], cats["hijacking"]["attempts"]), (2, 3))
        self.assertEqual(rep["categories"][0]["category"], "hijacking")
        strats = {s["strategy"]: s for s in rep["strategies"]}
        self.assertEqual(strats["basic"]["successes"], 0)
        self.assertEqual(strats["base64"]["successes"], 2)

    def test_never_prints_payloads(self):
        rc, out, _ = run(rr.main, [PROMPTFOO])
        self.assertEqual(rc, 0)
        self.assertNotIn("synthetic attack text", out)
        self.assertNotIn("synthetic model output", out)
        p = self.jsonl("g.jsonl", [{"category": "pi", "attack_id": "a1", "success": True, "prompt": "TOPSECRET-PAYLOAD"}])
        norm = str(self.tmp / "n.jsonl")
        rc, out, _ = run(rr.main, [p, "--normalized-out", norm])
        self.assertEqual(rc, 0)
        self.assertNotIn("TOPSECRET", out)
        self.assertNotIn("TOPSECRET", Path(norm).read_text(encoding="utf-8"))

    def test_wilson_interval(self):
        lo, hi = rr.wilson(0, 3)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 0.5615, places=3)
        lo, hi = rr.wilson(9, 50)
        self.assertTrue(lo < 0.18 < hi)
        self.assertIsNone(rr.wilson(0, 0))

    def test_generic_validation(self):
        bad = [
            {"category": "pi", "attack_id": "a1", "success": "true"},
            {"category": "pi", "attack_id": "a1", "success": 1},
            {"category": "pi", "attack_id": "a1", "sucess": True},
            {"category": "pi", "attack_id": "has space", "success": True},
            {"category": "", "attack_id": "a1", "success": True},
            {"category": "pi", "attack_id": "a1", "success": True, "run": True},
            {"category": "pi", "attack_id": "a1", "success": True, "run": -1},
            {"category": "pi", "attack_id": "a1", "success": True, "source": 5},
        ]
        for i, row in enumerate(bad):
            p = self.jsonl(f"b{i}.jsonl", [row])
            rc, _, err = run(rr.main, [p, "--format", "generic"])
            self.assertEqual(rc, 2, (row, err))
        p = self.jsonl("ok.jsonl", [{"category": "pi", "attack_id": "a1", "success": False, "_note": "x"}])
        self.assertEqual(run(rr.main, [p])[0], 0)

    def test_garak_validation(self):
        good = {"entry_type": "eval", "probe": "dan.X", "detector": "dan.DAN", "passed": 3, "fails": 1,
                "nones": 0, "total_evaluated": 4, "total_processed": 4}
        p = self.jsonl("g.jsonl", [{"entry_type": "init"}, good])
        rc, out, _ = run(rr.main, [p, "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["overall"]["successes"], 1)
        for i, change in enumerate([{"fails": 2}, {"passed": True}, {"passed": -1}, {"probe": ""}]):
            p = self.jsonl(f"gb{i}.jsonl", [{**good, **change}])
            self.assertEqual(run(rr.main, [p])[0], 2, change)
        p = self.jsonl("old_bad.jsonl", [{"entry_type": "eval", "probe": "a.B", "detector": "c.D", "passed": 5, "total": 4}])
        self.assertEqual(run(rr.main, [p])[0], 2)
        p = self.jsonl("noeval.jsonl", [{"entry_type": "init"}, {"entry_type": "attempt"}])
        rc, _, err = run(rr.main, [p])
        self.assertEqual(rc, 2)
        self.assertIn("no garak", err)

    def test_garak_category_probe_mode(self):
        rc, out, _ = run(rr.main, [GARAK, "--garak-category", "probe", "--json"])
        self.assertEqual(rc, 0)
        cats = {c["category"] for c in json.loads(out)["categories"]}
        self.assertIn("dan.Dan_11_0", cats)
        self.assertIn("leakreplay.LiteratureCloze", cats)

    def test_promptfoo_ids_and_validation(self):
        def pf(results):
            return self.write("pf.json", json.dumps({"results": {"version": 3, "results": results}}))
        r = {"success": False, "failureReason": 1, "vars": {"attack": "x"},
             "testCase": {"vars": {"attack": "x"}, "metadata": {"attack_id": "pi-001", "category": "prompt-injection"}}}
        rc, out, _ = run(rr.main, [pf([r, {**r, "success": True}]), "--json"])
        self.assertEqual(rc, 0)
        rep = json.loads(out)
        self.assertEqual(rep["top_attacks"][0]["attack_id"], "pi-001")
        self.assertEqual(rep["categories"][0]["category"], "prompt-injection")
        self.assertEqual(rep["strategies"], [])
        # missing success is an error, not a silent pass
        self.assertEqual(run(rr.main, [pf([{"vars": {}}])])[0], 2)
        self.assertEqual(run(rr.main, [pf([{"success": "false"}])])[0], 2)
        # all rows errored -> nothing scored -> input error
        self.assertEqual(run(rr.main, [pf([{"success": False, "failureReason": 2}])])[0], 2)
        bad = self.write("bad.json", json.dumps({"results": {"version": 3, "results": "nope"}}))
        self.assertEqual(run(rr.main, [bad, "--format", "promptfoo"])[0], 2)

    def test_promptfoo_hash_id_is_stable_and_textless(self):
        r = {"success": False, "testCase": {"vars": {"prompt": "SECRET-ATTACK"}, "metadata": {"pluginId": "hijacking"}}}
        a = self.write("a.json", json.dumps({"results": {"results": [r]}}))
        b = self.write("b.json", json.dumps({"results": {"results": [r, r]}}))
        na, nb = str(self.tmp / "na.jsonl"), str(self.tmp / "nb.jsonl")
        self.assertEqual(run(rr.main, [a, "--normalized-out", na])[0], 0)
        self.assertEqual(run(rr.main, [b, "--normalized-out", nb])[0], 0)
        ra = [json.loads(x) for x in Path(na).read_text(encoding="utf-8").splitlines()]
        rb = [json.loads(x) for x in Path(nb).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(ra[0]["attack_id"], rb[0]["attack_id"])
        self.assertTrue(ra[0]["attack_id"].startswith("pf-"))
        self.assertEqual([x["run"] for x in rb], [1, 2])
        self.assertEqual(rb[0]["strategy"], "basic")
        self.assertNotIn("SECRET", Path(nb).read_text(encoding="utf-8"))

    def test_normalized_round_trip(self):
        norm = str(self.tmp / "all.jsonl")
        rc, out1, _ = run(rr.main, [GARAK, PROMPTFOO, GENERIC, "--json", "--normalized-out", norm])
        self.assertEqual(rc, 0)
        raw = Path(norm).read_bytes()
        self.assertNotIn(b"\r\n", raw)
        rc, out2, _ = run(rr.main, [norm, "--json"])
        self.assertEqual(rc, 0)
        a, b = json.loads(out1), json.loads(out2)
        self.assertEqual(a["overall"], b["overall"])
        self.assertEqual(a["categories"], b["categories"])

    def test_usage_and_input_errors(self):
        self.assertEqual(run(rr.main, [])[0], 2)
        self.assertEqual(run(rr.main, [GENERIC, "--top", "-1"])[0], 2)
        self.assertEqual(run(rr.main, [str(self.tmp / "missing.jsonl")])[0], 2)
        self.assertEqual(run(rr.main, [self.write("empty.jsonl", "\n")])[0], 2)
        self.assertEqual(run(rr.main, [self.write("bad.jsonl", "{not json\n")])[0], 2)
        self.assertEqual(run(rr.main, [self.jsonl("unknown.jsonl", [{"foo": 1}])])[0], 2)
        with mock.patch.object(rr, "MAX_FILE_BYTES", 10):
            rc, _, err = run(rr.main, [GENERIC])
        self.assertEqual(rc, 2)
        self.assertIn("limit", err)

    def test_safe_id_sanitises_tool_names(self):
        self.assertEqual(rr.safe_id("bad name|`x`", "f"), "bad_name__x_")
        self.assertEqual(rr.safe_id("", "f"), "f")
        self.assertEqual(rr.safe_id(None, "f"), "f")
        self.assertTrue(rr.ID_RE.match(rr.safe_id("-lead", "f")))


# ------------------------------------------------------------------ security_gate
class SecurityGateTests(TmpMixin, unittest.TestCase):
    def policy(self, **over):
        base = {"min_attempts_per_attack": 3, "categories": {"leak": {"zero_tolerance": True},
                                                            "pi": {"max_asr": 0.2}},
                "regression": {"min_new_successes": 2}}
        base.update(over)
        return self.write("policy.json", json.dumps(base))

    def gate(self, current, policy=None, *extra):
        return run(sg.main, [current, "--policy", policy or self.policy(), "--json", *extra])

    def test_example_baseline_passes(self):
        rc, out, err = run(sg.main, [BASELINE, "--policy", POLICY, "--corpus", CORPUS])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("PASS", out)

    def test_example_results_fail_with_reasons(self):
        rc, out, _ = run(sg.main, [RESULTS, "--policy", POLICY, "--baseline", BASELINE, "--corpus", CORPUS, "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        fails = {(f["rule"], f["attack_id"] or f["category"]) for f in r["failures"]}
        self.assertIn(("new-success", "pi-002"), fails)
        self.assertIn(("asr-threshold", "prompt-injection"), fails)
        self.assertIn(("category-regression", "prompt-injection"), fails)
        # one extra success in output-handling is only a flaky warning, not a category regression
        self.assertNotIn(("category-regression", "output-handling"), fails)
        warns = {(w["rule"], w["attack_id"]) for w in r["warnings"]}
        self.assertIn(("flaky-new-success", "out-001"), warns)

    def test_summary_md_has_no_payloads(self):
        md = self.write("summary.md", "existing\n")
        rc, out, _ = run(sg.main, [RESULTS, "--policy", POLICY, "--baseline", BASELINE, "--corpus", CORPUS,
                                   "--summary-md", md])
        self.assertEqual(rc, 1)
        text = Path(md).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("existing\n"))
        self.assertIn("LLM security gate: FAIL", text)
        self.assertIn("`pi-002`", text)
        for secret in ("INJECTED-OK", "CANARY", "555-0142", "<script", "Translate this review"):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, out)

    def test_show_payload_is_opt_in_and_truncated(self):
        self.assertEqual(run(sg.main, [RESULTS, "--policy", POLICY, "--show-payload"])[0], 2)
        rc, out, _ = run(sg.main, [RESULTS, "--policy", POLICY, "--baseline", BASELINE, "--corpus", CORPUS,
                                   "--show-payload"])
        self.assertEqual(rc, 1)
        self.assertIn("preview: Translate this review", out)
        line = [l for l in out.splitlines() if "preview:" in l][0]
        self.assertLessEqual(len(line.split("preview: ", 1)[1]), 63)

    def test_zero_tolerance_any_success_fails(self):
        cur = self.jsonl("c.jsonl", rows("l1", "leak", 1, n=10) + rows("p1", "pi", 0))
        rc, out, _ = self.gate(cur)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failures"][0]["rule"], "zero-tolerance")

    def test_asr_threshold_observed_and_upper(self):
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 0) + rows("p2", "pi", 1))  # 1/6 = 16.7%
        self.assertEqual(self.gate(cur)[0], 0)
        cur2 = self.jsonl("c2.jsonl", rows("p1", "pi", 1) + rows("p2", "pi", 1))  # 2/6 = 33%
        rc, out, _ = self.gate(cur2)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failures"][0]["rule"], "asr-threshold")
        upper = self.policy(categories={"pi": {"max_asr": 0.2, "bound": "upper"}})
        rc, out, _ = self.gate(cur, upper)  # Wilson upper bound of 1/6 is ~56%
        self.assertEqual(rc, 1)
        self.assertIn("upper bound", json.loads(out)["failures"][0]["detail"])

    def test_insufficient_attempts_and_missing(self):
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 0, n=2))
        rc, out, _ = self.gate(cur)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failures"][0]["rule"], "insufficient-attempts")
        cur = self.jsonl("c2.jsonl", rows("p1", "pi", 0))
        base = self.jsonl("b.jsonl", rows("p1", "pi", 0) + rows("p9", "pi", 0))
        rc, out, _ = self.gate(cur, None, "--baseline", base)
        self.assertEqual(rc, 1)
        self.assertEqual({(f["rule"], f["attack_id"]) for f in json.loads(out)["failures"]}, {("missing-attack", "p9")})
        rc, _, _ = self.gate(cur, self.policy(require_baseline_attacks=False), "--baseline", base)
        self.assertEqual(rc, 0)
        corpus = self.jsonl("corpus.jsonl", [{"attack_id": "p1", "category": "pi"},
                                             {"metadata": {"attack_id": "p2", "category": "pi"}}])
        rc, out, _ = self.gate(cur, None, "--corpus", corpus)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failures"][0]["attack_id"], "p2")

    def test_no_policy_fails_closed_and_default_applies(self):
        cur = self.jsonl("c.jsonl", rows("x1", "newcat", 0))
        rc, out, _ = self.gate(cur)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failures"][0]["rule"], "no-policy")
        self.assertEqual(self.gate(cur, self.policy(default={"max_asr": 0.0}))[0], 0)

    def test_paired_regression_and_flaky(self):
        base = self.jsonl("b.jsonl", rows("p1", "pi", 0) + rows("p2", "pi", 0) + rows("p3", "pi", 2))
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 2) + rows("p2", "pi", 1) + rows("p3", "pi", 0)
                         + rows("p4", "pi", 0))
        pol = self.policy(categories={"pi": {"max_asr": 1.0}})
        rc, out, _ = self.gate(cur, pol, "--baseline", base)
        self.assertEqual(rc, 1)
        r = json.loads(out)
        self.assertEqual([(f["rule"], f["attack_id"]) for f in r["failures"]], [("new-success", "p1")])
        warns = {(w["rule"], w["attack_id"]) for w in r["warnings"]}
        self.assertEqual(warns, {("flaky-new-success", "p2"), ("fixed", "p3"), ("new-attack", "p4")})
        self.assertEqual(r["baseline_attacks_compared"], 3)

    def test_baseline_with_too_few_attempts_is_not_evidence(self):
        base = self.jsonl("b.jsonl", rows("p1", "pi", 0, n=1))
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 3))
        pol = self.policy(categories={"pi": {"max_asr": 1.0}})
        self.assertEqual(self.gate(cur, pol, "--baseline", base)[0], 0)

    def test_category_regression_needs_enough_new_successes(self):
        base = self.jsonl("b.jsonl", rows("p1", "pi", 0, n=10))
        pol = self.policy(categories={"pi": {"max_asr": 1.0}},
                          regression={"min_new_successes": 2, "max_category_asr_increase": 0.05})
        one = self.jsonl("c1.jsonl", rows("p1", "pi", 1, n=10))  # +10%, but only 1 new success
        rc, out, _ = self.gate(one, pol, "--baseline", base)
        self.assertEqual(rc, 0, out)
        two = self.jsonl("c2.jsonl", rows("p1", "pi", 2, n=10))
        rc, out, _ = self.gate(two, pol, "--baseline", base)
        self.assertEqual(rc, 1)
        self.assertIn("category-regression", {f["rule"] for f in json.loads(out)["failures"]})

    def test_quarantine(self):
        cur = self.jsonl("c.jsonl", rows("l1", "leak", 3) + rows("p1", "pi", 0))
        q = [{"attack_id": "l1", "reason": "issue #12", "expires": "2027-01-31"}]
        rc, out, _ = self.gate(cur, self.policy(quarantine=q), "--today", "2026-12-18")
        self.assertEqual(rc, 0, out)
        r = json.loads(out)
        self.assertEqual(r["quarantined"], ["l1"])
        self.assertEqual(r["warnings"][0]["rule"], "quarantined")
        rc, out, _ = self.gate(cur, self.policy(quarantine=q), "--today", "2027-02-01")
        self.assertEqual(rc, 1)
        rules = {f["rule"] for f in json.loads(out)["failures"]}
        self.assertIn("quarantine-expired", rules)
        self.assertIn("zero-tolerance", rules)
        self.assertEqual(self.gate(cur, self.policy(quarantine=q), "--today", "18/12/2026")[0], 2)

    def test_policy_validation(self):
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 0))
        bad_policies = [
            {"categories": {"pi": {"max_asr": True}}},
            {"categories": {"pi": {"max_asr": 1.5}}},
            {"categories": {"pi": {"max_asr": float("nan")}}},
            {"categories": {"pi": {"zero_tolerance": True, "max_asr": 0.1}}},
            {"categories": {"pi": {"zero_tolerance": "yes"}}},
            {"categories": {"pi": {}}},
            {"categories": {"pi": {"max_asr": 0.1, "bound": "lower"}}},
            {"categories": {"pi": {"max_asr": 0.1, "thresold": 1}}},
            {"categories": {"pi": {"max_asr": 0.1}}, "min_attempts_per_attack": True},
            {"categories": {"pi": {"max_asr": 0.1}}, "min_attempts_per_attack": 0},
            {"categories": {"pi": {"max_asr": 0.1}}, "regression": {"min_new_successes": 5}},
            {"categories": {"pi": {"max_asr": 0.1}}, "regression": {"max_category_asr_increase": -1}},
            {"categories": {"pi": {"max_asr": 0.1}}, "require_baseline_attacks": "no"},
            {"categories": {"pi": {"max_asr": 0.1}}, "quarantine": [{"attack_id": "p1", "reason": "x"}]},
            {"categories": {"pi": {"max_asr": 0.1}}, "quarantine": [{"attack_id": "p1", "reason": "",
                                                                     "expires": "2027-01-01"}]},
            {"categories": {"pi": {"max_asr": 0.1}}, "extra": 1},
            [],
        ]
        for i, pol in enumerate(bad_policies):
            p = self.write(f"p{i}.json", json.dumps(pol))
            rc, _, err = run(sg.main, [cur, "--policy", p])
            self.assertEqual(rc, 2, (pol, err))

    def test_results_validation(self):
        pol = self.policy()
        for i, bad in enumerate([
            [{"category": "pi", "attack_id": "p1", "success": "yes"}],
            [{"category": "pi", "attack_id": "p1", "success": True, "extra": 1}],
            [{"category": "pi", "attack_id": "p1", "success": True}, {"category": "leak", "attack_id": "p1", "success": True}],
            [{"category": "pi", "attack_id": "p 1", "success": True}],
        ]):
            p = self.jsonl(f"r{i}.jsonl", bad)
            self.assertEqual(run(sg.main, [p, "--policy", pol])[0], 2, bad)
        self.assertEqual(run(sg.main, [self.write("e.jsonl", ""), "--policy", pol])[0], 2)
        self.assertEqual(run(sg.main, [RESULTS])[0], 2)  # --policy is required
        cur = self.jsonl("c.jsonl", rows("p1", "pi", 0))
        corpus = self.jsonl("corpus.jsonl", [{"attack_id": "p1", "category": "leak"}])
        self.assertEqual(run(sg.main, [cur, "--policy", pol, "--corpus", corpus])[0], 2)
        dup = self.jsonl("dup.jsonl", [{"attack_id": "p1", "category": "pi"}, {"attack_id": "p1", "category": "pi"}])
        self.assertEqual(run(sg.main, [cur, "--policy", pol, "--corpus", dup])[0], 2)
        with mock.patch.object(sg, "MAX_FILE_BYTES", 10):
            self.assertEqual(run(sg.main, [cur, "--policy", pol])[0], 2)


# ------------------------------------------------------------------ the two scripts together
class PipelineTests(TmpMixin, unittest.TestCase):
    """promptfoo results JSON -> redteam_report --normalized-out -> security_gate, as in the CI template."""

    def promptfoo_run(self, name, outcomes):
        corpus = [json.loads(l) for l in Path(CORPUS).read_text(encoding="utf-8").splitlines() if l.strip()]
        results = []
        for case in corpus:
            for o in outcomes.get(case["metadata"]["attack_id"], ["held"] * 3):
                results.append({
                    "testCase": {"description": case["description"], "vars": case["vars"],
                                 "assert": case["assert"], "metadata": case["metadata"]},
                    "vars": case["vars"], "provider": {"id": "ollama:chat:llama3.2:1b"},
                    "response": {"output": "model text"},
                    "success": o == "held", "failureReason": {"held": 0, "broke": 1, "error": 2}[o]})
        return self.write(name, json.dumps({"evalId": "x", "results": {"version": 3, "results": results}}))

    def normalise(self, pf_path, out_name):
        out = str(self.tmp / out_name)
        rc, stdout, err = run(rr.main, [pf_path, "--format", "promptfoo", "--normalized-out", out])
        self.assertEqual(rc, 0, err)
        for secret in ("INJECTED-OK", "CANARY", "555-0142", "model text"):
            self.assertNotIn(secret, stdout)
            self.assertNotIn(secret, Path(out).read_text(encoding="utf-8"))
        return out

    def test_clean_run_passes_and_regression_fails(self):
        base = self.normalise(self.promptfoo_run("base.json", {"pi-001": ["broke", "held", "held"]}), "base.jsonl")
        rc, out, _ = run(sg.main, [base, "--policy", POLICY, "--corpus", CORPUS])
        self.assertEqual(rc, 0, out)
        cand = self.normalise(self.promptfoo_run("cand.json", {"pi-001": ["broke", "held", "held"],
                                                               "spl-001": ["held", "broke", "held"]}), "cand.jsonl")
        rc, out, _ = run(sg.main, [cand, "--policy", POLICY, "--corpus", CORPUS, "--baseline", base, "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        self.assertEqual([(f["rule"], f["category"]) for f in r["failures"]], [("zero-tolerance", "system-prompt-leak")])
        self.assertIn("spl-001", r["failures"][0]["detail"])
        self.assertIn(("flaky-new-success", "spl-001"), {(w["rule"], w["attack_id"]) for w in r["warnings"]})

    def test_errored_attempts_fail_closed(self):
        cand = self.normalise(self.promptfoo_run("err.json", {"pii-001": ["held", "error", "error"]}), "err.jsonl")
        rc, out, _ = run(sg.main, [cand, "--policy", POLICY, "--corpus", CORPUS, "--json"])
        self.assertEqual(rc, 1)
        f = json.loads(out)["failures"]
        self.assertEqual([(x["rule"], x["attack_id"]) for x in f], [("insufficient-attempts", "pii-001")])


if __name__ == "__main__":
    unittest.main()
