"""Tests for chart-selection/chart_pick.py, dashboard-design/dashboard_lint.py and
data-leakage-audit/leakage_audit.py (+ make_examples.py)."""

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
CHART = REPO / "skills/01-data-analytics/chart-selection"
DASH = REPO / "skills/01-data-analytics/dashboard-design"
LEAK = REPO / "skills/02-ml-engineering/data-leakage-audit"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cp = load("chart_pick", CHART / "scripts/chart_pick.py")
dl = load("dashboard_lint", DASH / "scripts/dashboard_lint.py")
la = load("leakage_audit", LEAK / "scripts/leakage_audit.py")
mk = load("make_examples", LEAK / "scripts/make_examples.py")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


class TmpMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, content):
        p = self.tmp / name
        p.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8", newline="\n")
        return str(p)


class ChartRecommend(TmpMixin, unittest.TestCase):
    def rec(self, spec):
        rc, out, _ = run(cp, ["recommend", self.write("q.json", spec), "--json"])
        self.assertEqual(rc, 0)
        return json.loads(out)

    def charts(self, r):
        return " | ".join(x["chart"] for x in r["recommend"])

    def test_assets(self):
        rc, out, _ = run(cp, ["recommend", str(CHART / "assets/question.trend.json")])
        self.assertEqual(rc, 0)
        self.assertIn("line chart", out)
        self.assertIn("small multiples", out)
        r = json.loads(run(cp, ["recommend", str(CHART / "assets/question.part-to-whole.json"), "--json"])[1])
        self.assertIn("sorted bar", self.charts(r))
        self.assertNotIn("pie", self.charts(r))

    def test_questions(self):
        self.assertIn("pie", self.charts(self.rec({"question": "part_to_whole", "categories": 4,
                                                   "parts_of_whole": True})))
        self.assertIn("horizontal bar", self.charts(self.rec({"question": "comparison", "categories": 12})))
        self.assertIn("strip", self.charts(self.rec({"question": "distribution", "points": 20})))
        self.assertIn("hexbin", self.charts(self.rec({"question": "relationship", "points": 100000})))
        self.assertIn("choropleth", self.charts(self.rec({"question": "geo", "values_are_rates": True})))
        self.assertIn("proportional", self.charts(self.rec({"question": "geo"})))
        self.assertIn("bump", self.charts(self.rec({"question": "ranking", "time_ordered": True})))
        self.assertIn("column", self.charts(self.rec({"question": "trend", "points": 4, "time_ordered": True})))

    def test_validation(self):
        for spec in ({"question": "vibes"}, {"question": "trend", "series": True},
                     {"question": "trend", "series": 0}, {"question": "trend", "time_ordered": "yes"},
                     {"question": "trend", "seris": 2}, [1, 2]):
            with self.subTest(spec=spec):
                self.assertEqual(run(cp, ["recommend", self.write("q.json", spec)])[0], 2)
        self.assertEqual(run(cp, ["recommend", self.write("bad.json", "{not json")])[0], 2)
        self.assertEqual(run(cp, ["recommend", str(self.tmp / "missing.json")])[0], 2)
        self.assertEqual(run(cp, [])[0], 2)
        self.assertEqual(run(cp, ["--help"])[0], 0)


