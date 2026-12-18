"""Tests for common.py (frontmatter parsing) and lint.py. Run: python -m unittest discover tools/skillctl/tests"""

from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import FrontmatterError, parse_frontmatter, split_frontmatter  # noqa: E402
from lint import lint_skill  # noqa: E402

GOOD_SKILL = textwrap.dedent("""\
    ---
    name: good-skill
    description: Does a useful thing for testing. Use when the user asks for the useful thing in a test.
    license: MIT
    metadata:
      domain: 99-test
      type: playbook
      tier: bronze
      hardware: cpu
      tags: testing
      verified: "2026-12-18"
      version: "0.1.0"
    ---

    # Good Skill

    ## When to use
    - Always in tests.

    ## When not to use
    - Never.

    ## Procedure
    1. Do it. See [details](references/details.md).

    ## Verification
    - It worked.

    ## Common mistakes
    - None.

    ## References
    - Nothing.
    """)

GOOD_CASES = textwrap.dedent("""\
    skill: good-skill
    cases:
      - id: one
        prompt: "a"
        checks:
          - type: contains_any
            values: ["x"]
      - id: two
        prompt: "b"
        checks: []
      - id: three
        prompt: "c"
        checks: []
    """)


def make_skill(root: Path, skill_md: str = GOOD_SKILL, cases: str = GOOD_CASES, folder: str = "good-skill",
               domain: str = "99-test") -> Path:
    d = root / domain / folder
    (d / "evals").mkdir(parents=True)
    (d / "references").mkdir()
    (d / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (d / "references" / "details.md").write_text("# Details\n", encoding="utf-8")
    if cases is not None:
        (d / "evals" / "cases.yaml").write_text(cases, encoding="utf-8")
    return d


def rules(report):
    return {f.rule for f in report.findings if f.level == "error"}


class FrontmatterTests(unittest.TestCase):
    def test_parses_nested_metadata_and_quotes(self):
        fm, body, start = split_frontmatter(GOOD_SKILL)
        data = parse_frontmatter(fm)
        self.assertEqual(data["name"], "good-skill")
        self.assertEqual(data["metadata"]["verified"], "2026-12-18")
        self.assertEqual(data["metadata"]["tier"], "bronze")
        self.assertTrue(body.lstrip().startswith("# Good Skill"))
        self.assertEqual(start, 14)  # closing --- is line 13

    def test_rejects_missing_frontmatter(self):
        with self.assertRaises(FrontmatterError):
            split_frontmatter("# no frontmatter\n")

    def test_rejects_unclosed_frontmatter(self):
        with self.assertRaises(FrontmatterError):
            split_frontmatter("---\nname: x\n")

    def test_rejects_block_scalars_and_duplicates(self):
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("description: >\n  folded")
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("name: a\nname: b")

    def test_strips_bom_and_comments(self):
        fm, _, _ = split_frontmatter("\ufeff---\nname: x  # comment\n---\nbody")
        self.assertEqual(parse_frontmatter(fm)["name"], "x")


class LintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_good_skill_has_no_errors(self):
        report = lint_skill(make_skill(self.root))
        self.assertEqual(report.errors, 0, [f.format() for f in report.findings])

    def test_name_must_match_folder(self):
        report = lint_skill(make_skill(self.root, folder="other-name"))
        self.assertIn("spec-name", rules(report))

    def test_unknown_top_level_key(self):
        skill = GOOD_SKILL.replace("license: MIT", "license: MIT\nauthor: someone")
        self.assertIn("spec-unknown-key", rules(lint_skill(make_skill(self.root, skill))))

    def test_domain_must_match_parent(self):
        report = lint_skill(make_skill(self.root, domain="98-other"))
        self.assertIn("meta-domain", rules(report))

    def test_invalid_enum_and_date(self):
        skill = GOOD_SKILL.replace("tier: bronze", "tier: platinum").replace('"2026-12-18"', "yesterday")
        r = rules(lint_skill(make_skill(self.root, skill)))
        self.assertIn("meta-tier", r)
        self.assertIn("meta-verified", r)

    def test_missing_required_section(self):
        skill = GOOD_SKILL.replace("## Verification\n- It worked.\n", "")
        self.assertIn("body-section", rules(lint_skill(make_skill(self.root, skill))))

    def test_security_section_required_for_security_tags(self):
        skill = GOOD_SKILL.replace("tags: testing", "tags: rag,testing")
        self.assertIn("body-security", rules(lint_skill(make_skill(self.root, skill))))

    def test_broken_link(self):
        skill = GOOD_SKILL.replace("references/details.md", "references/missing.md")
        self.assertIn("broken-link", rules(lint_skill(make_skill(self.root, skill))))

    def test_evals_required_and_counted(self):
        self.assertIn("evals-missing", rules(lint_skill(make_skill(self.root, cases=None))))
        few = GOOD_CASES.split("  - id: two")[0]
        self.assertIn("evals-count", rules(lint_skill(make_skill(self.root, folder="good-skill", cases=few,
                                                                 domain="97-x"))))

    def test_description_too_long(self):
        skill = GOOD_SKILL.replace("Does a useful thing", "x" * 1100)
        self.assertIn("spec-description", rules(lint_skill(make_skill(self.root, skill))))


if __name__ == "__main__":
    unittest.main()
