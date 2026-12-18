"""Tests for skills/00-meta/skill-evaluation/scripts/uplift_report.py."""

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
SKILL = REPO / "skills/00-meta/skill-evaluation"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


up = load(SKILL / "scripts/uplift_report.py", "uplift_report")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = up.main(argv)
    return rc, out.getvalue(), err.getvalue()


def report(design, skill="demo", runs=3):
    trials = []
    for case, w, wo in design:
        for cond, k in (("with_skill", w), ("without_skill", wo)):
            for r in range(runs):
                trials.append({"case": case, "condition": cond, "run": r, "status": "pass" if r < k else "fail"})
    return {"skill": skill, "trials": trials}


class Uplift(unittest.TestCase):
    def write(self, d, doc, name="r.json"):
        p = Path(d) / name
        p.write_text(json.dumps(doc), encoding="utf-8")
        return str(p)

    def test_example(self):
        rc, out, _ = run(["uplift", str(SKILL / "assets/report.example.json"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual(r["verdict"], "helps")
        self.assertAlmostEqual(r["mean_uplift"], 16 / 36)
        self.assertEqual((r["cases_better"], r["cases_worse"]), (8, 1))
        self.assertAlmostEqual(r["sign_test_p"], 20 / 512)
        self.assertEqual(r["always_pass"], ["define-epoch", "explain-loss-basics"])
        self.assertEqual(r["always_fail"], ["parse-trainer-state"])
        self.assertEqual(r["totals"]["without_skill"]["errors"], 1)
        self.assertLess(r["ci95"][0], r["mean_uplift"])
        self.assertGreater(r["ci95"][0], 0)

    def test_hurts_and_inconclusive_and_gate(self):
        with tempfile.TemporaryDirectory() as d:
            hurts = self.write(d, report([(f"c{i}", 0, 3) for i in range(12)]))
            self.assertEqual(run(["uplift", hurts])[0], 1)
            mixed = self.write(d, report([(f"c{i}", 3, 0) for i in range(6)] + [(f"d{i}", 0, 3) for i in range(6)]), "m.json")
            rc, out, _ = run(["uplift", mixed, "--json"])
            self.assertEqual((rc, json.loads(out)["verdict"]), (0, "inconclusive"))
            self.assertEqual(run(["uplift", mixed, "--require-uplift"])[0], 1)
            ceiling = self.write(d, report([(f"c{i}", 3, 3) for i in range(5)], runs=1), "c.json")
            r = json.loads(run(["uplift", ceiling, "--json"])[1])
            text = " ".join(r["warnings"])
            for needle in ("only 5 paired cases", "run(s) per case", "pass without the skill", "near the ceiling"):
                self.assertIn(needle, text)

    def test_bootstrap_is_seeded_and_multi_report(self):
        with tempfile.TemporaryDirectory() as d:
            a = self.write(d, report([(f"c{i}", 3, i % 3) for i in range(10)], skill="a"), "a.json")
            b = self.write(d, report([(f"c{i}", 2, 1) for i in range(10)], skill="b"), "b.json")
            r1 = json.loads(run(["uplift", a, b, "--json"])[1])
            r2 = json.loads(run(["uplift", a, b, "--json"])[1])
            self.assertEqual(r1["ci95"], r2["ci95"])
            self.assertEqual(r1["cases"], 20)
            self.assertTrue(all("/" in row["case"] for row in r1["per_case"]))

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            for doc in ({}, {"trials": [{"case": "x", "condition": "maybe", "status": "pass"}]},
                        {"trials": [{"case": 1, "condition": "with_skill", "status": "pass"}]},
                        {"trials": [{"case": "x", "condition": "with_skill", "status": "pass"}]}, {"trials": []}):
                with self.subTest(doc=doc):
                    self.assertEqual(run(["uplift", self.write(d, doc)])[0], 2)
            bad = Path(d) / "bad.json"
            bad.write_text("{nope", encoding="utf-8")
            self.assertEqual(run(["uplift", str(bad)])[0], 2)
            ok = self.write(d, report([("c", 3, 0)]), "ok.json")
            self.assertEqual(run(["uplift", ok, "--min-uplift", "5"])[0], 2)
        self.assertEqual(run(["uplift", "missing.json"])[0], 2)


class Trigger(unittest.TestCase):
    def test_example(self):
        rc, out, _ = run(["trigger", str(SKILL / "assets/triggers.example.jsonl"), "--json", "--min-recall", "0.9"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        self.assertAlmostEqual(r["recall"], 5 / 6)
        self.assertAlmostEqual(r["precision"], 5 / 7)
        self.assertEqual(len(r["false_triggers"]), 2)
        self.assertEqual(run(["trigger", str(SKILL / "assets/triggers.example.jsonl")])[0], 0)

    def test_errors(self):
        with tempfile.TemporaryDirectory() as d:
            for line in ('{"prompt": "x", "should_trigger": 1, "triggered": true}', '{"should_trigger": true, "triggered": true}',
                         "not json", ""):
                p = Path(d) / "t.jsonl"
                p.write_text(line + "\n", encoding="utf-8")
                with self.subTest(line=line):
                    self.assertEqual(run(["trigger", str(p)])[0], 2)


class AgainstRealHarness(unittest.TestCase):
    """Feed a report produced by tools/skillctl/eval.py (mock adapter) into uplift_report."""

    def test_reads_eval_py_report(self):
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest("PyYAML not installed (eval.py needs it)")
        ev = load(REPO / "tools/skillctl/eval.py", "skillctl_eval_for_uplift")
        responses = {"hook-not-skill": {"with_skill": "Use a hook in settings.json.", "without_skill": "Write a skill."},
                     "fixes-vague-description": "Use when the user asks for X."}
        with tempfile.TemporaryDirectory() as d:
            rp = Path(d) / "r.json"
            rp.write_text(json.dumps(responses), encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = ev.main(["--skill", "skill-authoring", "--adapter", "mock", "--responses", str(rp),
                                "--case", "hook-not-skill", "--case", "fixes-vague-description", "--out", d])
            self.assertEqual(code, 0)
            path = next(Path(d).glob("skill-authoring-mock-*.json"))
            rc, out, _ = run(["uplift", str(path), "--json"])
            self.assertEqual(rc, 0)
            r = json.loads(out)
            self.assertEqual(r["cases"], 2)
            self.assertAlmostEqual(r["mean_uplift"], 0.5)


if __name__ == "__main__":
    unittest.main()
