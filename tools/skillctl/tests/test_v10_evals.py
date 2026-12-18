"""Tests for skills/09-evals/eval-strategy (eval_plan.py) and skills/09-evals/error-analysis (error_taxonomy.py)."""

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
STRATEGY = REPO / "skills/09-evals/eval-strategy"
ANALYSIS = REPO / "skills/09-evals/error-analysis"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ep = _load("eval_plan", STRATEGY / "scripts/eval_plan.py")
et = _load("error_taxonomy", ANALYSIS / "scripts/error_taxonomy.py")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


class Statistics(unittest.TestCase):
    def test_wilson_hand_checked(self):
        # 2/60: p=0.0333, centre=(0.0333+0.0320)/1.0640=0.0614, half=1.96*sqrt(0.000537+0.000267)/1.0640=0.0522
        lo, hi = et.wilson(2, 60)
        self.assertAlmostEqual(lo, 0.0092, places=3)
        self.assertAlmostEqual(hi, 0.1136, places=3)
        lo, hi = et.wilson(5, 10)  # symmetric around 0.5
        self.assertAlmostEqual(lo + hi, 1.0, places=9)
        self.assertAlmostEqual(lo, 0.2366, places=3)
        self.assertEqual(ep.wilson_interval(5, 10), et.wilson(5, 10))

    def test_wilson_sample_size(self):
        # p=0.5, +/-0.10: n=92 gives 0.1001, n=93 gives 0.0996 (hand-checked)
        self.assertEqual(ep.n_for_half_width(0.5, 0.10), 93)
        self.assertGreater(ep.wilson_half_width(0.5, 92, 1.959964), 0.10)
        self.assertEqual(ep.n_for_half_width(0.8, 0.05), 245)
        self.assertEqual(ep.n_for_half_width(0.9, 0.05), 141)

    def test_mcnemar_connor(self):
        # psi=0.2, delta=0.05: (1.95996*sqrt(.2) + 0.84162*sqrt(.1975))^2 / .0025 = 625.5 -> 626
        self.assertEqual(ep.n_mcnemar(0.2, 0.05), 626)
        self.assertEqual(ep.n_mcnemar(0.2, -0.05), 626)
        self.assertGreater(ep.n_mcnemar(0.2, 0.05, power=0.9), 626)
        with self.assertRaises(ep.InputError):
            ep.n_mcnemar(0.05, 0.05)

    def test_kappa_hand_checked(self):
        # classic 2x2: both yes 20, A yes/B no 5, A no/B yes 10, both no 15 -> po .70, pe .50, kappa .40
        a = [1] * 20 + [1] * 5 + [0] * 10 + [0] * 15
        b = [1] * 20 + [0] * 5 + [1] * 10 + [0] * 15
        k = et.cohen_kappa(a, b)
        self.assertAlmostEqual(k["observed"], 0.70)
        self.assertAlmostEqual(k["expected"], 0.50)
        self.assertAlmostEqual(k["kappa"], 0.40)
        self.assertIsNone(et.cohen_kappa([1, 1], [1, 1])["kappa"])
        self.assertAlmostEqual(et.cohen_kappa(["x", "y", "z"], ["x", "y", "z"])["kappa"], 1.0)


