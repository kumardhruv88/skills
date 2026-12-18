"""Tests for tools/skillctl/marketplace.py (Claude Code plugin marketplace generator)."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("skillctl_marketplace", REPO / "tools/skillctl/marketplace.py")
mp = importlib.util.module_from_spec(spec)
sys.modules["skillctl_marketplace"] = mp
spec.loader.exec_module(mp)

NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class MarketplaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = mp.build()

    def test_required_fields(self):
        self.assertEqual(self.doc["name"], "aiforge")
        self.assertTrue(self.doc["owner"]["name"])
        self.assertGreater(len(self.doc["plugins"]), 1)

    def test_names_and_paths(self):
        names = [p["name"] for p in self.doc["plugins"]]
        self.assertEqual(len(names), len(set(names)))
        for p in self.doc["plugins"]:
            with self.subTest(plugin=p["name"]):
                self.assertRegex(p["name"], NAME)
                self.assertFalse(p["name"].startswith(("claude", "anthropic")))
                for path in [p["source"], *p["skills"]]:
                    self.assertTrue(path.startswith("./"))
                    self.assertNotIn("..", path)
                root = REPO / p["source"]
                self.assertTrue(root.is_dir())
                for s in p["skills"]:
                    self.assertTrue((root / s).is_dir())

    def test_every_skill_reachable_one_level_deep(self):
        skills_on_disk = {d.name for d in REPO.glob("skills/*/*") if (d / "SKILL.md").is_file()}
        everything = next(p for p in self.doc["plugins"] if p["name"] == "aiforge")
        found = set()
        for s in everything["skills"]:
            found |= {d.name for d in (REPO / s).iterdir() if (d / "SKILL.md").is_file()}
        self.assertEqual(found, skills_on_disk)
        per_domain = set()
        for p in self.doc["plugins"]:
            if p["name"] != "aiforge":
                per_domain |= {d.name for d in (REPO / p["source"]).iterdir() if (d / "SKILL.md").is_file()}
        self.assertEqual(per_domain, skills_on_disk)

    def test_check_mode(self):
        old = mp.OUT_PATH
        mp.OUT_PATH = mp.REPO_ROOT / ".claude-plugin" / "__test_marketplace.json"
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(mp.main(["--check"]), 1)
                self.assertEqual(mp.main([]), 0)
                self.assertEqual(mp.main(["--check"]), 0)
            self.assertEqual(json.loads(mp.OUT_PATH.read_text(encoding="utf-8")), mp.build())
        finally:
            mp.OUT_PATH.unlink(missing_ok=True)
            mp.OUT_PATH = old

    def test_domain_slug(self):
        self.assertEqual(mp.domain_slug("11-ai-security"), "ai-security")


if __name__ == "__main__":
    unittest.main()