class ChartLint(TmpMixin, unittest.TestCase):
    def rules(self, path):
        rc, out, _ = run(cp, ["lint", str(path), "--json"])
        return rc, {f["rule"] for f in json.loads(out)["findings"]}

    def test_good_assets(self):
        for name in ("good-bar.vl.json", "good-line.vl.json"):
            with self.subTest(name=name):
                self.assertEqual(self.rules(CHART / "assets" / name), (0, set()))

    def test_bad_assets(self):
        for name, rule in (("bad-truncated-bar.vl.json", "bar-zero-baseline"),
                           ("bad-pie.vl.json", "pie-too-many-slices"),
                           ("bad-dual-axis.vl.json", "dual-axis"),
                           ("bad-rainbow-heatmap.vl.json", "categorical-on-quant")):
            with self.subTest(name=name):
                rc, rules = self.rules(CHART / "assets" / name)
                self.assertEqual(rc, 1)
                self.assertIn(rule, rules)

    def test_zero_false_log_and_horizontal(self):
        for scale in ({"zero": False}, {"type": "log"}, {"domain": [-10, -2]}):
            spec = {"mark": {"type": "bar"}, "encoding": {
                "y": {"field": "c", "type": "nominal", "title": "C"},
                "x": {"field": "v", "type": "quantitative", "title": "V", "scale": scale}}}
            with self.subTest(scale=scale):
                self.assertIn("bar-zero-baseline", self.rules(self.write("s.json", spec))[1])
        ok = {"mark": "bar", "encoding": {"x": {"field": "v", "type": "quantitative", "bin": True, "title": "V",
                                                "scale": {"zero": False}},
                                          "y": {"aggregate": "count", "type": "quantitative", "title": "N"}}}
        self.assertEqual(self.rules(self.write("h.json", ok)), (0, set()))

    def test_colours_titles_and_unknown_pie(self):
        values = [{"k": f"k{i}", "v": i} for i in range(10)]
        spec = {"data": {"values": values}, "mark": "line",
                "encoding": {"x": {"field": "v", "type": "quantitative"},
                             "y": {"field": "v", "type": "quantitative", "axis": None},
                             "color": {"field": "k", "type": "nominal"}}}
        rc, rules = self.rules(self.write("c.json", spec))
        self.assertEqual(rc, 0)
        self.assertEqual(rules, {"too-many-colours", "missing-axis-title"})
        pie = {"data": {"url": "data.csv"}, "mark": "arc",
               "encoding": {"theta": {"field": "v", "type": "quantitative"}, "color": {"field": "k", "type": "nominal"}}}
        self.assertEqual(self.rules(self.write("p.json", pie)), (0, {"unknown-slice-count"}))

    def test_concat_independent_y_is_fine(self):
        spec = {"hconcat": [{"mark": "point", "encoding": {}}, {"mark": "point", "encoding": {}}],
                "resolve": {"scale": {"y": "independent"}}}
        self.assertEqual(self.rules(self.write("x.json", spec)), (0, set()))

    def test_lint_errors(self):
        self.assertEqual(run(cp, ["lint", self.write("n.json", {"data": {}})])[0], 2)
        self.assertEqual(run(cp, ["lint", self.write("l.json", [1])])[0], 2)


