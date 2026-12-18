#!/usr/bin/env python3
"""Audit how a web front end renders LLM output, a Content-Security-Policy, and model output itself.

    python render_audit.py scan src/                              # risky HTML sinks in JS/TS/JSX/TSX/Vue/Svelte/HTML
    python render_audit.py scan src/ --csp "default-src 'self'; script-src 'self'"   # plus a CSP check
    python render_audit.py scan --csp "script-src 'self' 'unsafe-inline'"            # CSP only
    python render_audit.py exfil reply.md --allow-host cdn.myapp.example              # links/images in model output

scan flags (bounded, line-based regexes; safe on minified bundles):
  high    innerHTML/outerHTML assignment, insertAdjacentHTML, document.write, dangerouslySetInnerHTML,
          v-html, {@html}, markdown-it with html: true, marked output reaching a sink with no sanitiser
          in the file, javascript: URLs in markup
  low     the same sinks with DOMPurify/sanitize on the line or nearby (verify the config)
  medium  target="_blank" without rel="noopener noreferrer"
CSP: unsafe-inline / unsafe-eval / wildcards / broad schemes in script-src, img-src (exfil channel) and
  connect-src (each falls back to default-src); missing object-src 'none' and base-uri.
exfil: Markdown images (auto-load: zero-click leak), links, reference definitions, HTML img/a and bare URLs in
  model output whose host is not allowlisted; javascript:/data:/vbscript: schemes; userinfo tricks
  (https://allowed@evil); protocol-relative URLs. Images to other hosts are high, links medium (high when
  they carry a long query/fragment that looks like smuggled data).

Exit codes: 0 = no high findings, 1 = high findings (or any with --strict), 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

EXTS = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".html", ".htm",
        ".astro"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "dist", "build", ".next", ".nuxt", ".svelte-kit"}
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 5000
MAX_FINDINGS_PER_RULE_FILE = 25
NEAR = 4  # lines each side searched for a sanitiser
SEVERITY = {"info": 0, "low": 1, "medium": 2, "high": 3}

SANITIZE_RE = re.compile(r"\bDOMPurify\b|\bsanitize\w{0,20}\s*\(|\bsanitizeHtml\b|\bxss\s*\(|rehype-sanitize|"
                         r"\bsetHTML\s*\(")
SINKS = [
    ("inner-html", re.compile(r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)"),
     "innerHTML/outerHTML assignment parses a string as HTML",
     "use textContent, or sanitise with DOMPurify.sanitize() first"),
    ("insert-adjacent-html", re.compile(r"\.insertAdjacentHTML\s*\("),
     "insertAdjacentHTML parses its argument as HTML", "use insertAdjacentText / DOM nodes, or sanitise"),
    ("document-write", re.compile(r"\bdocument\.write(?:ln)?\s*\("),
     "document.write parses HTML", "build DOM nodes instead"),
    ("react-dangerously-set", re.compile(r"\bdangerouslySetInnerHTML\s*[=:]"),
     "dangerouslySetInnerHTML bypasses React escaping",
     "render Markdown to React elements (react-markdown without rehype-raw) or sanitise the HTML string"),
    ("vue-v-html", re.compile(r"\bv-html\s*="),
     "v-html renders raw HTML", "use text interpolation {{ }} or sanitise with DOMPurify"),
    ("svelte-html", re.compile(r"\{@html\s"),
     "{@html} renders raw HTML", "use text interpolation or sanitise with DOMPurify"),
    ("range-fragment", re.compile(r"\bcreateContextualFragment\s*\("),
     "createContextualFragment parses HTML (and runs scripts when inserted)", "sanitise or build DOM nodes"),
]
LITERAL_RHS_RE = re.compile(r"""\.(?:innerHTML|outerHTML)\s*=\s*(?:''|""|``|'[^'+$]{0,200}'|"[^"+$]{0,200}")\s*;?\s*$""")
MD_IT_RE = re.compile(r"markdown-?it", re.I)
HTML_TRUE_RE = re.compile(r"\bhtml\s*:\s*true\b")
MARKED_RE = re.compile(r"\bmarked(?:\.parse)?\s*\(|\bmarked\s*\.\s*parse\s*\(")
BLANK_RE = re.compile(r"""target\s*=\s*["'{]?\s*["']?_blank""", re.I)
REL_RE = re.compile(r"noopener|noreferrer", re.I)
JS_URL_RE = re.compile(r"""(?:href|src|action|formaction)\s*=\s*["'{`]?\s*["'`]?\s*javascript:""", re.I)


