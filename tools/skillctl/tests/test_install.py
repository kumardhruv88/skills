"""Tests for the installer, run against a temporary fake repo so the real tree is never touched."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import install as inst  # noqa: E402
from index import skill_checksum  # noqa: E402


def make_repo(root: Path) -> Path:
    skills = []
    for domain, name, tags in (("11-ai-security", "alpha-skill", ["security"]),
                               ("08-rag", "beta-skill", ["rag", "security"]),
                               ("08-rag", "gamma-skill", ["rag"])):
        d = root / "skills" / domain / name
        (d / "evals").mkdir(parents=True)
        (d / "scripts").mkdir()
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n# {name}\n", encoding="utf-8")
        (d / "evals" / "cases.yaml").write_text(f"skill: {name}\n", encoding="utf-8")
        (d / "scripts" / "helper.py").write_text("print('hi')\n", encoding="utf-8")
        skills.append({"name": name, "path": f"skills/{domain}/{name}", "domain": domain, "type": "playbook",
                       "tier": "bronze", "hardware": "cpu", "tags": tags, "version": "0.1.0",
                       "sha256": skill_checksum(d)})
    (root / "registry").mkdir()
    (root / "registry" / "index.json").write_text(json.dumps({"skills": skills}), encoding="utf-8")
    return root


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo = make_repo(base / "repo")
        self.target = base / "target" / "skills"
        self.skills = inst.load_index(self.repo)
        self.quiet = lambda *_: None

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, chosen, **kw):
        return inst.install(self.repo, self.target, chosen, log=self.quiet, **kw)

    def test_select_by_pack_tag_and_name(self):
        self.assertEqual([s["name"] for s in inst.select(self.skills, [], ["rag"], [], False)],
                         ["beta-skill", "gamma-skill"])
        self.assertEqual({s["name"] for s in inst.select(self.skills, [], [], ["security"], False)},
                         {"alpha-skill", "beta-skill"})
        with self.assertRaises(inst.InstallError):
            inst.select(self.skills, ["nope"], [], [], False)

    def test_install_copies_without_evals_and_writes_manifest(self):
        self.assertEqual(self.run_install(self.skills), 3)
        d = self.target / "alpha-skill"
        self.assertTrue((d / "SKILL.md").is_file())
        self.assertTrue((d / "scripts" / "helper.py").is_file())
        self.assertFalse((d / "evals").exists())
        manifest = json.loads((self.target / inst.MANIFEST).read_text(encoding="utf-8"))["installed"]
        self.assertEqual(set(manifest), {"alpha-skill", "beta-skill", "gamma-skill"})

    def test_with_evals(self):
        self.run_install(self.skills[:1], with_evals=True)
        self.assertTrue((self.target / self.skills[0]["name"] / "evals").is_dir())

    def test_dry_run_changes_nothing(self):
        self.run_install(self.skills, dry_run=True)
        self.assertFalse(self.target.exists())

    def test_reinstall_updates_managed_skill(self):
        self.run_install(self.skills[:1])
        (self.target / self.skills[0]["name"] / "stale.txt").write_text("old", encoding="utf-8")
        self.assertEqual(self.run_install(self.skills[:1]), 1)
        self.assertFalse((self.target / self.skills[0]["name"] / "stale.txt").exists())

    def test_never_overwrites_foreign_folder_without_force(self):
        foreign = self.target / self.skills[0]["name"]
        foreign.mkdir(parents=True)
        (foreign / "mine.txt").write_text("user data", encoding="utf-8")
        self.assertEqual(self.run_install(self.skills[:1]), 0)
        self.assertTrue((foreign / "mine.txt").exists())
        self.assertEqual(self.run_install(self.skills[:1], force=True), 1)
        self.assertFalse((foreign / "mine.txt").exists())

    def test_checksum_mismatch_blocks_install(self):
        (self.repo / self.skills[0]["path"] / "SKILL.md").write_text("tampered", encoding="utf-8")
        with self.assertRaises(inst.InstallError):
            self.run_install(self.skills[:1])
        self.assertEqual(self.run_install(self.skills[:1], verify=False), 1)

    def test_uninstall_removes_only_managed(self):
        self.run_install(self.skills)
        (self.target / "users-own-skill").mkdir()
        self.assertEqual(inst.uninstall(self.target, None, log=self.quiet), 3)
        self.assertTrue((self.target / "users-own-skill").is_dir())
        self.assertFalse((self.target / inst.MANIFEST).exists())

    def test_rejects_unsafe_names(self):
        bad = dict(self.skills[0], name="../escape")
        with self.assertRaises(inst.InstallError):
            self.run_install([bad], verify=False)

    def test_cli_list_and_install(self):
        code = inst.main(["--source", str(self.repo), "--target", str(self.target), "--pack", "11-ai-security"])
        self.assertEqual(code, 0)
        self.assertTrue((self.target / "alpha-skill" / "SKILL.md").is_file())
        code = inst.main(["--source", str(self.repo), "--target", str(self.target), "--uninstall", "--all"])
        self.assertEqual(code, 0)
        self.assertFalse((self.target / "alpha-skill").exists())

    def test_requirements_are_added_transitively(self):
        skills = [dict(s) for s in self.skills]
        skills[0]["requires"] = ["beta-skill"]
        skills[1]["requires"] = ["gamma-skill"]
        names = [s["name"] for s in inst.select(skills, ["alpha-skill"], [], [], False)]
        self.assertEqual(sorted(names), ["alpha-skill", "beta-skill", "gamma-skill"])
        skills[2]["requires"] = ["missing"]
        with self.assertRaises(inst.InstallError):
            inst.select(skills, ["gamma-skill"], [], [], False)

    def test_agent_scope_paths(self):
        agents = inst.load_agents()
        self.assertEqual(agents["claude"]["project"], ".claude/skills")
        self.assertIn("agents", agents)


if __name__ == "__main__":
    unittest.main()
