#!/usr/bin/env python3
"""skillctl site: build the AIFORGE docs site (static HTML, standard library only).

Output: an index page with search and domain filters, and one page per skill rendered from its SKILL.md.
Every link is relative, so the site works under any path (e.g. https://<user>.github.io/skills/) and from
disk. Pages load only same-origin CSS and JS under a strict Content-Security-Policy; skill text is
HTML-escaped and links are restricted to http(s), mailto and relative targets.

Usage:
    python tools/skillctl/site.py                # write _site/
    python tools/skillctl/site.py --out public   # another folder
Deployed by .github/workflows/pages.yml (GitHub Pages, source "GitHub Actions").
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO_ROOT, FrontmatterError, find_skill_dirs, load_skill  # noqa: E402

REPO_URL = "https://github.com/kumardhruv88/skills"
BLOB = f"{REPO_URL}/blob/main/"
TREE = f"{REPO_URL}/tree/main/"
DOMAINS = {
    "00-meta": "Skill engineering", "01-data-analytics": "Data analytics & dashboards",
    "02-ml-engineering": "ML engineering", "03-deep-learning": "Deep learning",
    "04-llm-from-scratch": "LLMs from scratch", "05-llm-post-training": "LLM post-training",
    "06-gpu-distributed": "GPU & distributed", "07-inference-serving": "Inference & serving",
    "08-rag": "RAG", "09-evals": "Evals", "10-llmops-gateways": "LLMOps & gateways",
    "11-ai-security": "AI security", "12-agents-mcp": "Agents & MCP", "13-voice-agents": "Voice agents",
    "14-ai-platform": "AI platform infra", "15-frontend-design-3d": "Frontend, design & 3D",
}
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; form-action 'none'")
SAFE_SCHEME = re.compile(r"^(https?:|mailto:)", re.I)
ANY_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)

# --------------------------------------------------------------------------------------------- markdown


def slugify(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "section"


class Renderer:
    """A small, safe CommonMark subset: headings, paragraphs, nested lists, fenced code (also inside list
    items), pipe tables, rules, code spans, links, autolinks, bold and italics. Raw HTML is escaped."""

    def __init__(self, resolve_link=None):
        self.resolve_link = resolve_link or (lambda url: url)
        self.ids: Dict[str, int] = {}

    LINK = re.compile(r'(!?)\[([^\]\n]*)\]\(\s*(<[^>\n]*>|[^)\s]+)(?:\s+"[^"\n]*")?\s*\)')

    # ---- inline
    def _url(self, url: str) -> Optional[str]:
        url = url.strip()
        if url.startswith("<") and url.endswith(">"):
            url = url[1:-1]
        if SAFE_SCHEME.match(url):
            return url
        if ANY_SCHEME.match(url) or url.startswith("//") or "\\" in url:
            return None  # javascript:, data:, protocol-relative, backslash tricks
        return self.resolve_link(url)

    def inline(self, text: str) -> str:
        """Code spans become placeholders first, so emphasis and links can wrap them."""
        holders: List[str] = []

        def hold(fragment: str) -> str:
            holders.append(fragment)
            return f"\x00{len(holders) - 1}\x00"

        out: List[str] = []
        parts = re.split(r"(`+)", text.replace("\x00", ""))
        i = 0
        while i < len(parts):
            tok = parts[i]
            if tok.startswith("`"):
                # find the closing run of the same length
                j = next((k for k in range(i + 2, len(parts), 2) if parts[k] == tok), None)
                if j is not None:
                    code = "".join(parts[i + 1:j])
                    if code.startswith(" ") and code.endswith(" ") and code.strip():
                        code = code[1:-1]
                    out.append(hold(f"<code>{html.escape(code)}</code>"))
                    i = j + 1
                    continue
            out.append(tok)
            i += 1
        rendered = self._inline_text("".join(out), hold)
        for _ in range(4):  # placeholders nest at most twice (a link label holding a code span)
            if "\x00" not in rendered:
                break
            rendered = re.sub(r"\x00(\d+)\x00", lambda m: holders[int(m.group(1))], rendered)
        return rendered

    def _inline_text(self, raw: str, hold) -> str:
        def link(m: re.Match) -> str:
            is_img, label, url = m.group(1), m.group(2), m.group(3)
            label_html = self._emph(html.escape(label))
            if is_img:
                label_html = "image: " + (label_html or "untitled")
            target = self._url(url)
            if target is None:
                return hold(label_html)
            ext = ' rel="noopener noreferrer"' if SAFE_SCHEME.match(target) else ""
            return hold(f'<a href="{html.escape(target, quote=True)}"{ext}>{label_html}</a>')

        raw = self.LINK.sub(link, raw)

        def auto(m: re.Match) -> str:
            url = m.group(0)
            trail = ""
            while url and url[-1] in ".,;:!?'\"":
                trail = url[-1] + trail
                url = url[:-1]
            return hold(f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer">'
                        f"{html.escape(url)}</a>") + trail

        raw = re.sub(r"https?://[^\s<>()\[\]`]+", auto, raw)
        return self._emph(html.escape(raw, quote=False))

    @staticmethod
    def _emph(s: str) -> str:
        s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])", r"<em>\1</em>", s)
        s = re.sub(r"(?<![\w])_(?=[^\s_])([^_]+?)(?<=[^\s_])_(?![\w])", r"<em>\1</em>", s)
        return s

    # ---- blocks
    LIST = re.compile(r"^( *)([-*+]|\d{1,9}[.)])( +)(.*)$")
    FENCE = re.compile(r"^( *)(`{3,}|~{3,})(.*)$")
    HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
    RULE = re.compile(r"^ {0,3}([-*_])( *\1){2,} *$")
    TSEP = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")

    def render(self, text: str) -> str:
        return "\n".join(self._blocks(text.replace("\r\n", "\n").replace("\t", "    ").split("\n")))

    def _blocks(self, lines: List[str], tight: bool = False) -> List[str]:
        out: List[str] = []
        para: List[str] = []
        para_at: List[int] = []  # indices in `out` that are bare paragraph text (wrapped at the end)

        def flush():
            if para:
                para_at.append(len(out))
                out.append(self.inline(" ".join(s.strip() for s in para)))
                para.clear()

        i = 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                flush()
                i += 1
                continue
            m = self.FENCE.match(line)
            if m and (m.group(2)[0] != "`" or "`" not in m.group(3)):
                flush()
                indent, marker, info = len(m.group(1)), m.group(2), m.group(3).strip()
                body: List[str] = []
                i += 1
                while i < len(lines):
                    close = self.FENCE.match(lines[i])
                    if close and close.group(2)[0] == marker[0] and len(close.group(2)) >= len(marker) \
                            and not close.group(3).strip():
                        i += 1
                        break
                    ln = lines[i]
                    strip = min(indent, len(ln) - len(ln.lstrip(" ")))
                    body.append(ln[strip:])
                    i += 1
                lang = re.sub(r"[^a-zA-Z0-9_+-]", "", info.split()[0]) if info else ""
                cls = f' class="language-{lang}"' if lang else ""
                out.append(f"<pre><code{cls}>{html.escape(chr(10).join(body))}</code></pre>")
                continue
            m = self.HEAD.match(line)
            if m:
                flush()
                level, content = len(m.group(1)), m.group(2)
                inner = self.inline(content)
                base = slugify(inner)
                n = self.ids.get(base, 0)
                self.ids[base] = n + 1
                hid = base if n == 0 else f"{base}-{n}"
                out.append(f'<h{level} id="{hid}"><a class="anchor" href="#{hid}" aria-hidden="true">#</a>'
                           f"{inner}</h{level}>")
                i += 1
                continue
            if self.RULE.match(line) and not para:
                out.append("<hr>")
                i += 1
                continue
            if line.lstrip().startswith("|") and i + 1 < len(lines) and self.TSEP.match(lines[i + 1]):
                flush()
                i = self._table(lines, i, out)
                continue
            if self.LIST.match(line):
                flush()
                i = self._list(lines, i, out)
                continue
            para.append(line)
            i += 1
        flush()
        # A list item whose only content is one paragraph (plus nested blocks after it) renders tight.
        wrap = not tight or len(para_at) > 1 or (para_at and para_at[0] != 0)
        if wrap:
            for k in para_at:
                out[k] = f"<p>{out[k]}</p>"
        return out

    @staticmethod
    def _cells(row: str) -> List[str]:
        row = row.strip()
        if row.startswith("|"):
            row = row[1:]
        if row.endswith("|") and not row.endswith("\\|"):
            row = row[:-1]
        cells, cur, ticks = [], [], 0
        k = 0
        while k < len(row):
            ch = row[k]
            if ch == "\\" and k + 1 < len(row) and row[k + 1] == "|":
                cur.append("|")
                k += 2
                continue
            if ch == "`":
                ticks ^= 1
            if ch == "|" and not ticks:
                cells.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
            k += 1
        cells.append("".join(cur).strip())
        return cells

    def _table(self, lines: List[str], i: int, out: List[str]) -> int:
        head = self._cells(lines[i])
        aligns = []
        for c in self._cells(lines[i + 1]):
            left, right = c.startswith(":"), c.endswith(":")
            aligns.append("center" if left and right else "right" if right else "")
        i += 2
        rows = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            rows.append(self._cells(lines[i]))
            i += 1

        def cell(tag: str, k: int, text: str) -> str:
            a = aligns[k] if k < len(aligns) else ""
            cls = f' class="a-{a}"' if a else ""
            return f"<{tag}{cls}>{self.inline(text)}</{tag}>"

        parts = ['<div class="table"><table><thead><tr>']
        parts += [cell("th", k, t) for k, t in enumerate(head)]
        parts.append("</tr></thead><tbody>")
        for r in rows:
            r = (r + [""] * len(head))[:len(head)]
            parts.append("<tr>" + "".join(cell("td", k, t) for k, t in enumerate(r)) + "</tr>")
        parts.append("</tbody></table></div>")
        out.append("".join(parts))
        return i

    def _list(self, lines: List[str], i: int, out: List[str]) -> int:
        first = self.LIST.match(lines[i])
        base = len(first.group(1))
        ordered = first.group(2)[0].isdigit()
        start = int(first.group(2)[:-1]) if ordered else 1
        items: List[List[str]] = []
        content_indent = 0
        while i < len(lines):
            line = lines[i]
            m = self.LIST.match(line)
            if m and len(m.group(1)) <= base + 1 and m.group(2)[0].isdigit() == ordered \
                    and len(m.group(1)) >= base - 1:
                content_indent = len(m.group(1)) + len(m.group(2)) + len(m.group(3))
                items.append([m.group(4)])
                i += 1
                continue
            if not line.strip():
                # blank: the list continues only if the next non-blank line is indented or another item
                j = i
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines):
                    nxt = lines[j]
                    ind = len(nxt) - len(nxt.lstrip(" "))
                    nm = self.LIST.match(nxt)
                    if ind >= min(content_indent, base + 2) and ind > base or \
                            (nm and len(nm.group(1)) <= base + 1 and nm.group(2)[0].isdigit() == ordered):
                        items[-1].extend([""] * (j - i))
                        i = j
                        continue
                break
            ind = len(line) - len(line.lstrip(" "))
            if ind > base:
                strip = min(ind, content_indent)
                items[-1].append(line[strip:])
                i += 1
                continue
            if m or self.HEAD.match(line) or self.FENCE.match(line) or line.lstrip().startswith("|"):
                break
            items[-1].append(line.strip())  # lazy continuation
            i += 1
        tag = "ol" if ordered else "ul"
        attr = f' start="{start}"' if ordered and start != 1 else ""
        body = "".join(f"<li>{''.join(self._blocks(item, tight=True))}</li>" for item in items)
        out.append(f"<{tag}{attr}>{body}</{tag}>")
        return i


# ------------------------------------------------------------------------------------------------ pages


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def summary(desc: str, limit: int = 190) -> str:
    head = re.split(r"\s+Use when\b", desc, maxsplit=1)[0].strip()
    if len(head) <= limit:
        return head
    cut = head[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def split_body(text: str) -> Tuple[str, str]:
    """Strip frontmatter, return (title from the first H1, remaining markdown)."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    m = re.search(r"^# +(.+)$", text, flags=re.M)
    if not m:
        return "", text
    return m.group(1).strip(), text[:m.start()] + text[m.end():]


