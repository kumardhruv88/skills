"""Tests for skills/01-data-analytics/ab-test-analysis/scripts/ab_test.py."""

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
SKILL = REPO / "skills/01-data-analytics/ab-test-analysis"
spec = importlib.util.spec_from_file_location("ab_test", SKILL / "scripts/ab_test.py")
ab = importlib.util.module_from_spec(spec)
sys.modules["ab_test"] = ab
spec.loader.exec_module(ab)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = ab.main(argv)
    return rc, out.getvalue(), err.getvalue()


class SpecialFunctions(unittest.TestCase):
    def test_reference_values(self):
        self.assertAlmostEqual(ab.t_two_sided_p(2.0, 10), 0.07339, places=4)
        self.assertAlmostEqual(ab.t_quantile(0.975, 10), 2.2281, places=3)
        self.assertAlmostEqual(ab.t_quantile(0.975, 1e6), 1.95996, places=3)
        self.assertAlmostEqual(ab.chi2_sf(3.841459, 1), 0.05, places=5)
        self.assertAlmostEqual(ab.chi2_sf(5.991465, 2), 0.05, places=5)
        self.assertAlmostEqual(ab.chi2_sf(30.0, 3), 1.380e-06, delta=1e-8)

    def test_holm(self):
        self.assertEqual(ab.holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])


class Power(unittest.TestCase):
    def test_textbook_proportions(self):
        rc, out, _ = run(["power", "--baseline", "0.10", "--mde", "0.01", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["n_per_arm"], 14751)

    def test_relative_and_arms(self):
        r = json.loads(run(["power", "--baseline", "0.10", "--mde", "0.1", "--relative", "--arms", "3", "--json"])[1])
        self.assertAlmostEqual(r["target"], 0.11)
        self.assertAlmostEqual(r["alpha_per_comparison"], 0.025)
        self.assertGreater(r["n_per_arm"], 14751)

    def test_means(self):
        r = json.loads(run(["power", "--sd", "10", "--mde", "1", "--json"])[1])
        self.assertEqual(r["n_per_arm"], 1570)  # 2*(1.95996+0.84162)^2*100 = 1569.8

    def test_power_errors(self):
        for argv in (["power", "--mde", "0.01"], ["power", "--baseline", "0.1", "--sd", "2", "--mde", "1"],
                     ["power", "--baseline", "0.95", "--mde", "0.1"], ["power", "--baseline", "0.1", "--mde", "0"],
                     ["power", "--sd", "1", "--mde", "1", "--alpha", "1.5"], ["power"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(argv)[0], 2)


class Analyze(unittest.TestCase):
    def test_example_cuped(self):
        rc, out, _ = run(["analyze", str(SKILL / "assets/experiment.example.csv"), "--metric", "spend",
                          "--covariate", "pre_spend", "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertFalse(r["srm"]["srm"])
        self.assertGreater(r["cuped_variance_reduction"], 0.6)
        c = r["comparisons"][0]
        raw_w = c["raw"]["ci95"][1] - c["raw"]["ci95"][0]
        cup_w = c["cuped"]["ci95"][1] - c["cuped"]["ci95"][0]
        self.assertLess(cup_w, raw_w * 0.6)
        self.assertTrue(c["significant"])

    def test_srm_example_exit_1(self):
        rc, out, _ = run(["analyze", str(SKILL / "assets/srm.example.csv"), "--metric", "converted", "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        self.assertTrue(r["srm"]["srm"])
        self.assertLess(r["srm"]["p_value"], 0.001)

    def write(self, d, rows, header="variant,y"):
        p = Path(d) / "x.csv"
        p.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
        return str(p)

    def test_three_arms_split_and_peeking(self):
        rows = [f"control,{i % 2}" for i in range(300)] + [f"a,{int(i % 3 == 0)}" for i in range(300)] + \
               [f"b,{int(i % 4 != 0)}" for i in range(600)]
        with tempfile.TemporaryDirectory() as d:
            path = self.write(d, rows)
            rc, out, _ = run(["analyze", path, "--metric", "y", "--json"])
            self.assertEqual(rc, 1)  # 300/600/300 against equal split
            rc, out, _ = run(["analyze", path, "--metric", "y", "--split", "1,2,1", "--planned-n", "5000", "--json"])
            self.assertEqual(rc, 0)
            r = json.loads(out)
            self.assertEqual([c["treatment"] for c in r["comparisons"]], ["a", "b"])
            self.assertTrue(all(c["p_adjusted"] >= c["raw"]["p_value"] for c in r["comparisons"]))
            self.assertTrue(any("peeking" in w for w in r["warnings"]))

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            cases = [
                (["control,1", "treatment,x"], "variant,y", []),
                (["control,1", "control,0"], "variant,y", []),
                (["control,1", "treatment,0"], "group,y", []),
                (["control,1", "treatment,nan"], "variant,y", []),
                (["a,1", "b,0", "a,0", "b,1"], "variant,y", []),  # no 'control'
                (["control,1", "treatment,0", "control,0", "treatment,1"], "variant,y", ["--split", "1,2,3"]),
                (["control,1,5", "treatment,0,5", "control,0,5", "treatment,1,5"], "variant,y,x", ["--covariate", "x"]),
            ]
            for rows, header, extra in cases:
                with self.subTest(rows=rows, extra=extra):
                    self.assertEqual(run(["analyze", self.write(d, rows, header), "--metric", "y", *extra])[0], 2)
        self.assertEqual(run(["analyze", "nope.csv", "--metric", "y"])[0], 2)


if __name__ == "__main__":
    unittest.main()
