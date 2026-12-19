"""Tests for tools/skillctl/site.py (docs site generator and its Markdown renderer)."""

from __future__ import annotations

import html.parser
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("skillctl_site", REPO / "tools/skillctl/site.py")
site = importlib.util.module_from_spec(spec)
sys.modules["skillctl_site"] = site
spec.loader.exec_module(site)


def md(text: str, resolve=None) -> str:
    return site.Renderer(resolve).render(text)


class RendererTests(unittest.TestCase):
    def test_raw_html_is_escaped(self):
        out = md("Hello <script>alert(1)</script> <img src=x onerror=alert(1)>")
        self.assertNotIn("<script", out)
        self.assertNotIn("<img", out)
        self.assertIn("&lt;script&gt;", out)

    def test_dangerous_links_are_dropped(self):
        for url in ("javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "//evil.example/x",
                    "vbscript:x", "\\\\evil\\x"):
            out = md(f"[click]({url})")
            self.assertNotIn("href", out, url)
            self.assertIn("click", out)

    def test_safe_links_and_relative_resolution(self):
        out = md("[a](https://example.com/x) [b](references/x.md#part)", lambda u: "RESOLVED/" + u)
        self.assertIn('href="https://example.com/x" rel="noopener noreferrer"', out)
        self.assertIn('href="RESOLVED/references/x.md#part"', out)

    def test_attribute_breakout_is_escaped(self):
        out = md('[x](https://e.com/"onmouseover="alert(1))')
        self.assertNotIn('"onmouseover="', out)

    def test_images_render_as_links(self):
        out = md("![diagram](https://example.com/a.png)")
        self.assertNotIn("<img", out)
        self.assertIn("image: diagram", out)

    def test_emphasis_around_code(self):
        out = md("**Validate `Origin` on every request.** and *soft* and snake_case_name")
        self.assertIn("<strong>Validate <code>Origin</code> on every request.</strong>", out)
        self.assertIn("<em>soft</em>", out)
        self.assertIn("snake_case_name", out)

    def test_code_span_contents_are_literal(self):
        out = md("Use `**not bold** <b>` and ``a ` tick``")
        self.assertIn("<code>**not bold** &lt;b&gt;</code>", out)
        self.assertIn("<code>a ` tick</code>", out)

    def test_autolink_trailing_punctuation(self):
        out = md("See https://example.com/docs. Then go.")
        self.assertIn('href="https://example.com/docs"', out)
        self.assertIn("</a>. Then", out)

    def test_nested_list_with_fenced_code(self):
        text = "1. Install:\n   ```bash\n   pip install x\n   ```\n2. Run it\n   - sub item\n   - another\n"
        out = md(text)
        # tight list (no blank lines): CommonMark leaves the item's paragraph unwrapped
        self.assertIn("<ol><li>Install:<pre><code class=\"language-bash\">pip install x</code></pre></li>", out)
        loose = md("- First para\n\n  Second para\n- Next\n")
        self.assertIn("<li><p>First para</p><p>Second para</p></li>", loose)
        self.assertIn("<li>Run it<ul><li>sub item</li><li>another</li></ul></li></ol>", out)

    def test_ordered_list_start(self):
        self.assertIn('<ol start="3">', md("3. three\n4. four\n"))

    def test_table_with_pipes_in_code_and_escaped(self):
        out = md("| A | B |\n|:--|--:|\n| `a|b` | c \\| d |\n")
        self.assertIn("<code>a|b</code>", out)
        self.assertIn("c | d", out)
        self.assertIn('class="a-right"', out)

    def test_heading_ids_are_unique(self):
        out = md("## Usage\n\n## Usage\n")
        self.assertIn('id="usage"', out)
        self.assertIn('id="usage-1"', out)

    def test_rule_and_paragraphs(self):
        out = md("one\ntwo\n\n---\n\nthree")
        self.assertEqual(out, "<p>one two</p>\n<hr>\n<p>three</p>")


class SummaryTests(unittest.TestCase):
    def test_summary_cuts_at_use_when(self):
        self.assertEqual(site.summary("Does X well. Use when Y."), "Does X well.")
        long = "word " * 80
        self.assertTrue(site.summary(long).endswith("…"))
        self.assertLessEqual(len(site.summary(long)), 191)


class TagChecker(html.parser.HTMLParser):
    VOID = {"meta", "link", "br", "hr", "img", "input"}

    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.refs = [], [], []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k.startswith("on") or k == "style":
                self.errors.append(f"inline {k}")
            if k in ("href", "src"):
                self.refs.append(v or "")
        if tag == "script" and not dict(attrs).get("src"):
            self.errors.append("inline script")
        if tag == "style":
            self.errors.append("inline style element")
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unbalanced </{tag}>")
        else:
            self.stack.pop()


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        with redirect_stdout(io.StringIO()):
            cls.rc = site.main(["--out", str(cls.out)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_one_page_per_skill(self):
        self.assertEqual(self.rc, 0)
        count = json.loads((REPO / "registry/index.json").read_text(encoding="utf-8"))["count"]
        self.assertEqual(len(list((self.out / "skills").glob("*/index.html"))), count)
        for f in ("index.html", ".nojekyll", "assets/site.css", "assets/site.js", "assets/favicon.svg"):
            self.assertTrue((self.out / f).is_file(), f)

    def test_pages_are_balanced_csp_clean_and_links_resolve(self):
        problems = []
        for page in self.out.rglob("*.html"):
            text = page.read_text(encoding="utf-8")
            if "Content-Security-Policy" not in text:
                problems.append(f"{page}: no CSP")
            chk = TagChecker()
            chk.feed(text)
            if chk.stack:
                problems.append(f"{page}: unclosed {chk.stack[-3:]}")
            problems += [f"{page}: {e}" for e in chk.errors]
            for ref in chk.refs:
                if re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I):
                    if not ref.startswith(("https:", "http:", "mailto:")):
                        problems.append(f"{page}: unexpected scheme {ref}")
                    continue
                if ref.startswith("#"):
                    continue
                target = (page.parent / urllib.parse.unquote(ref.split("#")[0])).resolve()
                if not target.exists():
                    problems.append(f"{page}: broken {ref}")
        self.assertEqual(problems, [])

    def test_no_raw_markdown_left_in_prose(self):
        leftovers = []
        for page in (self.out / "skills").glob("*/index.html"):
            text = page.read_text(encoding="utf-8")
            art = text[text.find("<article"):text.find("</article>")]
            art = re.sub(r"<pre>.*?</pre>|<code>.*?</code>", "", art, flags=re.S)
            visible = re.sub(r"<[^>]+>", "", art)
            for pat in ("```", "**", "](", "\x00"):
                if pat in visible:
                    leftovers.append(f"{page.parent.name}: {pat!r}")
        self.assertEqual(leftovers, [])

    def test_skill_page_content(self):
        text = (self.out / "skills/prompt-injection-defense/index.html").read_text(encoding="utf-8")
        self.assertIn("npx github:kumardhruv88/skills --agent claude --skill prompt-injection-defense", text)
        self.assertIn("/plugin install aiforge-ai-security --marketplace kumardhruv88/skills", text)
        self.assertIn("LLM01", text)
        index = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="skills/prompt-injection-defense/index.html"', index)


if __name__ == "__main__":
    unittest.main()
