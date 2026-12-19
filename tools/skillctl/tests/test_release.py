"""Tests for tools/skillctl/release.py (version checks, reproducible artefacts, release notes)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("skillctl_release", REPO / "tools/skillctl/release.py")
rel = importlib.util.module_from_spec(spec)
sys.modules["skillctl_release"] = rel
spec.loader.exec_module(rel)

CHANGELOG = """# Changelog

## [Unreleased]

## [1.2.3] - 2026-12-01

### Added
- Something.

## [1.2.2] - 2026-11-01

### Fixed
- Older thing.

[1.2.3]: https://example.invalid/v1.2.3
"""


def fake_repo(root: Path, version="1.2.3", pkg="1.2.3", mcp="1.2.3", changelog=CHANGELOG) -> Path:
    (root / "tools/mcp").mkdir(parents=True)
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (root / "package.json").write_text(json.dumps({"name": "x", "version": pkg}), encoding="utf-8")
    (root / "tools/mcp/aiforge_mcp.py").write_text(
        f'SERVER_INFO = {{"name": "aiforge-skills", "title": "t", "version": "{mcp}"}}\n', encoding="utf-8")
    (root / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return root


class CheckTests(unittest.TestCase):
    def test_this_repo_is_consistent(self):
        self.assertEqual(rel.check(), [])

    def test_consistent_fake_repo(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(rel.check(fake_repo(Path(d)), tag="v1.2.3"), [])

    def test_mismatches_are_each_reported(self):
        with tempfile.TemporaryDirectory() as d:
            root = fake_repo(Path(d), version="1.2.3", pkg="1.2.2", mcp="0.5.0")
            problems = rel.check(root, tag="v1.2.4")
            text = "\n".join(problems)
            self.assertIn("package.json", text)
            self.assertIn("aiforge_mcp.py", text)
            self.assertIn("tag 'v1.2.4'", text)
            self.assertEqual(len(problems), 3)

    def test_missing_or_undated_changelog_section(self):
        with tempfile.TemporaryDirectory() as d:
            root = fake_repo(Path(d), version="2.0.0", pkg="2.0.0", mcp="2.0.0")
            self.assertTrue(any("no '## [2.0.0]" in p for p in rel.check(root)))
        with tempfile.TemporaryDirectory() as d:
            root = fake_repo(Path(d), changelog="## [1.2.3]\n\n- x\n")
            self.assertTrue(any("no release date" in p for p in rel.check(root)))
        with tempfile.TemporaryDirectory() as d:
            root = fake_repo(Path(d), changelog="## [1.2.3] - 2026-01-01\n\n## [1.2.2] - 2025-01-01\n- y\n")
            self.assertTrue(any("is empty" in p for p in rel.check(root)))

    def test_not_semver(self):
        with tempfile.TemporaryDirectory() as d:
            root = fake_repo(Path(d), version="1.2", pkg="1.2", mcp="1.2")
            self.assertTrue(any("not semantic versioning" in p for p in rel.check(root)))

    def test_cli_exit_codes(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(rel.main(["check"]), 0)
            self.assertEqual(rel.main(["check", "--tag", "v0.0.0-nope"]), 1)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(rel.main(["bogus"]), 2)


class NotesTests(unittest.TestCase):
    def test_sections_and_link_definitions_are_dropped(self):
        sections = rel.changelog_sections(CHANGELOG)
        self.assertEqual(sections["1.2.3"][0], "2026-12-01")
        self.assertIn("Something", sections["1.2.3"][1])
        self.assertNotIn("Older", sections["1.2.3"][1])
        self.assertNotIn("example.invalid", sections["1.2.3"][1])
        self.assertIsNone(sections["Unreleased"][0])

    def test_notes_include_verification(self):
        with tempfile.TemporaryDirectory() as d:
            text = rel.notes(fake_repo(Path(d)))
        self.assertIn("Something", text)
        self.assertIn("gh attestation verify aiforge-skills-1.2.3.zip", text)


@unittest.skipIf(shutil.which("git") is None, "git not installed")
class LineEndingTests(unittest.TestCase):
    def test_lf_paths_respects_eol_and_minus_text(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / ".gitattributes").write_text("* text=auto eol=lf\n*.sse -text\n*.ps1 text eol=crlf\n",
                                                 encoding="utf-8")
            paths = ["a.txt", "b.sse", "c.ps1"]
            self.assertEqual(rel.lf_paths(root, paths), {"a.txt"})
            self.assertEqual(rel.lf_paths(root, []), set())


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name)
        cls.zip1, cls.sums = rel.build(out=out / "a")
        cls.zip2, _ = rel.build(out=out / "b")
        with zipfile.ZipFile(cls.zip1) as z:
            cls.names = z.namelist()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_reproducible(self):
        self.assertEqual(self.zip1.read_bytes(), self.zip2.read_bytes())

    def test_sha256sums_matches(self):
        digest, name = self.sums.read_text(encoding="utf-8").split()
        self.assertEqual(name, self.zip1.name)
        self.assertEqual(digest, hashlib.sha256(self.zip1.read_bytes()).hexdigest())

    def test_contents(self):
        prefix = f"aiforge-skills-{rel.read_version()}/"
        self.assertTrue(all(n.startswith(prefix) for n in self.names))
        short = {n[len(prefix):] for n in self.names}
        for must in ("VERSION", "CHANGELOG.md", "LICENSE", "registry/index.json", "tools/skillctl/install.py",
                     "tools/mcp/aiforge_mcp.py", "skills/00-meta/skill-authoring/SKILL.md"):
            self.assertIn(must, short)
        self.assertFalse(any(n.startswith("tools/skillctl/tests/") for n in short))
        self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in short))
        self.assertFalse(any(n.startswith(("docs/", "fixtures/", "node_modules/")) for n in short))
        index = json.loads((REPO / "registry/index.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(1 for n in short if n.endswith("/SKILL.md") and n.startswith("skills/")),
                         index["count"])

    def test_extracted_bundle_installs(self):
        with tempfile.TemporaryDirectory() as d:
            with zipfile.ZipFile(self.zip1) as z:
                z.extractall(d)
            src = Path(d) / f"aiforge-skills-{rel.read_version()}"
            proj = Path(d) / "proj"
            res = subprocess.run([sys.executable, str(src / "tools/skillctl/install.py"), "--agent", "claude",
                                  "--skill", "vram-estimation", "--project-dir", str(proj), "--no-banner"],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue((proj / ".claude/skills/vram-estimation/SKILL.md").is_file())

    def test_build_refuses_inconsistent_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "r"
            shutil.copytree(REPO / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__", "tests"))
            for f in ("VERSION", "package.json", "CHANGELOG.md"):
                shutil.copy(REPO / f, root / f)
            (root / "VERSION").write_text("9.9.9\n", encoding="utf-8")
            res = subprocess.run([sys.executable, str(root / "tools/skillctl/release.py"), "build",
                                  "--out", str(Path(d) / "out")], capture_output=True, text=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("package.json", res.stderr)
            self.assertFalse((Path(d) / "out").exists())


if __name__ == "__main__":
    unittest.main()