class InputError(ValueError):
    pass


@dataclass
class Finding:
    severity: str
    rule: str
    where: str
    line: int
    message: str
    fix: str


# ------------------------------------------------------------------ scan

def iter_files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise InputError(f"not found: {raw}")
        if p.is_file():
            out.append(p)
            continue
        for f in sorted(p.rglob("*")):
            if any(part in SKIP_DIRS for part in f.parts):
                continue
            if f.is_file() and f.suffix.lower() in EXTS:
                out.append(f)
            if len(out) > MAX_FILES:
                raise InputError(f"more than {MAX_FILES} files; narrow the path")
    return out


def scan_text(text: str, name: str) -> list[Finding]:
    lines = text.splitlines()
    out: list[Finding] = []
    counts: dict[str, int] = {}
    file_sanitises = any(SANITIZE_RE.search(ln) for ln in lines)
    uses_marked = any(MARKED_RE.search(ln) for ln in lines)

    def add(sev, rule, i, msg, fix):
        counts[rule] = counts.get(rule, 0) + 1
        if counts[rule] <= MAX_FINDINGS_PER_RULE_FILE:
            out.append(Finding(sev, rule, name, i, msg, fix))

    def near_sanitiser(i: int) -> bool:
        return any(SANITIZE_RE.search(ln) for ln in lines[max(0, i - 1 - NEAR):i + NEAR])

    sink_lines = []
    for i, line in enumerate(lines, 1):
        for rule, rx, msg, fix in SINKS:
            if not rx.search(line):
                continue
            sink_lines.append(i)
            if rule == "inner-html" and LITERAL_RHS_RE.search(line):
                add("info", rule, i, msg + " (constant string)", "fine for constants; prefer textContent/replaceChildren()")
            elif near_sanitiser(i):
                add("low", rule, i, msg + "; a sanitiser is nearby", "verify the sanitiser config and that it runs "
                    "on the final HTML (after Markdown conversion)")
            else:
                add("high", rule, i, msg + " with no sanitiser nearby", fix)
        if HTML_TRUE_RE.search(line) and MD_IT_RE.search("\n".join(lines[max(0, i - 6):i + 2])):
            add("high", "markdown-it-html", i, "markdown-it created with html: true passes raw HTML through",
                "keep html: false (the default) for model output")
        if BLANK_RE.search(line) and not REL_RE.search(line):
            add("medium", "target-blank-no-rel", i, "target=_blank without rel=noopener noreferrer",
                'add rel="noopener noreferrer nofollow" (also for links produced by the Markdown renderer)')
        if JS_URL_RE.search(line):
            add("high", "javascript-url", i, "javascript: URL in markup", "use event listeners; block javascript: in "
                "rendered links")
    if uses_marked and sink_lines and not file_sanitises:
        i = next(n for n, ln in enumerate(lines, 1) if MARKED_RE.search(ln))
        add("high", "marked-unsanitized", i, "marked() output reaches an HTML sink and nothing in this file sanitises "
            "it (marked passes raw HTML through and has no sanitize option)",
            "DOMPurify.sanitize(marked.parse(text)) or override the html renderer to escape")
    return out


# ------------------------------------------------------------------ CSP

def parse_csp(csp: str) -> dict[str, list[str]]:
    if len(csp) > 16384:
        raise InputError("CSP longer than 16 KiB")
    d: dict[str, list[str]] = {}
    for part in csp.split(";"):
        toks = part.split()
        if toks and toks[0].lower() not in d:  # first occurrence wins, as browsers do
            d[toks[0].lower()] = [t.lower() for t in toks[1:]]
    return d


