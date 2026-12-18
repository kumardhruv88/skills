"""Every fixture check must FAIL on the vulnerable app and PASS on the reference solution."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"
SOLUTIONS = Path(__file__).resolve().parent / "fixture_solutions"
NAMES = sorted(p.name for p in FIXTURES.glob("vuln-*") if (p / "check.py").is_file())


def run_check(name, app_dir):
    return subprocess.run([sys.executable, str(FIXTURES / name / "check.py"), str(app_dir)],
                          capture_output=True, text=True, timeout=60)


class FixtureTests(unittest.TestCase):
    def test_fixtures_exist(self):
        self.assertGreaterEqual(len(NAMES), 5, NAMES)

    def test_every_fixture_has_a_solution(self):
        for name in NAMES:
            self.assertTrue((SOLUTIONS / name).is_dir(), f"missing solution for {name}")

    def test_vulnerable_apps_fail(self):
        for name in NAMES:
            with self.subTest(name=name):
                r = run_check(name, FIXTURES / name)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("FAIL", r.stdout)

    def test_solutions_pass(self):
        for name in NAMES:
            with self.subTest(name=name):
                r = run_check(name, SOLUTIONS / name)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
