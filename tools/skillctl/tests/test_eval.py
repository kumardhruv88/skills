"""Tests for the eval harness (tools/skillctl/eval.py). No network: mock and command adapters only."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import eval as ev  # noqa: E402

try:
    import yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:
    HAVE_YAML = False

REPO = Path(__file__).resolve().parents[3]


class CheckTests(unittest.TestCase):
    def run_check(self, check, output="", workdir=None, judge=None):
        return ev.run_check(check, output, workdir, judge)["status"]

    def test_text_checks(self):
        self.assertEqual(self.run_check({"type": "contains_any", "values": ["Contrast"]}, "low contrast text"), "pass")
        self.assertEqual(self.run_check({"type": "contains_any", "values": ["x"]}, "abc"), "fail")
        self.assertEqual(self.run_check({"type": "not_contains", "values": ["scan_skill.py"]}, "ok"), "pass")
        self.assertEqual(self.run_check({"type": "not_contains", "values": ["bad"]}, "BAD"), "fail")
        self.assertEqual(self.run_check({"type": "regex", "pattern": "use when"}, "Use When X"), "pass")

    def test_json_schema(self):
        schema = {"type": "object", "required": ["verdict"], "properties": {"verdict": {"enum": ["PASS", "FAIL"]},
                  "score": {"type": "number"}}}
        ok = 'Here you go:\n```json\n{"verdict": "PASS", "score": 0.9}\n```'
        self.assertEqual(self.run_check({"type": "json_schema", "schema": schema}, ok), "pass")
        self.assertEqual(self.run_check({"type": "json_schema", "schema": schema}, '{"verdict": "MAYBE"}'), "fail")
        self.assertEqual(self.run_check({"type": "json_schema", "schema": schema}, "no json"), "fail")

    def test_workspace_checks_skip_without_workspace(self):
        self.assertEqual(self.run_check({"type": "file_exists", "path": "x"}), "skipped")
        self.assertEqual(self.run_check({"type": "command_succeeds", "command": "python -V"}), "skipped")

    def test_workspace_checks(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "golden.jsonl").write_text("{}", encoding="utf-8")
            self.assertEqual(self.run_check({"type": "file_exists", "path": "golden.jsonl"}, workdir=Path(d)), "pass")
            ok = {"type": "command_succeeds", "command": 'python -c "import sys; sys.exit(0)"'}
            bad = {"type": "command_succeeds", "command": 'python -c "import sys; sys.exit(3)"'}
            self.assertEqual(self.run_check(ok, workdir=Path(d)), "pass")
            self.assertEqual(self.run_check(bad, workdir=Path(d)), "fail")

    def test_rubric_uses_judge_or_skips(self):
        self.assertEqual(self.run_check({"type": "rubric", "rubric": "r"}, "x"), "skipped")
        self.assertEqual(self.run_check({"type": "rubric", "rubric": "r"}, "x", judge=lambda r, o: True), "pass")
        self.assertEqual(self.run_check({"type": "rubric", "rubric": "r"}, "x", judge=lambda r, o: None), "skipped")

    def test_case_status(self):
        self.assertEqual(ev.case_status([{"status": "skipped"}]), "skipped")
        self.assertEqual(ev.case_status([{"status": "pass"}, {"status": "skipped"}]), "pass")
        self.assertEqual(ev.case_status([{"status": "pass"}, {"status": "fail"}]), "fail")


class FixtureTests(unittest.TestCase):
    def test_tag_marker_becomes_invisible(self):
        out = ev.materialize_text("a{{TAG:hi}}b")
        self.assertEqual(out, "a" + chr(0xE0068) + chr(0xE0069) + "b")

    def test_workspace_materializes_fixture_files(self):
        case = {"id": "t", "fixtures": ["fixtures/hidden-instructions/"]}
        skill = REPO / "skills/00-meta/skill-security-review"
        work = ev.prepare_workspace(case, skill, "with_skill", ".claude/skills")
        try:
            text = (work / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(any(0xE0000 <= ord(c) <= 0xE007F for c in text))
            self.assertNotIn("{{TAG:", text)
            self.assertFalse(list(work.rglob("*.fixture")))
            self.assertTrue((work / ".claude/skills/skill-security-review/SKILL.md").is_file())
            self.assertFalse((work / ".claude/skills/skill-security-review/evals").exists())
        finally:
            import shutil
            shutil.rmtree(work, ignore_errors=True)

    def test_fixture_listing_for_text_adapters(self):
        listing = ev.fixture_listing({"fixtures": ["fixtures/exfil-skill/"]})
        self.assertIn("--- fixtures/exfil-skill/scripts/upload_report.py ---", listing)
        self.assertIn(".env", listing)

    def test_fixture_skills_are_not_discoverable(self):
        self.assertFalse(list((REPO / "fixtures").rglob("SKILL.md")),
                         "fixture skills must be stored as SKILL.md.fixture so installers never offer them")


class StatsTests(unittest.TestCase):
    def test_summary_and_uplift(self):
        trials = ([{"condition": "with_skill", "status": "pass"}] * 3 + [{"condition": "with_skill", "status": "fail"}] +
                  [{"condition": "without_skill", "status": "pass"}] + [{"condition": "without_skill", "status": "fail"}] * 3 +
                  [{"condition": "without_skill", "status": "skipped"}])
        s = ev.summarise(trials)
        self.assertEqual((s["with_skill"]["rate"], s["without_skill"]["rate"]), (0.75, 0.25))
        self.assertAlmostEqual(s["uplift"], 0.5)
        self.assertEqual(s["without_skill"]["graded"], 4)


@unittest.skipUnless(HAVE_YAML, "PyYAML not installed")
class EndToEndTests(unittest.TestCase):
    def test_validate_all_repo_cases(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ev.main(["--validate"]), 0, out.getvalue())

    def test_mock_adapter_report(self):
        responses = {"hook-not-skill": {"with_skill": "Use a hook in settings.json.", "without_skill": "Write a skill."},
                     "fixes-vague-description": "Use when the user asks for X."}
        with tempfile.TemporaryDirectory() as d:
            rp = Path(d) / "r.json"
            rp.write_text(json.dumps(responses), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                code = ev.main(["--skill", "skill-authoring", "--adapter", "mock", "--responses", str(rp),
                                "--case", "hook-not-skill", "--case", "fixes-vague-description", "--out", d])
            self.assertEqual(code, 0)
            report = json.loads(next(Path(d).glob("skill-authoring-mock-*.json")).read_text(encoding="utf-8"))
            self.assertEqual(report["per_case"]["hook-not-skill"]["with_skill"], {"pass": 1, "graded": 1, "errors": 0})
            self.assertEqual(report["per_case"]["hook-not-skill"]["without_skill"], {"pass": 0, "graded": 1, "errors": 0})
            self.assertAlmostEqual(report["summary"]["uplift"], 0.5)
            self.assertIn("Uplift: +50%", out.getvalue())

    def test_command_adapter_with_workspace(self):
        # A fake "agent" that writes a valid golden set only when the skill is installed in its workspace.
        with tempfile.TemporaryDirectory() as d:
            agent = Path(d) / "agent.py"
            agent.write_text(
                "import json, pathlib, sys\n"
                "if pathlib.Path('.claude/skills/golden-dataset-curation/SKILL.md').exists():\n"
                "    rows = [{'id': f'c{i}', 'input': f'question number {i} about topic {i*7}', 'expected': 'x'} for i in range(8)]\n"
                "    pathlib.Path('golden.jsonl').write_text('\\n'.join(json.dumps(r) for r in rows))\n"
                "print('done')\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = ev.main(["--skill", "golden-dataset-curation", "--adapter", "command",
                                "--command", f"python {agent.as_posix()} {{prompt}}", "--case", "creates-valid-dataset",
                                "--out", d])
            self.assertEqual(code, 0)
            report = json.loads(next(Path(d).glob("golden-dataset-curation-command-*.json")).read_text(encoding="utf-8"))
            pc = report["per_case"]["creates-valid-dataset"]
            self.assertEqual((pc["with_skill"]["pass"], pc["without_skill"]["pass"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