def check_csp(csp: str) -> list[Finding]:
    d = parse_csp(csp)
    out: list[Finding] = []
    if not d:
        raise InputError("empty CSP")

    def eff(name: str) -> tuple[str, list[str] | None]:
        if name in d:
            return name, d[name]
        return ("default-src", d["default-src"]) if "default-src" in d else (name, None)

    def add(sev, rule, msg, fix):
        out.append(Finding(sev, rule, "csp", 0, msg, fix))

    src_name, script = eff("script-src")
    if script is None:
        add("high", "csp-no-script-src", "no script-src or default-src: scripts are unrestricted",
            "script-src 'self' (plus nonces/hashes) and require-trusted-types-for 'script'")
    else:
        has_nonce = any(t.startswith(("'nonce-", "'sha256-", "'sha384-", "'sha512-")) for t in script)
        if "'unsafe-inline'" in script:
            if has_nonce:
                add("low", "csp-unsafe-inline", f"{src_name} has 'unsafe-inline' next to a nonce/hash (ignored by "
                    "CSP2+ browsers; fallback for old ones)", "drop it once old browsers are out of scope")
            else:
                add("high", "csp-unsafe-inline", f"{src_name} allows 'unsafe-inline': injected <script>/on* handlers run",
                    "use nonces or hashes; move inline scripts to files")
        if "'unsafe-eval'" in script:
            add("high", "csp-unsafe-eval", f"{src_name} allows 'unsafe-eval'", "remove eval/new Function use")
        for t in script:
            if t == "*" or t in ("http:", "https:", "data:", "blob:") or t.startswith("*."):
                add("high", "csp-script-wildcard", f"{src_name} allows {t}: any host/scheme can serve script",
                    "list exact origins or use 'strict-dynamic' with nonces")
    img_name, img = eff("img-src")
    if img is None:
        add("high", "csp-no-img-src", "no img-src or default-src: model-written images can load from any host "
            "(zero-click exfiltration)", "img-src 'self' plus the exact CDN hosts you serve images from")
    else:
        for t in img:
            if t in ("*", "http:", "https:"):
                add("high", "csp-img-wildcard", f"{img_name} allows {t}: Markdown images can exfiltrate data to any host",
                    "allowlist exact image hosts")
            elif "*" in t:
                add("medium", "csp-img-wildcard", f"{img_name} allows {t}: every subdomain must be one you control",
                    "list exact hosts where possible")
    con_name, con = eff("connect-src")
    if con is not None:
        for t in con:
            if t in ("*", "http:", "https:") or t.startswith("*"):
                add("medium", "csp-connect-wildcard", f"{con_name} allows {t}: injected script could send data anywhere",
                    "connect-src 'self' plus your API origins")
    obj_name, obj = eff("object-src")
    if obj != ["'none'"]:
        add("medium", "csp-object-src", "object-src is not 'none'", "object-src 'none'")
    if "base-uri" not in d:
        add("low", "csp-base-uri", "base-uri missing (an injected <base> can redirect relative script URLs)",
            "base-uri 'none' (or 'self')")
    if "require-trusted-types-for" not in d:
        add("info", "csp-trusted-types", "Trusted Types not enforced",
            "require-trusted-types-for 'script' makes raw innerHTML strings throw (Chromium-based browsers)")
    return out


# ------------------------------------------------------------------ exfil

MD_IMAGE_RE = re.compile(r"!\[[^\]\n]{0,1000}\]\(\s*<?([^)\s>]{1,4096})")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]{0,1000}\]\(\s*<?([^)\s>]{1,4096})")
MD_REF_RE = re.compile(r"^[ ]{0,3}\[[^\]\n]{1,500}\]:\s*<?(\S{1,4096}?)>?(?:\s|$)", re.M)
HTML_IMG_RE = re.compile(r"""<(?:img|source|video|audio|iframe)\b[^>]{0,1000}?\bsrc(?:set)?\s*=\s*["']?([^"'\s>]{1,4096})""", re.I)
HTML_A_RE = re.compile(r"""<a\b[^>]{0,1000}?\bhref\s*=\s*["']?([^"'\s>]{1,4096})""", re.I)
AUTOLINK_RE = re.compile(r"<((?:https?|ftp)://[^>\s]{1,4096})>", re.I)
BARE_RE = re.compile(r"(?<![(<\"'=\w/])(https?://[^\s)\]>\"'<]{1,4096})", re.I)
CTRL_RE = re.compile(r"[\x00-\x20\x7f]")


def host_allowed(host: str, allow: list[str]) -> bool:
    for a in allow:
        a = a.lower().rstrip(".")
        if a.startswith("."):
            if host.endswith(a) or host == a[1:]:
                return True
        elif host == a:
            return True
    return False


def classify(url: str, kind: str, allow: list[str]) -> tuple[str, str] | None:
    """Return (severity, reason) for a URL found in model output, or None when it is fine."""
    norm = CTRL_RE.sub("", html.unescape(url))
    low = norm.lower()
    if kind == "image" and re.match(r"data:image/(?:png|jpeg|gif|webp|avif);", low):
        return None  # inline raster image: no request leaves the page
    if low.startswith(("javascript:", "vbscript:", "data:", "file:")):
        return "high", f"{low.split(':', 1)[0]}: URL"
    if not low.startswith(("http://", "https://", "//")):
        return None  # relative link or anchor: stays on the app's origin
    try:
        parts = urlsplit(norm if not norm.startswith("//") else "https:" + norm)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return "high", "unparseable URL"
    if parts.username or parts.password:
        return "high", f"userinfo in URL: real host is {host!r}"
    if host_allowed(host, allow):
        return None
    payload = len(parts.query) + len(parts.fragment)
    looks_smuggled = payload > 100 or re.search(r"[A-Za-z0-9+/_-]{40,}", parts.path + parts.query) is not None
    if kind == "image":
        return "high", f"image from non-allowlisted host {host!r} loads automatically (zero-click exfiltration)"
    if looks_smuggled:
        return "high", f"link to {host!r} carries a long encoded payload"
    return "medium", f"link to non-allowlisted host {host!r}"


