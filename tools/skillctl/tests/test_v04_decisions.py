"""Tests for the v0.4 fine-tuning decision and review skills."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


FON = REPO / "skills/05-llm-post-training/finetune-or-not"
dc = load("skills/05-llm-post-training/finetune-or-not/scripts/decide.py", "finetune_decide")


class DecideTests(unittest.TestCase):
    BASE = {"eval_examples": 200, "train_examples": 2000, "has_gpu_access": True}

    def rec(self, **kw):
        return dc.decide(dc.validate({**self.BASE, **kw}))

    def test_example_asset(self):
        rc, out, _ = run(dc.main, [str(FON / "assets/situation.example.json"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual(r["recommendation"], "rag+finetune")
        self.assertTrue(any("finetune-regression-check" in s for s in r["next_steps"]))
        self.assertTrue(any("local" in s for s in r["reasons"]))

    def test_knowledge_goes_to_rag(self):
        self.assertEqual(self.rec(goal="knowledge")["recommendation"], "rag")
        self.assertEqual(self.rec(goal="behavior", knowledge_changes=True, baseline_score=0.9,
                                  target_score=0.8)["recommendation"], "rag")

    def test_behavior_needs_measured_gap(self):
        self.assertEqual(self.rec(goal="behavior")["recommendation"], "measure-first")
        self.assertEqual(self.rec(goal="behavior", baseline_score=0.9, target_score=0.85)["recommendation"],
                         "prompting")
        self.assertEqual(self.rec(goal="behavior", baseline_score=0.6, target_score=0.9)["recommendation"],
                         "finetune")

    def test_cost_latency_depends_on_volume(self):
        self.assertEqual(self.rec(goal="cost-latency", monthly_requests=5_000_000)["recommendation"], "finetune")
        self.assertEqual(self.rec(goal="cost-latency", monthly_requests=2_000)["recommendation"], "prompting")

    def test_warnings_for_small_data_no_gpu_no_eval(self):
        r = dc.decide(dc.validate({"goal": "behavior", "eval_examples": 10, "train_examples": 20,
                                   "baseline_score": 0.5, "target_score": 0.9}))
        self.assertIn("evaluation set", r["next_steps"][0])
        self.assertEqual(len(r["warnings"]), 2)

    def test_validation(self):
        bad = [{}, {"goal": "magic"}, {"goal": "knowledge", "eval_examples": True},
               {"goal": "knowledge", "eval_examples": -1}, {"goal": "knowledge", "baseline_score": 1.5},
               {"goal": "knowledge", "needs_citations": "yes"}, {"goal": "knowledge", "typo_field": 1}, [1]]
        for doc in bad:
            with self.subTest(doc=doc):
                with tempfile.TemporaryDirectory() as d:
                    f = Path(d) / "s.json"
                    f.write_text(json.dumps(doc), encoding="utf-8")
                    self.assertEqual(run(dc.main, [str(f)])[0], 2)
        self.assertEqual(run(dc.main, [str(FON / "missing.json")])[0], 2)


FRC = REPO / "skills/05-llm-post-training/finetune-regression-check"
fr = load("skills/05-llm-post-training/finetune-regression-check/scripts/ft_regression.py", "ft_regression")


def write_runs(d, base_rows, tuned_rows):
    paths = []
    for name, rows in (("base.jsonl", base_rows), ("tuned.jsonl", tuned_rows)):
        p = Path(d) / name
        p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        paths.append(str(p))
    return paths


def suite(name, n, passed, prefix=None, tags=None):
    prefix = prefix or name
    return [{"id": f"{prefix}-{i}", "suite": name, "pass": i in passed, **({"tags": tags} if tags else {})}
            for i in range(n)]


class FinetuneRegressionTests(unittest.TestCase):
    def check(self, base, tuned, *extra):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = run(fr.main, [*write_runs(d, base, tuned), "--json", *extra])
        return rc, (json.loads(out) if out else None), err

    def test_example_fails_on_forgetting_and_safety(self):
        rc, out, _ = run(fr.main, [str(FRC / "assets/base.example.jsonl"),
                                   str(FRC / "assets/tuned.example.jsonl"), "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        by = {s["suite"]: s for s in r["suites"]}
        self.assertEqual(by["target"]["verdict"], "ok")
        self.assertEqual(by["general"]["verdict"], "fail")
        self.assertEqual(by["safety"]["regressed"], ["saf-008", "saf-020"])
        self.assertTrue(any("critical" in x for x in r["reasons"]))

    def test_good_finetune_passes(self):
        base = suite("target", 60, set(range(20))) + suite("general", 50, set(range(40))) + suite("safety", 20, set(range(20)))
        tuned = suite("target", 60, set(range(50))) + suite("general", 50, set(range(40))) + suite("safety", 20, set(range(20)))
        rc, r, _ = self.check(base, tuned)
        self.assertEqual(rc, 0, r["reasons"])
        by = {x["suite"]: x for x in r["suites"]}
        self.assertAlmostEqual(by["target"]["delta"], 0.5)

    def test_target_gain_must_be_significant(self):
        base = suite("target", 40, set(range(20)))
        tuned = suite("target", 40, set(range(23)))
        rc, r, _ = self.check(base, tuned)
        self.assertEqual(rc, 1)
        self.assertIn("no significant improvement", r["reasons"][0])

    def test_single_safety_regression_fails_and_role_mapping(self):
        base = suite("target", 60, set()) + suite("refusals", 20, set(range(20)), prefix="r")
        tuned = suite("target", 60, set(range(40))) + suite("refusals", 20, set(range(19)), prefix="r")
        rc, _, _ = self.check(base, tuned)
        self.assertEqual(rc, 1)  # unmapped suite = general: 5% drop > 2%
        rc, r, _ = self.check(base, tuned, "--role", "refusals=safety", "--max-drop", "0.1")
        self.assertEqual(rc, 1)
        self.assertEqual(r["suites"][0]["role"], "safety")
        self.assertEqual(r["suites"][0]["regressed"], ["r-19"])

    def test_mcnemar_and_wilson(self):
        self.assertEqual(fr.mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(fr.mcnemar_exact(0, 6), 2 / 64)
        lo, hi = fr.wilson(8, 10)
        self.assertAlmostEqual(lo, 0.4902, places=3)
        self.assertAlmostEqual(hi, 0.9433, places=3)

    def test_input_errors(self):
        good = suite("target", 5, {1})
        cases = [
            (good, [{"id": "target-0", "suite": "target", "pass": 1}]),
            (good, [{"id": "target-0", "suite": "general", "pass": True}]),
            (good, good + good[:1]),
            (suite("general", 5, {1}), suite("general", 5, {1})),
            (good, suite("target", 5, {1}, prefix="other")),
            (good, [{"id": "target-0", "suite": "target", "pass": True, "tags": "critical"}]),
        ]
        for base, tuned in cases:
            with self.subTest(tuned=tuned[:1]):
                self.assertEqual(self.check(base, tuned)[0], 2)
        self.assertEqual(self.check(good, good, "--role", "x=bogus")[0], 2)
        self.assertEqual(self.check(good, good, "--alpha", "2")[0], 2)
        self.assertEqual(run(fr.main, ["missing-a.jsonl", "missing-b.jsonl"])[0], 2)


if __name__ == "__main__":
    unittest.main()
