"""Regression tests for tooling bugs found in the audit (installer, eval harness, index, lint, frontmatter)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common  # noqa: E402
import eval as ev  # noqa: E402
import install as inst  # noqa: E402
import lint  # noqa: E402
from index import installable_files, skill_checksum  # noqa: E402

try:
    import yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:
    HAVE_YAML = False

QUIET = lambda *_: None  # noqa: E731


def make_repo(root: Path, requires=None) -> Path:
    """Fake repo: alpha requires beta (optional), gamma standalone."""
    requires = requires or {}
    skills = []
    for domain, name, tags in (("11-ai-security", "alpha-skill", ["Security"]),
                               ("08-rag", "beta-skill", ["rag"]),
                               ("08-rag", "gamma-skill", ["rag"])):
        d = root / "skills" / domain / name
        (d / "scripts").mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n# {name}\n", encoding="utf-8")
        (d / "scripts" / "helper.py").write_text("print('hi')\n", encoding="utf-8")
        skills.append({"name": name, "path": f"skills/{domain}/{name}", "domain": domain, "type": "playbook",
                       "tier": "bronze", "hardware": "cpu", "tags": tags, "version": "0.1.0",
                       "requires": requires.get(name, []), "sha256": skill_checksum(d)})
    (root / "registry").mkdir(exist_ok=True)
    (root / "registry" / "index.json").write_text(json.dumps({"skills": skills}), encoding="utf-8")
    return root


class InstallerAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo = make_repo(base / "repo", requires={"alpha-skill": ["beta-skill"]})
        self.target = base / "target" / "skills"
        self.skills = inst.load_index(self.repo)
        self.by_name = {s["name"]: s for s in self.skills}

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *argv):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            code = inst.main(["--no-banner", "--source", str(self.repo), "--target", str(self.target), *argv])
        return code, err.getvalue()

    # 1. link installs can be updated and uninstalled, and the source is never deleted
    def test_link_install_update_and_uninstall(self):
        probe = Path(self.tmp.name) / "probe"
        try:
            os.symlink(self.repo, probe, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not permitted here")
        probe.unlink()
        gamma = [self.by_name["gamma-skill"]]
        inst.install(self.repo, self.target, gamma, link=True, log=QUIET)
        dest = self.target / "gamma-skill"
        self.assertTrue(dest.is_symlink())
        self.assertEqual(inst._safe_dest(self.target, "gamma-skill"), self.target.resolve() / "gamma-skill")
        self.assertEqual(inst.install(self.repo, self.target, gamma, link=True, log=QUIET), 1)  # update works
        self.assertEqual(inst.uninstall(self.target, ["gamma-skill"], log=QUIET), 1)
        self.assertFalse(os.path.lexists(dest))
        self.assertTrue((self.repo / "skills" / "08-rag" / "gamma-skill" / "SKILL.md").is_file(),
                        "uninstalling a link must not delete the source checkout")

    def test_remove_never_rmtrees_through_a_link(self):
        d = Path(self.tmp.name) / "pretend-link"
        (d / "inner").mkdir(parents=True)
        with mock.patch.object(inst, "_is_link", return_value=True), \
                mock.patch.object(inst.shutil, "rmtree") as rmtree, \
                mock.patch.object(inst.os, "unlink", side_effect=OSError("is a directory")), \
                mock.patch.object(inst.os, "rmdir") as rmdir:
            inst._remove(d)
        rmtree.assert_not_called()
        rmdir.assert_called_once()

    # 2. a failure never strands files without a manifest entry
    def test_checksum_failure_copies_nothing(self):
        chosen = [self.by_name["beta-skill"], dict(self.by_name["gamma-skill"], sha256="0" * 64)]
        with self.assertRaises(inst.InstallError):
            inst.install(self.repo, self.target, chosen, log=QUIET)
        self.assertFalse((self.target / "beta-skill").exists())

    def test_copy_failure_keeps_manifest_in_sync(self):
        real = inst.shutil.copytree
        calls = []

        def flaky(src, dst, *a, **kw):
            if Path(dst).name.startswith("."):  # a top-level staging copy (subfolders recurse through here too)
                calls.append(src)
                if len(calls) == 2:
                    Path(dst).mkdir()
                    (Path(dst) / "partial.txt").write_text("x", encoding="utf-8")
                    raise OSError("disk full")
            return real(src, dst, *a, **kw)
        chosen = [self.by_name["beta-skill"], self.by_name["gamma-skill"]]
        with mock.patch.object(inst.shutil, "copytree", side_effect=flaky):
            with self.assertRaises(OSError):
                inst.install(self.repo, self.target, chosen, log=QUIET)
        self.assertEqual(sorted(inst.read_manifest(self.target)), ["beta-skill"])
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), [inst.MANIFEST, "beta-skill"],
                         "no staging folder or half-copied skill may be left behind")

    # 3. uninstall works for skills that have left the index
    def test_uninstall_skill_missing_from_index(self):
        inst.install(self.repo, self.target, [self.by_name["gamma-skill"]], log=QUIET)
        idx = self.repo / "registry" / "index.json"
        data = json.loads(idx.read_text(encoding="utf-8"))
        data["skills"] = [s for s in data["skills"] if s["name"] != "gamma-skill"]
        idx.write_text(json.dumps(data), encoding="utf-8")
        code, err = self.main("--uninstall", "--skill", "gamma-skill")
        self.assertEqual(code, 0, err)
        self.assertFalse((self.target / "gamma-skill").exists())

    # 4. uninstall does not expand requires
    def test_uninstall_keeps_dependencies(self):
        inst.install(self.repo, self.target, inst.select(self.skills, ["alpha-skill"], [], [], False), log=QUIET)
        self.assertTrue((self.target / "beta-skill").is_dir())
        code, err = self.main("--uninstall", "--skill", "alpha-skill")
        self.assertEqual(code, 0, err)
        self.assertFalse((self.target / "alpha-skill").exists())
        self.assertTrue((self.target / "beta-skill").is_dir(), "a dependency must survive uninstalling its user")

    # 15. everything skipped -> non-zero exit
    def test_all_skipped_exits_nonzero(self):
        (self.target / "gamma-skill").mkdir(parents=True)
        code, err = self.main("--skill", "gamma-skill")
        self.assertEqual(code, 1)
        self.assertIn("nothing was installed", err)

    # 16. tags in the index are matched case-insensitively
    def test_tag_match_is_case_insensitive(self):
        self.assertEqual([s["name"] for s in inst.select(self.skills, [], [], ["security"], False, expand=False)],
                         ["alpha-skill"])

    # 9. OS junk files do not break checksum verification
    def test_os_junk_files_ignored_by_index_and_install(self):
        d = self.repo / "skills" / "08-rag" / "gamma-skill"
        before = skill_checksum(d)
        for junk in (".DS_Store", "Thumbs.db", "desktop.ini", "scripts/.DS_Store"):
            (d / junk).write_bytes(b"\x00junk")
        self.assertEqual(skill_checksum(d), before)
        self.assertFalse(any(common.is_ignored(p.name) for p in installable_files(d)))
        inst.install(self.repo, self.target, [self.by_name["gamma-skill"]], log=QUIET)
        installed = self.target / "gamma-skill"
        self.assertFalse((installed / ".DS_Store").exists())
        self.assertEqual(skill_checksum(installed), self.by_name["gamma-skill"]["sha256"])


class FrontmatterAuditTests(unittest.TestCase):
    # 14. quoted value followed by a comment
    def test_quoted_value_with_comment(self):
        fm = common.parse_frontmatter('name: "my-skill"  # the id\ndescription: \'a # b\' # c\nx: "a\\"b"')
        self.assertEqual(fm["name"], "my-skill")
        self.assertEqual(fm["description"], "a # b")
        self.assertEqual(fm["x"], 'a"b')


class EvalAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def script(self, name, body):
        p = self.d / name
        p.write_text(body, encoding="utf-8")
        return p

    # 5. non-UTF-8 / undecodable output does not crash command_succeeds
    def test_command_succeeds_with_undecodable_output(self):
        s = self.script("bytes.py", "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe bad \\x81')\n")
        r = ev.run_check({"type": "command_succeeds", "command": f"python {s.as_posix()}"}, "", self.d, None)
        self.assertEqual(r["status"], "pass", r)

    # 6. command splitting and prompt passing
    def test_split_command_keeps_windows_paths(self):
        if os.name == "nt":
            self.assertEqual(ev.split_command(r'C:\tools\agent.exe -p "{prompt}"'), [r"C:\tools\agent.exe", "-p", "{prompt}"])
        else:
            self.assertEqual(ev.split_command("agent -p '{prompt}'"), ["agent", "-p", "{prompt}"])

    def _producer(self, command, stdin=False):
        skill = self.d / "skill"
        skill.mkdir(exist_ok=True)
        (skill / "SKILL.md").write_text("---\nname: skill\n---\n", encoding="utf-8")
        return ev.make_command_producer(command, stdin, skill, ".claude/skills", 60, False)

    def test_prompt_file_and_stdin(self):
        echo = self.script("echo.py", "import sys\nprint(open(sys.argv[1], encoding='utf-8').read() if len(sys.argv) > 1 "
                                      "else sys.stdin.read())\n")
        prompt = "line one & two | three\nline two"
        for command, stdin in ((f"python {echo.as_posix()} {{prompt_file}}", False), (f"python {echo.as_posix()}", True)):
            out, work = self._producer(command, stdin)({"id": "c1", "prompt": prompt}, "without_skill", 0)
            ev.shutil.rmtree(work, ignore_errors=True)
            self.assertIn(prompt, out.replace("\r\n", "\n"))
        self.assertIsNone(self._producer(f"python {echo.as_posix()}"), "no way to pass the prompt")

    @unittest.skipUnless(os.name == "nt", "Windows-only .cmd handling")
    def test_cmd_shim_refuses_inline_prompt(self):
        shim = self.script("agent.cmd", "@echo %*\n")
        with self.assertRaises(ValueError) as cm:
            self._producer(f"{shim} -p {{prompt}}")
        self.assertIn("{prompt_file}", str(cm.exception))
        self.assertIsNotNone(self._producer(f"{shim} -f {{prompt_file}}"))

    # 7. timeout kills grandchildren
    def test_timeout_kills_process_tree(self):
        marker = self.d / "grandchild-survived"
        child = self.script("child.py", f"import time, pathlib\ntime.sleep(3)\npathlib.Path({str(marker)!r}).write_text('x')\n")
        parent = self.script("parent.py", f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, {str(child)!r}])\n"
                                          "time.sleep(30)\n")
        started = time.time()
        with self.assertRaises(subprocess.TimeoutExpired):
            ev.run_process([sys.executable, str(parent)], self.d, 1)
        self.assertLess(time.time() - started, 20)
        time.sleep(4)
        self.assertFalse(marker.exists(), "grandchild kept running after the timeout")

    # 8. workspaces are removed when the adapter raises
    def test_workspace_removed_when_adapter_raises(self):
        made = []
        real = ev.tempfile.mkdtemp

        def spy(*a, **kw):
            made.append(real(*a, **kw))
            return made[-1]
        produce = self._producer("definitely-not-a-real-agent-xyz {prompt}")
        with mock.patch.object(ev.tempfile, "mkdtemp", side_effect=spy):
            with self.assertRaises(OSError):
                produce({"id": "c1", "prompt": "hi"}, "with_skill", 0)
        self.assertTrue(made)
        self.assertFalse(any(Path(m).exists() for m in made))

    # 11. + 16. validation of check keys and case ids
    def test_validate_required_keys_and_ids(self):
        data = {"skill": "s", "cases": [
            {"id": "ok-1", "prompt": "p", "checks": [{"type": "regex"}]},
            {"id": "../evil", "prompt": "p", "checks": [{"type": "contains_any", "values": "x"}]},
            {"id": "a.b_c-1", "prompt": "p", "checks": [{"type": "command_succeeds", "command": "  "}]},
        ]}
        errs = ev.validate_cases(data, "s")
        self.assertTrue(any("regex needs" in e and "pattern" in e for e in errs), errs)
        self.assertTrue(any("id must match" in e for e in errs), errs)
        self.assertTrue(any("contains_any needs" in e for e in errs), errs)
        self.assertTrue(any("command_succeeds needs" in e for e in errs), errs)
        self.assertFalse(any("(a.b_c-1): id" in e for e in errs), errs)

    # 12. JSON extraction skips non-JSON fences
    def test_extract_json_prefers_parseable_fence(self):
        text = "Run:\n```bash\nls {x}\n```\nResult:\n```\n{\"a\": 1}\n```"
        self.assertEqual(ev._extract_json(text), {"a": 1})
        self.assertEqual(ev._extract_json('```python\nprint(1)\n```\n```json\n[1, 2]\n```'), [1, 2])
        self.assertEqual(ev._extract_json('the {placeholder} then {"b": 2}'), {"b": 2})

    # 16. errors are reported separately in summary and per_case
    def test_errors_counted_consistently(self):
        data = {"cases": [{"id": "c1", "checks": [{"type": "contains_any", "values": ["ok"]}]}]}

        def produce(case, cond, r):
            if cond == "with_skill" and r == 1:
                raise RuntimeError("adapter blew up")
            return ("ok" if cond == "with_skill" else "no"), None
        rep = ev.run_eval(Path("x"), data, produce, 2, None)
        self.assertEqual(rep["per_case"]["c1"]["with_skill"], {"pass": 1, "graded": 1, "errors": 1})
        self.assertEqual((rep["summary"]["with_skill"]["graded"], rep["summary"]["with_skill"]["errors"]), (1, 1))
        self.assertEqual(rep["summary"]["with_skill"]["rate"], 1.0)
        md = ev.markdown(rep, {"adapter": "mock", "timestamp": "t"})
        self.assertIn("1 error(s)", md)

    @unittest.skipUnless(HAVE_YAML, "PyYAML not installed")
    def test_validate_continues_after_bad_yaml(self):
        for name, text in (("bad-skill", "skill: bad-skill\ncases: [\n  - {id: x\n"),
                           ("good-skill", "skill: good-skill\ncases:\n  - id: c1\n    prompt: p\n    checks:\n"
                                          "      - {type: contains_any, values: [a]}\n")):
            (self.d / "skills" / name / "evals").mkdir(parents=True)
            (self.d / "skills" / name / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
            (self.d / "skills" / name / "evals" / "cases.yaml").write_text(text, encoding="utf-8")
        dirs = [self.d / "skills" / "bad-skill", self.d / "skills" / "good-skill"]
        with mock.patch.object(ev, "find_skill_dirs", return_value=dirs), mock.patch.object(ev, "REPO_ROOT", self.d):
            with redirect_stdout(io.StringIO()) as out:
                code = ev.main(["--validate"])
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] skills/bad-skill", out.getvalue())
        self.assertIn("[ok  ] skills/good-skill", out.getvalue())

    @unittest.skipUnless(HAVE_YAML, "PyYAML not installed")
    def test_report_names_are_unique(self):
        rp = self.d / "r.json"
        rp.write_text(json.dumps({"hook-not-skill": "x"}), encoding="utf-8")
        for _ in range(2):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(ev.main(["--skill", "skill-authoring", "--adapter", "mock", "--responses", str(rp),
                                          "--case", "hook-not-skill", "--with-skill-only", "--out", str(self.d)]), 0)
        self.assertEqual(len(list(self.d.glob("skill-authoring-mock-*.json"))), 2)


class LintAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.skill = Path(self.tmp.name) / "my-skill"
        (self.skill / "evals").mkdir(parents=True)
        (self.skill / "references").mkdir()
        (self.skill / "references" / "a b.md").write_text("x\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write_skill(self, body):
        (self.skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: Use when testing lint.\n---\n" + body,
                                             encoding="utf-8")

    def findings(self, rule):
        return [f for f in lint.lint_skill(self.skill).findings if f.rule == rule]

    # 13. non-UTF-8 cases.yaml is a finding, not a crash
    def test_non_utf8_cases_yaml(self):
        self.write_skill("# T\n")
        (self.skill / "evals" / "cases.yaml").write_bytes(b"skill: my-skill\n# caf\xe9\n")
        self.assertTrue(self.findings("encoding"))

    # 16. link-check false positives
    def test_link_check_false_positives(self):
        self.write_skill("# T\n[enc](references/a%20b.md) and [angle](<references/a b.md>)\n"
                         "```md\n[in fence](nope/missing.md)\n```\n`[inline](nope/also.md)`\n"
                         "[real broken](nope/broken.md)\n")
        broken = [f.message for f in self.findings("broken-link")]
        self.assertEqual(broken, ["link target not found: nope/broken.md"])


if __name__ == "__main__":
    unittest.main()