class SizeCli(unittest.TestCase):
    def test_size_json(self):
        rc, out, _ = run(ep, ["size", "--pass-rate", "0.8", "--half-width", "0.05", "--discordance", "0.2",
                              "--difference", "0.05", "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual(r["wilson"]["n"], 245)
        self.assertEqual(r["mcnemar"]["n"], 626)

    def test_table_matches_skill(self):
        r = json.loads(run(ep, ["size", "--table", "--json"])[1])["tables"]
        self.assertEqual(r["wilson_n"]["0.50"], {"0.10": 93, "0.05": 381, "0.03": 1064})
        self.assertEqual(r["mcnemar_n"]["0.20"], {"0.03": 1742, "0.05": 626, "0.10": 155})
        self.assertIsNone(r["mcnemar_n"]["0.10"]["0.10"])
        text = (STRATEGY / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("| 0.80 | 60 | 245 | 682 |", text)
        self.assertIn("| 0.20 | 1742 | 626 | 155 |", text)

    def test_size_errors(self):
        for argv in (["size"], ["size", "--pass-rate", "0.8"], ["size", "--pass-rate", "1.5", "--half-width", "0.05"],
                     ["size", "--discordance", "0.1", "--difference", "0.2"], ["size", "--table", "--power", "1"],
                     ["nope"], ["size", "--pass-rate", "x"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(ep, argv)[0], 2)
        self.assertEqual(run(ep, ["--help"])[0], 0)


class PlanCli(unittest.TestCase):
    def test_good_plan(self):
        rc, out, _ = run(ep, ["plan", str(STRATEGY / "assets/eval-plan.example.json"), "--json"])
        self.assertEqual(rc, 0, out)
        r = json.loads(out)
        self.assertEqual(r["gaps"], [])
        self.assertTrue(all(m["cases_non_dev"] >= m["cases_required"] for m in r["failure_modes"]))

    def test_bad_plan(self):
        rc, out, _ = run(ep, ["plan", str(STRATEGY / "assets/eval-plan.bad.json"), "--json"])
        self.assertEqual(rc, 1)
        gaps = " | ".join(g["gap"] for g in json.loads(out)["gaps"])
        for needle in ("uncalibrated judge", "judge scale", "'helpfulness'", "'bleu'", "no CI gate",
                       "human check cannot gate", "leakage", "no checks", "no dataset", "exceeds budget"):
            self.assertIn(needle, gaps)

    def _plan(self, plan, *extra):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "plan.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            return run(ep, ["plan", str(p), "--json", *extra])

    def test_missing_calibration_file(self):
        fm = {"id": "x", "description": "d", "priority": "P2", "evidence": "e", "expected_pass_rate": 0.9,
              "checks": [{"id": "j", "type": "judge", "calibration": "missing.jsonl"}],
              "datasets": [{"source": "s", "size": 100}]}
        plan = {"product": "p", "human_review": {"cadence": "weekly"}, "failure_modes": [fm]}
        rc, out, _ = self._plan(plan)
        self.assertEqual(rc, 1)
        self.assertIn("calibration file not found", out)
        self.assertEqual(self._plan(plan, "--no-file-check")[0], 0)

    def test_dev_split_does_not_count(self):
        fm = {"id": "x", "description": "d", "priority": "P1", "evidence": "e",
              "checks": [{"type": "code", "ci_gate": True}], "datasets": [{"source": "s", "size": 500, "split": "dev"}]}
        rc, out, _ = self._plan({"product": "p", "failure_modes": [fm]})
        self.assertEqual(rc, 1)
        self.assertIn("0 non-dev cases", out)
        self.assertIn("no human review", out)

    def test_schema_errors(self):
        good = {"id": "x", "description": "d", "priority": "P1", "checks": [], "datasets": []}
        bad_plans = [
            {"product": "p", "failure_modes": []},
            {"product": "p", "failure_modes": [dict(good, priority="high")]},
            {"product": "p", "failure_modes": [dict(good, checks=[{"type": "vibes"}])]},
            {"product": "p", "failure_modes": [dict(good, ci_gate=True)]},
            {"product": "p", "failure_modes": [good, good]},
            {"product": "p", "failure_modes": [dict(good, id="Bad Id")]},
            {"product": "p", "failure_modes": [dict(good, datasets=[{"source": "s", "size": -1}])]},
            {"product": "p", "failure_modes": [dict(good, expected_pass_rate=2)]},
            {"failure_modes": [good]},
            [1, 2],
        ]
        for plan in bad_plans:
            with self.subTest(plan=plan):
                self.assertEqual(self._plan(plan)[0], 2)
        self.assertEqual(run(ep, ["plan", str(STRATEGY / "nope.json")])[0], 2)


class Report(unittest.TestCase):
    EX = str(ANALYSIS / "assets/annotations.example.csv")

    def test_example(self):
        rc, out, _ = run(et, ["report", self.EX, "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        c = r["coverage"]
        self.assertEqual((c["traces_reviewed"], c["fails"], c["fails_labelled"]), (60, 20, 18))
        top = r["modes"][0]
        self.assertEqual((top["mode"], top["count"]), ("wrong-refund-window", 7))
        self.assertAlmostEqual(r["modes"][1]["cumulative_share"], 11 / 18)
        self.assertEqual(r["priority_order"][:3], ["wrong-refund-window", "invented-policy", "missed-handoff"])
        self.assertEqual(r["unlabeled_total"], 2)
        self.assertTrue(r["saturation"]["saturated"])
        self.assertEqual([b["new"] for b in r["saturation"]["curve"]], [2, 2, 1, 1, 0, 0])
        # 20 pairs: both fail 6, both pass 12, one each way -> po .9, pe .1225+.4225=.545, kappa .7802
        self.assertAlmostEqual(r["agreement"]["pass_fail"]["kappa"], 0.355 / 0.455, places=6)
        self.assertEqual(run(et, ["report", self.EX, "--require-labels"])[0], 1)
        self.assertEqual(run(et, ["report", self.EX, "--min-kappa", "0.9"])[0], 1)

    def _report(self, text, suffix=".csv", *extra):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / f"a{suffix}"
            p.write_text(text, encoding="utf-8", newline="")
            return run(et, ["report", str(p), "--json", *extra])

    def test_gaps_and_jsonl(self):
        rows = [{"trace_id": "a", "annotator": "x", "pass": "fail", "first_failure_note": ""},
                {"trace_id": "b", "annotator": "x", "pass": True}]
        rc, out, _ = self._report("\n".join(json.dumps(r) for r in rows) + "\n", ".jsonl")
        self.assertEqual(rc, 1)
        self.assertIn("without a first_failure_note", out)

    def test_primary(self):
        text = ("trace_id,annotator,pass,first_failure_note,failure_mode,severity\n"
                "a,x,pass,,,\na,y,fail,bad,m1,critical\n")
        r = json.loads(self._report(text, ".csv", "--primary", "y")[1])
        self.assertEqual(r["coverage"]["fails"], 1)
        self.assertEqual(r["modes"][0]["mean_severity"], 4)
        self.assertEqual(self._report(text, ".csv", "--primary", "z")[0], 2)

    def test_input_errors(self):
        head = "trace_id,annotator,pass,first_failure_note,failure_mode,severity\n"
        for body in ("a,x,maybe,,,\n", "a,x,pass,,,\na,x,fail,n,,\n", "a,x,fail,n,m,9\n", "a,x,pass,,m,\n",
                     ",x,pass,,,\n", "a,x,pass,,,,extra\n", ""):
            with self.subTest(body=body):
                self.assertEqual(self._report(head + body)[0], 2)
        self.assertEqual(self._report("{not json}\n", ".jsonl")[0], 2)
        self.assertEqual(run(et, ["report", self.EX, "--batch", "0"])[0], 2)


class Sample(unittest.TestCase):
    TR = str(ANALYSIS / "assets/traces.example.jsonl")

    def test_deterministic_and_floor(self):
        argv = ["sample", self.TR, "--by", "route", "--n", "40", "--min-per-stratum", "5", "--seed", "3", "--json"]
        r1, r2 = json.loads(run(et, argv)[1]), json.loads(run(et, argv)[1])
        self.assertEqual(r1["ids"], r2["ids"])
        self.assertEqual(len(r1["ids"]), 40)
        self.assertEqual(len(set(r1["ids"])), 40)
        self.assertTrue(all(s["sampled"] >= 5 for s in r1["strata"]))
        r3 = json.loads(run(et, argv[:-3] + ["--seed", "4", "--json"])[1])
        self.assertNotEqual(r1["ids"], r3["ids"])

    def test_exclude(self):
        r = json.loads(run(et, ["sample", self.TR, "--by", "language", "--n", "30", "--json",
                                "--exclude", str(ANALYSIS / "assets/annotations.example.csv")])[1])
        self.assertEqual(r["excluded"], 60)
        reviewed = (ANALYSIS / "assets/annotations.example.csv").read_text(encoding="utf-8")
        self.assertFalse(any(f"\n{i}," in reviewed for i in r["ids"]))

    def test_allocation(self):
        self.assertEqual(et.allocate({"a": 90, "b": 10}, 10, 0), {"a": 9, "b": 1})
        self.assertEqual(et.allocate({"a": 90, "b": 10}, 10, 3), {"a": 7, "b": 3})
        self.assertEqual(et.allocate({"a": 98, "b": 2}, 10, 5), {"a": 8, "b": 2})
        with self.assertRaises(et.InputError):
            et.allocate({"a": 5, "b": 5}, 20, 0)

    def test_sample_errors(self):
        self.assertEqual(run(et, ["sample", self.TR, "--by", "route", "--n", "1000"])[0], 2)
        self.assertEqual(run(et, ["sample", self.TR, "--by", "route", "--n", "4", "--min-per-stratum", "2"])[0], 2)
        self.assertEqual(run(et, ["sample", self.TR, "--n", "4"])[0], 2)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.jsonl"
            p.write_text('{"id": "a"}\n{"id": "a"}\n', encoding="utf-8")
            self.assertEqual(run(et, ["sample", str(p), "--by", "route", "--n", "1"])[0], 2)


if __name__ == "__main__":
    unittest.main()