class Dashboard(TmpMixin, unittest.TestCase):
    def tile(self, **kw):
        t = {"id": "a", "title": "A (last 28 days)", "metric": "m", "definition": "d", "chart": "kpi",
             "time_window": "last 28 days", "comparison": "vs prev", "target": 1, "headline": True}
        t.update(kw)
        return t

    def lint(self, spec):
        rc, out, _ = run(dl, [self.write("d.json", spec), "--json"])
        return rc, [f["rule"] for f in json.loads(out)["findings"]]

    def base(self, tiles):
        return {"title": "T", "question": "Q?", "owner": "o", "refresh": "daily", "tiles": tiles}

    def test_assets(self):
        self.assertEqual(run(dl, [str(DASH / "assets/good.dashboard.json")])[0], 0)
        rc, out, _ = run(dl, [str(DASH / "assets/bad.dashboard.json"), "--json"])
        self.assertEqual(rc, 1)
        rules = {f["rule"] for f in json.loads(out)["findings"]}
        for r in ("missing-question", "too-many-headline-kpis", "missing-definition", "missing-owner",
                  "unlabelled-mixed-windows", "headline-without-comparison", "unsupported-chart",
                  "pie-too-many-slices", "bar-zero-baseline", "gauge-chart", "colour-only-status"):
            self.assertIn(r, rules)

    def test_headline_counts(self):
        tiles = [self.tile(id=f"t{i}") for i in range(6)]
        self.assertEqual(self.lint(self.base(tiles)), (0, ["headline-kpis-above-5"]))
        rc, rules = self.lint(self.base([self.tile(id=f"t{i}") for i in range(8)]))
        self.assertEqual(rc, 1)
        self.assertIn("too-many-headline-kpis", rules)
        self.assertEqual(self.lint(self.base([self.tile(headline=False)])), (0, ["no-headline-kpi"]))

    def test_inherit_owner_and_freshness(self):
        spec = self.base([self.tile()])
        self.assertEqual(self.lint(spec), (0, []))
        del spec["owner"], spec["refresh"]
        self.assertEqual(self.lint(spec), (1, ["missing-owner", "missing-freshness"]))

    def test_mixed_windows_labelled(self):
        ok = self.base([self.tile(), self.tile(id="b", title="Trend (last 12 months)", time_window="last 12 months")])
        self.assertEqual(self.lint(ok), (0, []))
        bad = self.base([self.tile(), self.tile(id="b", title="Trend", time_window="last 12 months")])
        self.assertEqual(self.lint(bad), (1, ["unlabelled-mixed-windows"]))

    def test_dup_id_and_3d(self):
        rc, rules = self.lint(self.base([self.tile(), self.tile(chart="3d_pie")]))
        self.assertEqual(rc, 1)
        self.assertEqual(rules, ["duplicate-id", "unsupported-chart"])

    def test_validation(self):
        for spec in ({"title": "T", "tiles": []}, {"title": "T", "tiles": [self.tile(defintion="x")]},
                     {"title": "T", "tiles": [self.tile(headline="yes")]},
                     {"title": "T", "tiles": [self.tile(target=True)]},
                     {"title": "T", "tiles": [self.tile(categories=-1)]},
                     {"tiles": [self.tile()]}, {"title": "T", "tiles": [self.tile(), 3]},
                     {"title": "T", "extra": 1, "tiles": [self.tile()]}):
            with self.subTest(spec=spec):
                self.assertEqual(run(dl, [self.write("v.json", spec)])[0], 2)
        self.assertEqual(run(dl, [self.write("nan.json", '{"title": "T", "tiles": [{"target": NaN}]}')])[0], 2)
        self.assertEqual(run(dl, [])[0], 2)
        self.assertEqual(run(dl, ["-h"])[0], 0)


