"""Tests for registry index checksums: they must be identical on every OS."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from index import installable_files, skill_checksum  # noqa: E402


class ChecksumTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "s"
        (self.d / "evals").mkdir(parents=True)
        (self.d / "scripts").mkdir()
        (self.d / "SKILL.md").write_text("x\n", encoding="utf-8")
        (self.d / "scripts" / "a.py").write_text("print(1)\n", encoding="utf-8")
        (self.d / "evals" / "cases.yaml").write_text("skill: s\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_order_is_case_sensitive_posix(self):
        # 'S' (0x53) sorts before 's' (0x73) on every OS, whatever the filesystem does.
        names = [p.relative_to(self.d).as_posix() for p in installable_files(self.d)]
        self.assertEqual(names, ["SKILL.md", "scripts/a.py"])

    def test_evals_excluded_from_checksum(self):
        before = skill_checksum(self.d)
        (self.d / "evals" / "cases.yaml").write_text("changed\n", encoding="utf-8")
        self.assertEqual(before, skill_checksum(self.d))

    def test_crlf_normalised(self):
        before = skill_checksum(self.d)
        (self.d / "SKILL.md").write_bytes(b"x\r\n")
        self.assertEqual(before, skill_checksum(self.d))

    def test_content_change_detected(self):
        before = skill_checksum(self.d)
        (self.d / "scripts" / "a.py").write_text("print(2)\n", encoding="utf-8")
        self.assertNotEqual(before, skill_checksum(self.d))


if __name__ == "__main__":
    unittest.main()
