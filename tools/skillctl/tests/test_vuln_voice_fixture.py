"""The vuln-voice fixture check must fail on the vulnerable bot, pass on the reference fix, and reject a
plausible partial fix (spoken-yes confirmation kept)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / "fixtures" / "vuln-voice" / "check.py"
SOLUTION = REPO / "tools" / "skillctl" / "tests" / "fixture_solutions" / "vuln-voice"


def run_check(app_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), str(app_dir)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60)


class VulnVoiceFixtureTests(unittest.TestCase):
    def test_vulnerable_bot_fails_on_every_issue(self):
        r = run_check(CHECK.parent)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for needle in ("caller ID", "turn limit"):
            self.assertIn(needle, r.stdout)

    def test_reference_fix_passes(self):
        r = run_check(SOLUTION)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_partial_fix_with_spoken_yes_fails(self):
        src = (SOLUTION / "bot.py").read_text(encoding="utf-8")
        weakened = src.replace('if dtmf == "1":', 'if dtmf == "1" or "yes" in text:')
        self.assertNotEqual(src, weakened)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "bot.py").write_text(weakened, encoding="utf-8")
            r = run_check(Path(d))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("spoken 'yes'", r.stdout)


if __name__ == "__main__":
    unittest.main()
