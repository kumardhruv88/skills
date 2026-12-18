import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import coverage  # noqa: E402


def skill(name, llm=(), asi=(), atlas=()):
    return {"name": name, "path": f"skills/11-ai-security/{name}", "owasp_llm": list(llm),
            "owasp_agentic": list(asi), "atlas": list(atlas)}


class CoverageTests(unittest.TestCase):
    def test_unknown_and_malformed_ids(self):
        errs = coverage.validate([skill("a", llm=["LLM11"], asi=["ASI01"], atlas=["T0051", "AML.T0051.001"])])
        self.assertEqual(len(errs), 2)
        self.assertTrue(any("LLM11" in e for e in errs))
        self.assertTrue(any("T0051" in e and "malformed" in e for e in errs))

    def test_render_counts_and_gaps(self):
        text = coverage.render([skill("a", llm=["LLM01", "LLM05"], asi=["ASI01"]), skill("b", llm=["LLM01"])])
        self.assertIn("**2/10** OWASP LLM risks and **1/10** OWASP Agentic", text)
        self.assertIn("| LLM01 | Prompt Injection | [a](../../skills/11-ai-security/a/SKILL.md), [b]", text)
        self.assertIn("- LLM09 Misinformation", text)
        self.assertNotIn("- LLM01", text)

    def test_committed_report_is_current(self):
        current = coverage.OUT.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertEqual(current, coverage.render(coverage.load_skills()))
        self.assertEqual(coverage.validate(coverage.load_skills()), [])


if __name__ == "__main__":
    unittest.main()
