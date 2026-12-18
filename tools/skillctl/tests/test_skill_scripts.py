"""Tests for scripts shipped inside skills (they must be correct: agents trust their output)."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contrast = load("skills/15-frontend-design-3d/accessibility-audit/scripts/contrast.py", "contrast")


class ContrastTests(unittest.TestCase):
    def test_black_on_white_is_21(self):
        self.assertAlmostEqual(contrast.contrast_ratio("#000", "#fff"), 21.0, places=2)

    def test_same_colour_is_1(self):
        self.assertAlmostEqual(contrast.contrast_ratio("#336699", "#336699"), 1.0, places=5)

    def test_known_grey_boundaries(self):
        # #767676 is the lightest grey passing AA on white; #777777 fails.
        self.assertGreaterEqual(contrast.contrast_ratio("#767676", "#ffffff"), 4.5)
        self.assertLess(contrast.contrast_ratio("#777777", "#ffffff"), 4.5)

    def test_order_independent(self):
        self.assertAlmostEqual(contrast.contrast_ratio("#1c1917", "#faf7f2"),
                               contrast.contrast_ratio("#faf7f2", "#1c1917"))

    def test_formats(self):
        self.assertAlmostEqual(contrast.contrast_ratio("rgb(0, 0, 0)", "#ffffff"), 21.0, places=2)
        # fully transparent black text on white = white on white
        self.assertAlmostEqual(contrast.contrast_ratio("#00000000", "#ffffff"), 1.0, places=5)
        with self.assertRaises(ValueError):
            contrast.parse_color("not-a-colour")

    def test_large_text_threshold(self):
        aa, _ = contrast.verdict(3.2, large=True)
        self.assertTrue(aa)
        aa, _ = contrast.verdict(3.2, large=False)
        self.assertFalse(aa)

    def test_pairs_file_with_hex_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pairs.txt"
            p.write_text("# palette checks\n#000000 #ffffff body text\n#1c1917 #faf7f2  # inline comment\n",
                         encoding="utf-8")
            self.assertEqual(contrast.main(["--pairs", str(p)]), 0)
            p.write_text("#777777 #ffffff muted\n", encoding="utf-8")
            self.assertEqual(contrast.main(["--pairs", str(p)]), 1)


if __name__ == "__main__":
    unittest.main()
