"""Tests for scripts shipped in the AI-security skills."""

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SEC = REPO / "skills" / "11-ai-security"


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


r2 = load("skills/11-ai-security/agent-threat-model/scripts/rule_of_two.py", "rule_of_two")


class RuleOfTwoTests(unittest.TestCase):
    def ctx(self, **tools):
        return {"name": "c", "tools": [dict(name=k, **v) for k, v in tools.items()]}

    def test_two_legs_ok(self):
        r = r2.assess(self.ctx(read_web={"untrusted_output": True}, read_db={"sensitive": True}))
        self.assertEqual(r["verdict"], "OK")

    def test_three_legs_violation(self):
        r = r2.assess(self.ctx(read_web={"untrusted_output": True}, read_db={"sensitive": True},
                               send={"external": True}))
        self.assertEqual(r["verdict"], "VIOLATION")
        self.assertEqual(r["unapproved_effects"], ["send"])

    def test_three_legs_all_approved_supervised(self):
        r = r2.assess(self.ctx(read_web={"untrusted_output": True}, read_db={"sensitive": True},
                               pay={"state_change": True, "approval": True}))
        self.assertEqual(r["verdict"], "SUPERVISED")

    def test_untrusted_inputs_list_counts(self):
        c = {"name": "c", "untrusted_inputs": ["chat"], "sensitive_data": ["crm"], "tools": [{"name": "s", "external": True}]}
        self.assertEqual(r2.assess(c)["verdict"], "VIOLATION")

    def test_cli_exit_codes_on_example(self):
        example = SEC / "agent-threat-model" / "assets" / "example-design.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(r2.main([str(example)]), 1)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ok.json"
            p.write_text(json.dumps({"contexts": [self.ctx(read={"untrusted_output": True})]}), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(r2.main([str(p)]), 0)
            p.write_text("{}", encoding="utf-8")
            self.assertEqual(r2.main([str(p)]), 2)


if __name__ == "__main__":
    unittest.main()