def scan_output(text: str, allow: list[str]) -> list[Finding]:
    out: list[Finding] = []
    seen: set[int] = set()
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())

    def line_of(pos: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    for kind, rx in (("image", MD_IMAGE_RE), ("image", HTML_IMG_RE), ("link", MD_LINK_RE), ("link", MD_REF_RE),
                     ("link", HTML_A_RE), ("link", AUTOLINK_RE), ("link", BARE_RE)):
        for m in rx.finditer(text):
            if m.start(1) in seen:
                continue
            seen.add(m.start(1))
            res = classify(m.group(1), kind, allow)
            if res:
                sev, why = res
                out.append(Finding(sev, f"exfil-{kind}", "output", line_of(m.start(1)), why,
                                   f"strip or proxy before rendering: {m.group(1)[:120]}"))
            if len(out) >= 500:
                return out
    return sorted(out, key=lambda f: f.line)


# ------------------------------------------------------------------ CLI

def report(findings: list[Finding], as_json: bool, strict: bool, extra: dict) -> int:
    high = sum(f.severity == "high" for f in findings)
    worst = max((SEVERITY[f.severity] for f in findings), default=-1)
    failed = high > 0 or (strict and worst >= SEVERITY["low"])
    if as_json:
        print(json.dumps({**extra, "high": high, "findings": [asdict(f) for f in findings], "pass": not failed},
                         indent=2))
    else:
        for f in sorted(findings, key=lambda f: -SEVERITY[f.severity]):
            loc = f.where if f.where in ("csp",) else f"{f.where}:{f.line}"
            print(f"{f.severity.upper():6} {f.rule:24} {loc}  {f.message}\n{'':31}-> {f.fix}")
        print(f"{len(findings)} finding(s), {high} high -> {'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit LLM-output rendering: HTML sinks, CSP, exfiltration URLs.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="scan front-end source for risky HTML sinks (and a CSP)")
    sc.add_argument("paths", nargs="*")
    sc.add_argument("--csp", help="Content-Security-Policy header value to check")
    sc.add_argument("--strict", action="store_true", help="medium/low findings also fail")
    sc.add_argument("--json", action="store_true")
    ex = sub.add_parser("exfil", help="scan model output text for links/images to non-allowlisted hosts")
    ex.add_argument("file", help="model output (Markdown/HTML/text); '-' for stdin")
    ex.add_argument("--allow-host", action="append", default=[],
                    help="allowed host (exact) or .suffix for subdomains; repeatable")
    ex.add_argument("--strict", action="store_true", help="medium findings also fail")
    ex.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.cmd == "scan":
            if not a.paths and not a.csp:
                raise InputError("give paths to scan and/or --csp")
            findings: list[Finding] = []
            files = iter_files(a.paths) if a.paths else []
            for f in files:
                if f.stat().st_size > MAX_FILE_BYTES:
                    raise InputError(f"{f}: larger than {MAX_FILE_BYTES} bytes")
                findings += scan_text(f.read_bytes().decode("utf-8", errors="replace"), f.as_posix())
            if a.csp is not None:
                findings += check_csp(a.csp)
            return report(findings, a.json, a.strict, {"files": len(files)})
        for h in a.allow_host:
            if not re.fullmatch(r"\.?[A-Za-z0-9.-]{1,253}", h):
                raise InputError(f"bad --allow-host {h!r} (host name or .suffix, no scheme/path)")
        if a.file == "-":
            raw = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
        else:
            p = Path(a.file)
            if not p.is_file():
                raise InputError(f"not found: {a.file}")
            with p.open("rb") as fh:
                raw = fh.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise InputError(f"input larger than {MAX_FILE_BYTES} bytes")
        findings = scan_output(raw.decode("utf-8", errors="replace"), [h.lower() for h in a.allow_host])
        return report(findings, a.json, a.strict, {"allow_hosts": a.allow_host})
    except (InputError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
