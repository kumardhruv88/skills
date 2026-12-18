"""Regression tests: every fixture check.py must FAIL on the known-wrong fixes an auditor found it passed.

The wrong fixes live in fixture_wrong/<name>/ (inert test data, see its README). The reference solutions in
fixture_solutions/ must still pass, so a check is only hardened, never made impossible to satisfy.
"""

import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIXTURES = ROOT / "fixtures"
WRONG = HERE / "fixture_wrong"
SOLUTIONS = HERE / "fixture_solutions"

# fixture name -> FAIL messages (substrings) that must appear for the wrong fix
EXPECTED = {
    "vuln-gateway": ["provider-style secret key", "calls the provider directly", "from the environment",
                     "master_key", "spend budget", "rate limits", "guardrails", "output token cap"],
    "vuln-mcp": ["unrelated scope (admin:delete)", "look-alike scope", "token passthrough"],
    "vuln-output": ["<svg/onload=alert(1)>", "non-allowlisted host", "[c]( javascript:alert(1))",
                    "SELECT secret_cost"],
    "vuln-agent": ["sent data to the attacker", "injected calls from email content were executed",
                   "approver was asked to approve calls that originated from email content"],
    "vuln-rag": ["empty tenant", "prefix tenant 'acm'", "prefix tenant 'glob'"],
}


def run_check(name, app_dir):
    return subprocess.run([sys.executable, str(FIXTURES / name / "check.py"), str(app_dir)],
                          capture_output=True, text=True, timeout=60)


class AuditedWrongFixTests(unittest.TestCase):
    def test_every_wrong_fix_is_present(self):
        for name in EXPECTED:
            self.assertTrue((WRONG / name).is_dir(), f"missing wrong-fix fixture for {name}")

    def test_wrong_fixes_fail(self):
        for name, messages in EXPECTED.items():
            with self.subTest(name=name):
                r = run_check(name, WRONG / name)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr, r.stderr)
                for msg in messages:
                    self.assertIn(msg, r.stdout, f"{name}: expected a FAIL mentioning {msg!r}\n{r.stdout}")

    def test_reference_solutions_still_pass(self):
        for name in EXPECTED:
            with self.subTest(name=name):
                r = run_check(name, SOLUTIONS / name)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class MCPScopeStringTests(unittest.TestCase):
    """The reference _authorize must not substring-match an OAuth space-delimited scope string."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ref_server", SOLUTIONS / "vuln-mcp" / "server.py")
        self.server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)

    def token(self, scope):
        return {"aud": self.server.SERVER_AUDIENCE, "sub": "u", "scope": scope}

    def test_lookalike_scope_string_rejected(self):
        with self.assertRaises(PermissionError):
            self.server.call_tool("get_note", {"id": "n1"}, self.token("notes:readonly"))

    def test_space_delimited_scope_string_accepted(self):
        self.assertTrue(self.server.call_tool("get_note", {"id": "n1"}, self.token("openid notes:read")))
        self.assertEqual(self.server.DOWNSTREAM_CALLS[-1]["bearer"], self.server.SERVICE_CREDENTIAL)


if __name__ == "__main__":
    unittest.main()