def page(title: str, desc: str, root: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{root}assets/site.css">
<script src="{root}assets/site.js" defer></script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap bar">
<a class="brand" href="{root}index.html"><span class="mark" aria-hidden="true">▲</span> AIFORGE</a>
<nav aria-label="Site"><a href="{root}index.html#catalogue">Skills</a><a href="{root}index.html#install">Install</a>
<a href="{REPO_URL}" rel="noopener noreferrer">GitHub</a></nav>
</div></header>
<main id="main">
{body}
</main>
<footer class="foot"><div class="wrap">
<p>AIFORGE is free and open source under the <a href="{BLOB}LICENSE" rel="noopener noreferrer">MIT License</a>.
Built from <a href="{REPO_URL}" rel="noopener noreferrer">kumardhruv88/skills</a>.</p>
</div></footer>
</body>
</html>
"""


def copy_block(label: str, cmd: str) -> str:
    return (f'<div class="cmd"><span class="cmd-label">{esc(label)}</span><pre><code>{esc(cmd)}</code></pre>'
            f'<button type="button" class="copy" data-copy="{esc(cmd)}">Copy</button></div>')


def load_all() -> List[dict]:
    skills = []
    for d in find_skill_dirs():
        try:
            s = load_skill(d)
        except FrontmatterError:
            continue
        fm = s.frontmatter
        meta = fm.get("metadata") or {}
        skills.append({
            "name": fm.get("name", d.name), "description": " ".join(str(fm.get("description", "")).split()),
            "domain": str(meta.get("domain", d.parent.name)), "type": str(meta.get("type", "")),
            "tier": str(meta.get("tier", "")), "hardware": str(meta.get("hardware", "")),
            "tags": [t.strip() for t in str(meta.get("tags", "")).split(",") if t.strip()],
            "owasp": [t.strip() for t in (str(meta.get("owasp-llm", "")) + "," +
                                          str(meta.get("owasp-agentic", ""))).split(",") if t.strip()],
            "requires": [t.strip() for t in str(meta.get("requires", "")).split(",") if t.strip()],
            "version": str(meta.get("version", "")), "verified": str(meta.get("verified", "")),
            "compat": " ".join(str(fm.get("compatibility", "")).split()),
            "dir": d, "rel": d.relative_to(REPO_ROOT).as_posix(), "body": s.body,
        })
    return sorted(skills, key=lambda s: (s["domain"], s["name"]))


def plugin_names() -> Dict[str, str]:
    """domain folder -> Claude Code plugin name, from the generated marketplace file."""
    try:
        doc = json.loads((REPO_ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for p in doc.get("plugins", []):
        src = str(p.get("source", ""))
        m = re.match(r"^\./skills/([^/]+)/?$", src)
        if m:
            out[m.group(1)] = p["name"]
    return out


def domain_label(d: str) -> str:
    return f"{d[:2]} · {DOMAINS.get(d, d[3:].replace('-', ' ').title())}"


def skill_page(s: dict, by_name: Dict[str, dict], plugins: Dict[str, str]) -> str:
    rel_dir = s["rel"]

    def resolve(url: str) -> str:
        path, _, frag = url.partition("#")
        if not path:
            return url
        target = (s["dir"] / path).resolve()
        try:
            rp = target.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return f"{TREE}{rel_dir}/"
        if rp.endswith("/SKILL.md") and target.parent.name in by_name:
            return f"../{target.parent.name}/index.html" + (f"#{frag}" if frag else "")
        if target.is_dir() and (target / "SKILL.md").is_file() and target.name in by_name:
            return f"../{target.name}/index.html"
        kind = TREE if target.is_dir() else BLOB
        return f"{kind}{rp}" + (f"#{frag}" if frag else "")

    title, md = split_body(s["body"])
    body = Renderer(resolve).render(md)
    shield = any(t in ("security",) for t in s["tags"]) or bool(s["owasp"])
    facts = [("Domain", f'<a href="../../index.html#d-{esc(s["domain"])}">{esc(domain_label(s["domain"]))}</a>'),
             ("Type", esc(s["type"])), ("Tier", esc(s["tier"].title())), ("Hardware", esc(s["hardware"])),
             ("Version", esc(s["version"])), ("Verified", esc(s["verified"]))]
    if s["owasp"]:
        facts.append(("OWASP", " ".join(f'<span class="chip">{esc(o)}</span>' for o in s["owasp"])))
    if s["requires"]:
        facts.append(("Requires", ", ".join(
            f'<a href="../{esc(r)}/index.html">{esc(r)}</a>' if r in by_name else esc(r) for r in s["requires"])))
    dl = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts if v)
    installs = [copy_block("npx", f"npx github:kumardhruv88/skills --agent claude --skill {s['name']}")]
    if s["domain"] in plugins:
        installs.append(copy_block("Claude Code",
                                   f"/plugin install {plugins[s['domain']]} --marketplace kumardhruv88/skills"))
    installs.append(copy_block("Python", f"python tools/skillctl/install.py --agent agents --skill {s['name']}"))
    tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in s["tags"])
    compat = f'<p class="compat">{esc(s["compat"])}</p>' if s["compat"] else ""
    content = f"""<div class="wrap skill">
<nav class="crumbs" aria-label="Breadcrumb"><a href="../../index.html">Skills</a> <span aria-hidden="true">/</span>
<a href="../../index.html#d-{esc(s['domain'])}">{esc(domain_label(s['domain']))}</a></nav>
<header class="skill-head">
<p class="eyebrow">{'🛡 Security · ' if shield else ''}{esc(s['type'].title())}</p>
<h1>{esc(title or s['name'])}</h1>
<p class="lede">{esc(summary(s['description'], 400))}</p>
<p class="skill-name"><code>{esc(s['name'])}</code></p>
</header>
<div class="skill-grid">
<article class="prose">{body}</article>
<aside class="side" aria-label="Skill details">
<section><h2>Install</h2>{''.join(installs)}</section>
<section><h2>Details</h2><dl>{dl}</dl>{compat}<div class="tags">{tags}</div></section>
<section><a class="button" href="{TREE}{esc(rel_dir)}/" rel="noopener noreferrer">View source on GitHub</a></section>
</aside>
</div>
</div>"""
    return page(f"{title or s['name']} · AIFORGE", summary(s["description"]), "../../", content)


def index_page(skills: List[dict]) -> str:
    domains: Dict[str, int] = {}
    for s in skills:
        domains[s["domain"]] = domains.get(s["domain"], 0) + 1
    security = sum(1 for s in skills if s["owasp"] or "security" in s["tags"])
    chips = ['<button type="button" class="filter is-on" data-domain="" aria-pressed="true">All '
             f'<span>{len(skills)}</span></button>']
    chips += [f'<button type="button" class="filter" data-domain="{esc(d)}" aria-pressed="false">'
              f'{esc(DOMAINS.get(d, d))} <span>{n}</span></button>' for d, n in sorted(domains.items())]
    groups = []
    for d in sorted(domains):
        cards = []
        for s in (x for x in skills if x["domain"] == d):
            shield = bool(s["owasp"]) or "security" in s["tags"]
            hay = " ".join([s["name"], s["description"], " ".join(s["tags"]), " ".join(s["owasp"]), d]).lower()
            cards.append(
                f'<li class="card" data-domain="{esc(d)}" data-text="{esc(hay)}">'
                f'<a href="skills/{esc(s["name"])}/index.html"><span class="card-meta">{esc(s["type"])}'
                f'{" · 🛡" if shield else ""}</span><h3>{esc(s["name"])}</h3>'
                f'<p>{esc(summary(s["description"]))}</p></a></li>')
        groups.append(f'<section class="group" id="d-{esc(d)}" data-group="{esc(d)}">'
                      f'<h2><span class="num">{esc(d[:2])}</span> {esc(DOMAINS.get(d, d))}'
                      f' <span class="count">{domains[d]}</span></h2><ul class="cards">{"".join(cards)}</ul></section>')
    install = "".join([
        copy_block("Any agent · npx", "npx github:kumardhruv88/skills --agent claude --all"),
        copy_block("Claude Code plugin", "/plugin install aiforge --marketplace kumardhruv88/skills"),
        copy_block("skills CLI", "npx skills add kumardhruv88/skills"),
        copy_block("Clone + Python", "git clone https://github.com/kumardhruv88/skills.git\n"
                                     "python skills/tools/skillctl/install.py --agent agents --all"),
    ])
    body = f"""<section class="hero"><div class="wrap">
<p class="eyebrow">Agent Skills for AI engineering</p>
<h1>Make your coding agent <em>good</em> at AI engineering.</h1>
<p class="lede">{len(skills)} tested, free and open-source skills for RAG, evals, fine-tuning, serving, GPUs,
AI security, agents, voice and frontend. Works with Claude Code, Codex, Gemini CLI, Cursor, Copilot and
any Agent Skills-compatible agent.</p>
<ul class="stats" aria-label="At a glance">
<li><strong>{len(skills)}</strong> skills</li><li><strong>{len(domains)}</strong> domains</li>
<li><strong>{security}</strong> security skills</li><li><strong>10/10</strong> OWASP LLM &amp; Agentic</li>
<li><strong>$0</strong> required</li></ul>
<p class="actions"><a class="button primary" href="#install">Install</a>
<a class="button" href="#catalogue">Browse skills</a></p>
</div></section>
<section class="install" id="install"><div class="wrap">
<h2>Install in one command</h2>
<p>Pick your route. Every installer verifies checksums and never runs skill scripts.</p>
<div class="cmds">{install}</div>
</div></section>
<section class="catalogue" id="catalogue"><div class="wrap">
<div class="cat-head"><h2>Skill catalogue</h2>
<label class="search"><span class="sr">Search skills</span>
<input id="q" type="search" placeholder="Search: rag, oom, prompt injection, LLM01…" autocomplete="off"></label></div>
<div class="filters" role="group" aria-label="Filter by domain">{''.join(chips)}</div>
<p class="result" id="result" aria-live="polite"></p>
{''.join(groups)}
<p class="empty" id="empty" hidden>No skill matches. Try a broader word, or
<a href="{REPO_URL}/issues/new?template=skill-proposal.yml" rel="noopener noreferrer">propose one</a>.</p>
</div></section>"""
    return page("AIFORGE · AI engineering skills for coding agents",
                f"{len(skills)} tested, free and open-source Agent Skills for AI engineering.", "", body)


def build(out: Path) -> int:
    skills = load_all()
    by_name = {s["name"]: s for s in skills}
    plugins = plugin_names()
    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True)
    assets = Path(__file__).resolve().parent / "site_assets"
    for f in ("site.css", "site.js", "favicon.svg"):
        shutil.copyfile(assets / f, out / "assets" / f)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    (out / "index.html").write_text(index_page(skills), encoding="utf-8", newline="\n")
    for s in skills:
        d = out / "skills" / s["name"]
        d.mkdir(parents=True)
        (d / "index.html").write_text(skill_page(s, by_name, plugins), encoding="utf-8", newline="\n")
    return len(skills)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build the AIFORGE docs site (static HTML).")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "_site", help="output folder (default: _site/)")
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    n = build(args.out.resolve())
    if n == 0:
        print("site: no skills found", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"out": str(args.out), "skills": n}))
    else:
        print(f"wrote {args.out} ({n} skill pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
