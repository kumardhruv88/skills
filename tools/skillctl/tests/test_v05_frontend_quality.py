"""Tests for the v0.5 frontend-quality skills in skills/15-frontend-design-3d/:
design-system-generation (tokens.py), anti-slop-design-review (slop_scan.py),
responsive-and-mobile-layout (responsive_lint.py), web-performance-vitals (vitals_report.py)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DOMAIN = REPO / "skills/15-frontend-design-3d"


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, DOMAIN / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


tokens = load("fq_tokens", "design-system-generation/scripts/tokens.py")
slop = load("fq_slop_scan", "anti-slop-design-review/scripts/slop_scan.py")
resp = load("fq_responsive_lint", "responsive-and-mobile-layout/scripts/responsive_lint.py")
vitals = load("fq_vitals_report", "web-performance-vitals/scripts/vitals_report.py")
contrast_ref = load("fq_contrast", "accessibility-audit/scripts/contrast.py")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


def write(d, name, text):
    p = Path(d) / name
    p.write_text(text, encoding="utf-8")
    return str(p)


# ---------------- tokens.py ----------------

class ColourMaths(unittest.TestCase):
    def test_oklch_reference_and_roundtrip(self):
        # DTCG 2025.10 Color module example: #ff00ff = oklch(0.7016 0.3225 328.363)
        L, c, h = tokens.oklab_to_oklch(tokens.srgb_to_oklab((1.0, 0.0, 1.0)))
        self.assertAlmostEqual(L, 0.7016, places=3)
        self.assertAlmostEqual(c, 0.3225, places=3)
        self.assertAlmostEqual(h, 328.363, places=1)
        for rgb in [(0.2, 0.4, 0.6), (1.0, 1.0, 1.0), (0.0, 0.0, 0.0), (0.9, 0.1, 0.05)]:
            back = tokens.oklab_to_srgb(tokens.srgb_to_oklab(rgb))
            for a, b in zip(rgb, back):
                self.assertAlmostEqual(a, b, places=5)

    def test_gamut_clip_keeps_l_and_h(self):
        L, c, h = tokens.gamut_clip((0.9, 0.4, 260.0))
        self.assertEqual((L, h), (0.9, 260.0))
        self.assertLess(c, 0.4)
        self.assertTrue(tokens.in_gamut(tokens.oklch_to_oklab((L, c, h))))

    def test_contrast_matches_accessibility_audit(self):
        for fg, bg in [("#777777", "#ffffff"), ("#57534e", "#faf7f2"), ("#b45309", "#ffffff")]:
            (f, _), (b, _) = tokens.hex_to_rgb(fg), tokens.hex_to_rgb(bg)
            self.assertAlmostEqual(tokens.contrast(f, 1, b), contrast_ref.contrast_ratio(fg, bg), places=9)


class Tokens(unittest.TestCase):
    def test_generate_passes_check_for_many_seeds(self):
        for seed in ("#b45309", "#7c3aed", "#facc15", "#22c55e", "#0ea5e9", "#000080", "#e11d48"):
            for grid in ("4", "8"):
                with self.subTest(seed=seed, grid=grid):
                    rc, out, _ = run(tokens, ["generate", "--seed", seed, "--grid", grid])
                    self.assertEqual(rc, 0)
                    doc = json.loads(out)
                    r = tokens.check(doc, list(tokens.DEFAULT_ROLES), int(grid))
                    self.assertTrue(r["ok"], r["findings"])
                    self.assertTrue(all(c["pass"] for c in r["contrast"]))

    def test_generated_shapes_follow_dtcg(self):
        doc = json.loads(run(tokens, ["generate", "--seed", "#b45309"])[1])
        c = doc["palette"]["accent"]["500"]["$value"]
        self.assertEqual(c["colorSpace"], "srgb")
        self.assertEqual(len(c["components"]), 3)
        self.assertEqual(doc["space"]["$type"], "dimension")
        self.assertEqual(set(doc["space"]["4"]["$value"]), {"value", "unit"})
        self.assertEqual(doc["duration"]["base"]["$value"], {"value": 200, "unit": "ms"})
        self.assertRegex(doc["color"]["accent"]["$value"], r"^\{palette\.accent\.\d+\}$")
        size = doc["font"]["size"]
        self.assertAlmostEqual(size["step-1"]["$value"]["value"], 1.25)

    def test_example_asset_ok_and_bad_asset_findings(self):
        self.assertEqual(run(tokens, ["check", str(DOMAIN / "design-system-generation/assets/tokens.example.json")])[0], 0)
        rc, out, _ = run(tokens, ["check", str(DOMAIN / "design-system-generation/assets/tokens.bad.json"), "--json"])
        self.assertEqual(rc, 1)
        rules = {f["rule"] for f in json.loads(out)["findings"]}
        self.assertEqual(rules, {"missing-role", "contrast", "near-duplicate-color", "off-grid-spacing"})
        self.assertIn("2.85", out)

    def test_css_and_tailwind_emit(self):
        path = str(DOMAIN / "design-system-generation/assets/tokens.example.json")
        rc, css, _ = run(tokens, ["css", path])
        self.assertEqual(rc, 0)
        self.assertIn("--color-accent: var(--palette-accent-", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("cubic-bezier(0.2, 0, 0, 1)", css)
        rc, tw, _ = run(tokens, ["css", path, "--format", "tailwind"])
        self.assertIn("@theme inline", tw)
        self.assertIn("--color-text-muted: var(--color-text-muted)", tw)
        self.assertIn("--text-step-0: var(--font-size-step-0)", tw)

    def test_errors(self):
        with tempfile.TemporaryDirectory() as d:
            cases = [
                ["generate", "--seed", "#888888"],             # grey seed
                ["generate", "--seed", "nope"],
                ["generate", "--seed", "#b45309", "--ratio", "3"],
                ["check", write(d, "a.json", "[1]")],
                ["check", write(d, "b.json", "{not json")],
                ["check", write(d, "c.json", '{"color": {"$type": "color", "x": {"$value": "{color.y}"}}}')],
                ["check", write(d, "d.json", '{"color": {"$type": "color", "x": {"$value": "{color.x}"}}}')],
                ["check", write(d, "e.json", '{"color": {"$type": "color", "x": {"$value": {"colorSpace": "srgb", "components": [2, 0, 0]}}}}')],
                ["check", write(d, "f.json", '{"a.b": {"$value": 1}}')],
                ["check", str(Path(d) / "missing.json")],
                ["nope"],
            ]
            for argv in cases:
                with self.subTest(argv=argv):
                    self.assertEqual(run(tokens, argv)[0], 2)
        self.assertEqual(run(tokens, ["--help"])[0], 0)


# ---------------- slop_scan.py ----------------

class SlopScan(unittest.TestCase):
    def test_slop_example_fires(self):
        rc, out, _ = run(slop, [str(DOMAIN / "anti-slop-design-review/assets/slop.example.html"), "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        fired = {s["id"] for s in r["signals"] if s["fired"]}
        for sig in ("purple-gradient", "lorem-ipsum", "placeholder-images", "emoji-headings-lists", "cliche-copy",
                    "font-families", "uniform-cards", "centred-text", "off-grid-spacing", "colors"):
            self.assertIn(sig, fired)
        self.assertEqual(r["score"], 100)
        ev = {s["id"]: s["evidence"] for s in r["signals"]}
        self.assertTrue(all(":" in e for e in ev["purple-gradient"]))

    def test_considered_example_passes(self):
        rc, out, _ = run(slop, [str(DOMAIN / "anti-slop-design-review/assets/considered.example.html"),
                                str(DOMAIN / "anti-slop-design-review/assets/considered.example.css"), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["score"], 0)

    def test_allow_and_token_definitions(self):
        with tempfile.TemporaryDirectory() as d:
            css = ":root{" + "".join(f"--c{i}: #{i:02x}{i:02x}{i:02x};" for i in range(30)) + "}\n" \
                  ".hero{background:linear-gradient(90deg,#7c3aed,#6d28d9)}\n"
            p = write(d, "a.css", css)
            r = json.loads(run(slop, [p, "--json"])[1])
            sig = {s["id"]: s for s in r["signals"]}
            self.assertEqual(sig["colors"]["count"], 2)        # token definitions are not stray colours
            self.assertTrue(sig["purple-gradient"]["fired"])
            rc, out, _ = run(slop, [p, "--json", "--allow", "purple-gradient", "--max-score", "0"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out)["signals"][0]["allowed"])

    def test_prose_is_not_tailwind_and_anchors_are_not_colours(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "a.html", '<p>The rounded shadow of the text-center stone.</p>'
                                   '<a href="#add">x</a><a href="#bad">y</a><svg fill="url(#cafe)"></svg>')
            sig = {s["id"]: s for s in json.loads(run(slop, [p, "--json"])[1])["signals"]}
            self.assertEqual((sig["radii"]["count"], sig["shadows"]["count"], sig["centred-text"]["count"],
                              sig["colors"]["count"]), (0, 0, 0, 0))

    def test_minified_input_is_fast(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "big.css", ("a{" + "x" * 5000 + "(" * 2000 + "#" * 3000) * 60)
            t = time.perf_counter()
            run(slop, [p])
            self.assertLess(time.perf_counter() - t, 10)

    def test_errors(self):
        self.assertEqual(run(slop, ["does-not-exist"])[0], 2)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(slop, [d])[0], 2)  # no scannable files
            p = write(d, "a.css", "a{}")
            self.assertEqual(run(slop, [p, "--allow", "nope"])[0], 2)
            self.assertEqual(run(slop, [p, "--max-score", "101"])[0], 2)
        self.assertEqual(run(slop, ["--help"])[0], 0)


# ---------------- responsive_lint.py ----------------

class ResponsiveLint(unittest.TestCase):
    def test_bad_example(self):
        rc, out, _ = run(resp, [str(DOMAIN / "responsive-and-mobile-layout/assets/bad.example.html"), "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        rules = {f["rule"] for f in r["findings"]}
        self.assertEqual(rules, {"viewport-zoom-blocked", "fixed-width", "width-100vw", "vh-100",
                                 "img-no-dimensions", "small-font", "small-target", "desktop-first"})
        self.assertEqual(r["counts"]["error"], 2)
        lines = {f["line"] for f in r["findings"] if f["rule"] == "small-target"}
        self.assertEqual(lines, {12, 20})

    def test_good_example(self):
        rc, out, _ = run(resp, [str(DOMAIN / "responsive-and-mobile-layout/assets/good.example.html"),
                                str(DOMAIN / "responsive-and-mobile-layout/assets/good.example.css")])
        self.assertEqual(rc, 0, out)

    def test_rules_in_isolation(self):
        f = resp.lint_text
        self.assertEqual([x["rule"] for x in f("<!doctype html><html><head><title>x</title></head></html>", "a.html")],
                         ["viewport-missing"])
        self.assertEqual(f("<div>component fragment</div>", "a.jsx"), [])
        self.assertEqual([x["rule"] for x in f('<meta name="viewport" content="initial-scale=1">', "a.html")],
                         ["viewport-width"])
        self.assertEqual(f("@media (min-width: 1024px) { .a { max-width: 1200px } }", "a.css"), [])
        self.assertEqual(f(".h { min-height: 100vh; min-height: 100dvh; }", "a.css"), [])
        self.assertEqual(f(".btn { width: 20px; height: 20px; padding: 12px; }", "a.css"), [])
        self.assertEqual([x["rule"] for x in f('<button class="size-5">x</button>', "a.tsx")], ["small-target"])
        self.assertEqual(f('<button class="size-5 p-2">x</button>', "a.tsx"), [])
        self.assertEqual([x["rule"] for x in f(".x { font-size: 0.625rem }", "a.css")], ["small-font"])
        self.assertEqual(f('<img src="a.jpg" class="aspect-video w-full" alt="">', "a.html"), [])
        self.assertEqual(f("@media (max-width: 40rem) {} @media (min-width: 60rem) {}", "a.css"), [])

    def test_fail_on_error_and_info_never_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "a.css", ".hero { height: 100vh; } .w { width: 800px; }")
            self.assertEqual(run(resp, [p])[0], 1)
            self.assertEqual(run(resp, [p, "--fail-on", "error"])[0], 0)
            p2 = write(d, "b.css", ".hero { height: 100vh; }")
            self.assertEqual(run(resp, [p2])[0], 0)

    def test_minified_input_is_fast(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "big.css", ("button" + " " * 4000 + "<img " + "a" * 3000) * 60)
            t = time.perf_counter()
            run(resp, [p])
            self.assertLess(time.perf_counter() - t, 10)

    def test_errors(self):
        self.assertEqual(run(resp, ["nope.html"])[0], 2)
        self.assertEqual(run(resp, [])[0], 2)
        self.assertEqual(run(resp, ["--help"])[0], 0)


# ---------------- vitals_report.py ----------------

LH = DOMAIN / "web-performance-vitals/assets/lighthouse.synthetic.json"
FIELD = DOMAIN / "web-performance-vitals/assets/field.synthetic.jsonl"


class Vitals(unittest.TestCase):
    def test_thresholds_and_p75(self):
        self.assertEqual(vitals.rate("LCP", 2500), "good")
        self.assertEqual(vitals.rate("LCP", 2501), "needs-improvement")
        self.assertEqual(vitals.rate("INP", 501), "poor")
        self.assertEqual(vitals.rate("CLS", 0.1), "good")
        self.assertEqual(vitals.rate("CLS", 0.26), "poor")
        self.assertEqual(vitals.rate("TBT", 160, "desktop"), "needs-improvement")
        self.assertEqual(vitals.p75([1, 2, 3, 4]), 3)
        self.assertEqual(vitals.p75(list(range(1, 101))), 75)

    def test_synthetic_lab_and_field(self):
        rc, out, _ = run(vitals, ["--lighthouse", str(LH), "--field", str(FIELD), "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        self.assertEqual(r["lab"]["performance_score"], 62)
        self.assertEqual(r["lab"]["metrics"]["LCP"]["value"], 3400)
        self.assertEqual(r["lab"]["metrics"]["CLS"]["rating"], "needs-improvement")
        ids = [o["id"] for o in r["lab"]["opportunities"]]
        self.assertEqual(ids[1:3], ["prioritize-lcp-image", "render-blocking-resources"])
        self.assertIn("modern-image-formats", ids)       # overallSavingsMs fallback
        self.assertNotIn("font-display", ids)             # passed audit
        self.assertNotIn("uses-http2", ids)               # notApplicable
        f = r["field"]["metrics"]
        self.assertEqual(f["LCP"]["rating"], "needs-improvement")
        self.assertEqual(f["INP"]["rating"], "good")
        self.assertEqual(f["LCP"]["n"], 80)
        lcp = next(b for b in r["budget"] if b["metric"] == "LCP")
        self.assertEqual((lcp["source"], lcp["pass"]), ("field p75", False))

    def test_budget_variants(self):
        self.assertEqual(run(vitals, ["--field", str(FIELD), "--budget", "INP=200,CLS=0.1"])[0], 0)
        rc, out, _ = run(vitals, ["--lighthouse", str(LH), "--budget", "score=60,CLS=0.2", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(run(vitals, ["--lighthouse", str(LH), "--budget", "score=90"])[0], 1)
        rc, out, _ = run(vitals, ["--lighthouse", str(LH), "--budget", "INP=200", "--json"])
        self.assertEqual(rc, 0)                            # no INP data: not checked, not failed
        self.assertIsNone(json.loads(out)["budget"][0]["pass"])

    def test_small_sample_warning(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "f.jsonl", '{"name": "LCP", "value": 1200, "rating": "good"}\n\n'
                                    '{"name": "CLS", "value": 0.3}\n')
            rc, out, _ = run(vitals, ["--field", p, "--json"])
            r = json.loads(out)
            self.assertEqual(rc, 1)                        # CLS 0.3 over default budget
            self.assertTrue(r["field"]["warnings"])

    def test_errors(self):
        with tempfile.TemporaryDirectory() as d:
            bad = [
                ["--lighthouse", write(d, "a.json", "{}")],
                ["--lighthouse", write(d, "b.json", '{"audits": {}, "runtimeError": {"code": "NO_FCP"}}')],
                ["--lighthouse", write(d, "c.json", '{"audits": {"largest-contentful-paint": {"numericValue": -1}}}')],
                ["--lighthouse", write(d, "d.json", '{"audits": {"speed-index": {"numericValue": 1}}}')],
                ["--field", write(d, "e.jsonl", '{"name": "FID", "value": 3}\n')],
                ["--field", write(d, "f.jsonl", '{"name": "LCP", "value": "fast"}\n')],
                ["--field", write(d, "g.jsonl", '{"name": "LCP", "value": 1, "rating": "ok"}\n')],
                ["--field", write(d, "h.jsonl", "not json\n")],
                ["--field", write(d, "i.jsonl", "\n")],
                ["--field", str(FIELD), "--budget", "LCP"],
                ["--field", str(FIELD), "--budget", "XYZ=1"],
                ["--field", str(FIELD), "--budget", "score=200"],
                ["--field", str(FIELD), "--top", "99"],
                [],
            ]
            for argv in bad:
                with self.subTest(argv=argv):
                    self.assertEqual(run(vitals, argv)[0], 2)
        self.assertEqual(run(vitals, ["--help"])[0], 0)


if __name__ == "__main__":
    unittest.main()
