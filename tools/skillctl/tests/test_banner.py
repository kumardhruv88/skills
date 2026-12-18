import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import banner  # noqa: E402


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


class BannerTests(unittest.TestCase):
    def test_silent_when_not_a_tty(self):
        out = io.StringIO()
        banner.show(out)
        self.assertEqual(out.getvalue(), "")

    def test_prints_on_tty_and_respects_no_color(self):
        out = FakeTTY()
        old = dict(os.environ)
        try:
            os.environ["NO_COLOR"] = "1"
            os.environ.pop("AIFORGE_NO_BANNER", None)
            banner.show(out)
        finally:
            os.environ.clear()
            os.environ.update(old)
        text = out.getvalue()
        self.assertIn("AI engineering skills", text)
        self.assertNotIn("\033[", text)

    def test_opt_out_env(self):
        out = FakeTTY()
        import os
        os.environ["AIFORGE_NO_BANNER"] = "1"
        try:
            banner.show(out)
        finally:
            del os.environ["AIFORGE_NO_BANNER"]
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