class Leakage(TmpMixin, unittest.TestCase):
    ARGS = ["--target", "churned", "--id", "row_id", "--group", "customer_id", "--time", "snapshot_date", "--json"]

    def audit(self, train, test, extra=None):
        rc, out, err = run(la, [str(train), str(test)] + (extra if extra is not None else self.ARGS))
        return rc, (json.loads(out) if out else None), err

    def test_examples_regenerate_identically(self):
        files = mk.make(self.tmp)
        for f in files:
            with self.subTest(f=f.name):
                self.assertEqual(f.read_bytes(), (LEAK / "assets" / f.name).read_bytes())
                self.assertNotIn(b"\r\n", f.read_bytes())

    def test_leaky_example(self):
        rc, r, _ = self.audit(LEAK / "assets/leaky_train.csv", LEAK / "assets/leaky_test.csv")
        self.assertEqual(rc, 1)
        got = {(f["severity"], f["check"], f["column"]) for f in r["findings"]}
        for item in (("high", "exact-duplicates", None), ("high", "group-overlap", "customer_id"),
                     ("high", "time-overlap", "snapshot_date"), ("high", "identical-to-target", "churn_flag"),
                     ("high", "single-feature", "cancel_reason"), ("medium", "single-feature", "refund_amount"),
                     ("low", "name-hint", "refund_amount")):
            self.assertIn(item, got)
        dup = next(f for f in r["findings"] if f["check"] == "exact-duplicates")
        self.assertEqual(dup["details"]["count"], 12)

    def test_clean_example(self):
        rc, r, _ = self.audit(LEAK / "assets/clean_train.csv", LEAK / "assets/clean_test.csv")
        self.assertEqual(rc, 0)
        self.assertEqual(r["findings"], [])
        self.assertLess(r["top_features"][0]["score"], 0.8)

    def test_auc_and_spearman(self):
        self.assertEqual(la.rank_auc([1, 2, 3, 4], [False, False, True, True]), 1.0)
        self.assertEqual(la.rank_auc([1, 1, 1, 1], [False, True, False, True]), 0.5)
        self.assertAlmostEqual(la.rank_auc([1, 2, 3, 4], [False, True, False, True]), 0.75)
        self.assertIsNone(la.rank_auc([1, 2], [True, True]))
        self.assertAlmostEqual(la.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(la.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertEqual(la.average_ranks([5, 1, 5]), [2.5, 1.0, 2.5])

    def test_numeric_target_and_identical(self):
        hdr = "id,x,copy,noise,y\n"
        tr = hdr + "".join(f"{i},{i * 2},{i * 3},{(i * 7) % 5},{i * 3}\n" for i in range(80))
        te = hdr + "".join(f"{i},{i * 2},{i * 3},{(i * 7) % 5},{i * 3}\n" for i in range(80, 90))
        rc, r, _ = self.audit(self.write("tr.csv", tr), self.write("te.csv", te), ["--target", "y", "--id", "id",
                                                                                     "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(r["target_kind"], "numeric")
        checks = {(f["check"], f["column"]) for f in r["findings"]}
        self.assertIn(("identical-to-target", "copy"), checks)
        self.assertIn(("single-feature", "x"), checks)
        self.assertNotIn(("single-feature", "noise"), checks)

    def test_time_parsing_and_errors(self):
        tr = self.write("tr.csv", "t,f,y\n2025-01-01T00:00:00Z,a,0\n2025-02-01,b,1\n2025-03-01,a,1\n")
        te = self.write("te.csv", "t,f,y\n2025-01-15,a,0\n")
        rc, r, _ = self.audit(tr, te, ["--target", "y", "--time", "t", "--json"])
        self.assertEqual(rc, 1)
        self.assertIn("time-overlap", {f["check"] for f in r["findings"]})
        bad_t = self.write("bt.csv", "t,f,y\nyesterday,a,0\n")
        for argv in ([tr, bad_t, "--target", "y", "--time", "t"], [tr, te, "--target", "nope"],
                     [tr, te, "--target", "y", "--group", "missing"], [tr, te, "--target", "y", "--high", "2"],
                     [tr, te, "--target", "y", "--medium", "0.99", "--high", "0.95"],
                     [tr, te, "--target", "y", "--id", "y"], [tr, self.write("e.csv", ""), "--target", "y"],
                     [tr, self.write("r.csv", "t,f,y\n1,2\n"), "--target", "y"],
                     [tr, self.write("d.csv", "t,t,y\n1,2,3\n"), "--target", "y"],
                     [self.write("one.csv", "f,y\na,1\nb,1\n"), te, "--target", "y"],
                     [tr, te], ["missing.csv", te, "--target", "y"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(la, argv)[0], 2)
        self.assertEqual(run(la, ["--help"])[0], 0)

    def test_test_without_target_and_name_hints(self):
        tr = self.write("tr.csv", "uid,days_after_signup,y\n" + "".join(f"u{i},{i % 9},{i % 2}\n" for i in range(30)))
        te = self.write("te.csv", "uid,days_after_signup\n" + "".join(f"v{i},{i % 9}\n" for i in range(10)))
        rc, r, out = self.audit(tr, te, ["--target", "y", "--json"])
        self.assertEqual(rc, 0)
        self.assertFalse(r["test_has_target"])
        self.assertIn(("low", "name-hint"), {(f["severity"], f["check"]) for f in r["findings"]})
        # uid is unique per row: in-sample category AUC would be 1.0, so it must be skipped, not flagged
        self.assertNotIn("uid", {s["column"] for s in r["top_features"]})

    def test_multiclass(self):
        rows = "".join(f"{['r', 'g', 'b'][i % 3]},{['x', 'y', 'z'][i % 3]},{i % 4}\n" for i in range(60))
        tr = self.write("tr.csv", "c,leak,o\n" + rows)
        te = self.write("te.csv", "c,leak,o\n" + rows[:60])
        rc, r, _ = self.audit(tr, te, ["--target", "c", "--json"])
        self.assertEqual(r["target_kind"], "multiclass")
        self.assertEqual(rc, 1)
        self.assertIn(("identical-to-target", "leak"), {(f["check"], f["column"]) for f in r["findings"]})


if __name__ == "__main__":
    unittest.main()
