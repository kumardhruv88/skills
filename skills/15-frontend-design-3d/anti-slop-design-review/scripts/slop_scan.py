#!/usr/bin/env python3
"""Measure the "generic AI-generated UI" signals in HTML/CSS/JSX/TSX source. Evidence, not taste.

Usage:
    python slop_scan.py src/ [more paths] [--json] [--max-score 20] [--allow purple-gradient,centred]

Each signal is a count taken from the source with file:line evidence and a threshold. A signal "fires" when
its count passes the threshold; the score is the sum of the weights of fired signals (capped at 100).
Signals that the design brief deliberately calls for can be excused with --allow (they are still reported).
The scan cannot judge hierarchy, real content or whether icons mean anything: the review checklist in
SKILL.md covers those by hand.

Exit codes: 0 = score <= --max-score, 1 = score above it, 2 = usage/input error.
Python 3.10+, standard library only, no network. Regexes are bounded so minified files scan in linear time.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

EXTS = {".html", ".htm", ".css", ".scss", ".jsx", ".tsx", ".js", ".ts", ".vue", ".svelte", ".astro"}
SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", "out", "coverage", "vendor", "__pycache__"}
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 5000
EVIDENCE_PER_SIGNAL = 5

# id: (weight, threshold, description). A signal fires when count > threshold.
SIGNALS = {
    "purple-gradient": (15, 0, "gradients built from purple/violet/indigo hues (the default 'AI' hero)"),
    "gradients": (5, 3, "gradient backgrounds in total"),
    "lorem-ipsum": (15, 0, "lorem ipsum placeholder text"),
    "placeholder-images": (10, 0, "placeholder image services or files named placeholder"),
    "emoji-headings-lists": (10, 1, "emoji used in headings or list items (emoji as icons/bullets)"),
    "cliche-copy": (10, 2, "stock marketing phrases"),
    "font-families": (10, 3, "distinct font families (design-direction: max 2, plus a mono)"),
    "font-weights": (5, 4, "distinct font weights"),
    "colors": (5, 12, "distinct hard-coded colours outside custom-property definitions"),
    "radii": (5, 4, "distinct border-radius values"),
    "shadows": (5, 3, "distinct box-shadow values"),
    "uniform-cards": (10, 5, "elements styled as rounded-2xl/3xl + large shadow cards"),
    "centred-text": (5, 8, "centred text declarations/classes"),
    "off-grid-spacing": (5, 2, "spacing values off the 4px grid (margin/padding/gap, Tailwind arbitrary)"),
}

PURPLE_WORDS = ("purple", "violet", "indigo", "fuchsia")
CLICHES = [
    r"unlock (?:your|the) (?:full )?potential", r"take (?:your|it) [\w-]{1,20}(?: [\w-]{1,20}){0,2} to the next level",
    r"revolutioni[sz]e (?:the way|how)", r"seamless(?:ly)? integrat\w{0,6}", r"supercharge your",
    r"elevate your", r"empower(?:s|ing)? (?:you|your|teams)", r"cutting[- ]edge", r"game[- ]chang(?:er|ing)",
    r"next[- ]generation", r"all[- ]in[- ]one (?:platform|solution)", r"harness the power",
    r"in today'?s fast[- ]paced", r"best[- ]in[- ]class", r"world[- ]class", r"streamline your",
    r"transform (?:your|the way)", r"effortless(?:ly)?", r"built for the future", r"(?:your|the) ultimate \w{1,20}",
]
CLICHE_RE = re.compile(r"\b(?:" + "|".join(CLICHES) + r")\b", re.I)
LOREM_RE = re.compile(r"\blorem ipsum(?:\s{1,3}dolor sit amet)?\b|\bdolor sit amet\b", re.I)
PLACEHOLDER_RE = re.compile(
    r"(?:via\.placeholder\.com|placehold\.co|placehold\.it|placekitten\.com|picsum\.photos|dummyimage\.com|"
    r"source\.unsplash\.com/random|loremflickr\.com|[\w/.-]{0,100}placeholder[\w-]{0,40}\.(?:png|jpe?g|svg|webp|gif))",
    re.I)
EMOJI = "[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\u2B06\u2B07\u2934\u2935\u3030\u303D]"
HEADING_LI_RE = re.compile(r"<(h[1-6]|li)\b[^>]{0,500}>([^<]{0,300})", re.I)
EMOJI_RE = re.compile(EMOJI)
CUSTOM_PROP_RE = re.compile(r"--[\w-]{1,80}\s*:\s*[^;{}]{0,400}")
FONT_FAMILY_RE = re.compile(r"(?:font-family|fontFamily)\s*:\s*([^;{}\n]{1,300})", re.I)
FONT_WEIGHT_RE = re.compile(r"(?:font-weight|fontWeight)\s*:\s*['\"]?(\d{3}|bold|bolder|lighter|normal)\b", re.I)
TW_WEIGHT_RE = re.compile(r"(?<![\w-])font-(thin|extralight|light|normal|medium|semibold|bold|extrabold|black)(?![\w-])")
TW_WEIGHT = {"thin": "100", "extralight": "200", "light": "300", "normal": "400", "medium": "500",
             "semibold": "600", "bold": "700", "extrabold": "800", "black": "900"}
RADIUS_RE = re.compile(r"(?:border-radius|borderRadius)\s*:\s*([^;{}\n,]{1,100})", re.I)
TW_RADIUS_RE = re.compile(r"(?<![\w-])rounded(?:-(?:none|xs|sm|md|lg|xl|2xl|3xl|4xl|full|\[[^\]\s]{1,30}\]))?(?![\w-])")
SHADOW_RE = re.compile(r"(?:box-shadow|boxShadow)\s*:\s*([^;{}\n]{1,300})", re.I)
TW_SHADOW_RE = re.compile(r"(?<![\w-])shadow(?:-(?:xs|sm|md|lg|xl|2xl|inner|none))?(?![\w-])")
HEX_RE = re.compile(r"(?<![\w&#/.-])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])")
FUNC_COLOR_RE = re.compile(r"\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb)\(\s*[^()]{1,80}\)", re.I)
TW_PALETTE = ("slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|"
              "violet|purple|fuchsia|pink|rose")
TW_COLOR_RE = re.compile(r"(?<![\w-])(?:bg|text|border|from|via|to|ring|fill|stroke|outline|decoration|divide|"
                         r"accent|caret|placeholder)-(" + TW_PALETTE + r")-(50|[1-9]00|950)(?![\w-])")
GRADIENT_CSS_RE = re.compile(r"(?:linear|radial|conic)-gradient\(([^;{}]{0,400})", re.I)
CLASS_ATTR_RE = re.compile(r"\bclass(?:Name)?\s*=\s*(?:\{\s*)?[\"'`]([^\"'`]{0,2000})[\"'`]")
TW_GRADIENT_RE = re.compile(r"(?<![\w-])bg-(?:gradient-to|linear-to|radial|conic)(?:-[\w\[\]-]{1,30})?(?![\w-])")
TW_PURPLE_STOP_RE = re.compile(r"(?<![\w-])(?:from|via|to)-(?:purple|violet|indigo|fuchsia)-\d{2,3}(?![\w-])")
CENTER_RE = re.compile(r"text-align\s*:\s*center|textAlign\s*:\s*['\"]center", re.I)
TW_CENTER_RE = re.compile(r"(?<![\w-])text-center(?![\w-])")
APPLY_RE = re.compile(r"@apply\s+([^;{}]{1,1000})")
SPACING_RE = re.compile(r"(?<![\w-])(?:margin|padding|gap|row-gap|column-gap)(?:-(?:top|right|bottom|left|inline|block)"
                        r"(?:-(?:start|end))?)?\s*:\s*([^;{}\n]{1,80})", re.I)
TW_ARBITRARY_SPACE_RE = re.compile(r"(?<![\w-])-?(?:p|px|py|pt|pr|pb|pl|m|mx|my|mt|mr|mb|ml|gap|gap-x|gap-y|space-x|"
                                   r"space-y)-\[(\d{1,4}(?:\.\d{1,3})?)px\]")
PX_RE = re.compile(r"(-?\d{1,4}(?:\.\d{1,3})?)px")
GENERIC_FONTS = {"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy", "ui-sans-serif",
                 "ui-serif", "ui-monospace", "ui-rounded", "-apple-system", "blinkmacsystemfont", "inherit",
                 "initial", "unset", "emoji", "math"}


class InputError(ValueError):
    pass


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def oklch_of_hex(h: str) -> tuple[float, float, float] | None:
    """OKLCH (Ottosson 2020) of a #rgb/#rrggbb literal; None if not parseable."""
    v = h.lstrip("#").lower()
    if len(v) in (3, 4):
        v = "".join(ch * 2 for ch in v)
    if len(v) not in (6, 8):
        return None
    r, g, b = (_lin(int(v[i:i + 2], 16) / 255) for i in (0, 2, 4))
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (x ** (1 / 3) for x in (l, m, s))
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def is_purple_hex(h: str) -> bool:
    lch = oklch_of_hex(h)
    return bool(lch and lch[1] >= 0.08 and 270 <= lch[2] <= 330)


def iter_files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        path = Path(p)
        if path.is_file():
            out.append(path)
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for f in sorted(files):
                    if Path(f).suffix.lower() in EXTS:
                        out.append(Path(root) / f)
        else:
            raise InputError(f"{p}: no such file or directory")
        if len(out) > MAX_FILES:
            raise InputError(f"more than {MAX_FILES} files; scan a narrower path")
    return out


class Scan:
    def __init__(self) -> None:
        self.evidence: dict[str, list[str]] = {k: [] for k in SIGNALS}
        self.counts: Counter = Counter()
        self.values: dict[str, set] = {"font-families": set(), "font-weights": set(), "colors": set(),
                                       "radii": set(), "shadows": set()}
        self.skipped: list[str] = []
        self.files = 0

    def hit(self, sig: str, where: str, detail: str, n: int = 1) -> None:
        self.counts[sig] += n
        if len(self.evidence[sig]) < EVIDENCE_PER_SIGNAL:
            self.evidence[sig].append(f"{where}: {detail[:80]}")

    def distinct(self, sig: str, value: str, where: str) -> None:
        value = re.sub(r"\s+", " ", value.strip().strip("'\"").lower())
        if not value or value in self.values[sig]:
            return
        self.values[sig].add(value)
        if len(self.evidence[sig]) < EVIDENCE_PER_SIGNAL:
            self.evidence[sig].append(f"{where}: {value[:80]}")

    def scan_file(self, path: Path) -> None:
        try:
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                self.skipped.append(f"{path} (larger than {MAX_FILE_BYTES} bytes)")
                return
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise InputError(f"{path}: {e.strerror or e}") from None
        self.files += 1
        nl = [i for i, ch in enumerate(text) if ch == "\n"]

        def at(pos: int) -> str:
            return f"{path.as_posix()}:{bisect.bisect_left(nl, pos) + 1}"

        # Token definitions (--x: value) are the design system, not stray values: blank them out (same
        # length, so line numbers stay right) before counting colours, radii and shadows.
        body = CUSTOM_PROP_RE.sub(lambda m: " " * len(m.group(0)), text)

        for m in LOREM_RE.finditer(text):
            self.hit("lorem-ipsum", at(m.start()), m.group(0))
        for m in PLACEHOLDER_RE.finditer(text):
            self.hit("placeholder-images", at(m.start()), m.group(0))
        for m in CLICHE_RE.finditer(text):
            self.hit("cliche-copy", at(m.start()), m.group(0))
        for m in HEADING_LI_RE.finditer(text):
            if EMOJI_RE.search(m.group(2)):
                self.hit("emoji-headings-lists", at(m.start()), f"<{m.group(1)}> {m.group(2).strip()}")
        for m in FONT_FAMILY_RE.finditer(text):
            first = m.group(1).split(",")[0].strip().strip("'\"` ").lower()
            if first and not first.startswith("var(") and first not in GENERIC_FONTS:
                self.distinct("font-families", first, at(m.start()))
        for m in FONT_WEIGHT_RE.finditer(text):
            w = {"normal": "400", "bold": "700"}.get(m.group(1).lower(), m.group(1).lower())
            self.distinct("font-weights", w, at(m.start()))
        for m in RADIUS_RE.finditer(body):
            self.distinct("radii", m.group(1), at(m.start()))
        for m in SHADOW_RE.finditer(body):
            self.distinct("shadows", m.group(1), at(m.start()))
        for m in HEX_RE.finditer(body):
            pre = body[max(0, m.start() - 8):m.start()].lower()
            if "href=" in pre or "url(" in pre or "to=" in pre:
                continue
            v = m.group(0).lower()
            if len(v) in (4, 5):
                v = "#" + "".join(c * 2 for c in v[1:])
            self.distinct("colors", v, at(m.start()))
        for m in FUNC_COLOR_RE.finditer(body):
            if "var(" not in m.group(0):
                self.distinct("colors", m.group(0), at(m.start()))

        for m in GRADIENT_CSS_RE.finditer(text):
            self.hit("gradients", at(m.start()), m.group(0))
            args = m.group(1).lower()
            if any(w in args for w in PURPLE_WORDS) or any(is_purple_hex(h) for h in HEX_RE.findall(args)):
                self.hit("purple-gradient", at(m.start()), m.group(0))
        # Tailwind utilities are only read from class/className attributes and @apply, never from prose.
        classes = [(m.start(), m.group(1)) for m in CLASS_ATTR_RE.finditer(text)]
        classes += [(m.start(), m.group(1)) for m in APPLY_RE.finditer(text)]
        for pos, cls in classes:
            where = at(pos)
            for m in TW_WEIGHT_RE.finditer(cls):
                self.distinct("font-weights", TW_WEIGHT[m.group(1)], where)
            for m in TW_RADIUS_RE.finditer(cls):
                self.distinct("radii", m.group(0), where)
            for m in TW_SHADOW_RE.finditer(cls):
                self.distinct("shadows", m.group(0), where)
            for m in TW_COLOR_RE.finditer(cls):
                self.distinct("colors", f"tw:{m.group(1)}-{m.group(2)}", where)
            for m in TW_CENTER_RE.finditer(cls):
                self.hit("centred-text", where, m.group(0))
            for m in TW_ARBITRARY_SPACE_RE.finditer(cls):
                if float(m.group(1)) % 4:
                    self.hit("off-grid-spacing", where, m.group(0))
            if TW_GRADIENT_RE.search(cls):
                self.hit("gradients", where, cls)
                if TW_PURPLE_STOP_RE.search(cls):
                    self.hit("purple-gradient", where, cls)
            if re.search(r"(?<![\w-])rounded-(?:2xl|3xl)(?![\w-])", cls) and \
                    re.search(r"(?<![\w-])shadow-(?:lg|xl|2xl)(?![\w-])", cls):
                self.hit("uniform-cards", where, cls)
        for m in CENTER_RE.finditer(text):
            self.hit("centred-text", at(m.start()), m.group(0))
        for m in SPACING_RE.finditer(body):
            for px in PX_RE.findall(m.group(1)):
                v = float(px)
                if v and abs(v) % 4 and abs(v) > 2:  # 1-2px hairlines are fine
                    self.hit("off-grid-spacing", at(m.start()), m.group(0))
                    break

    def report(self, max_score: int, allow: set[str]) -> dict:
        for k, vals in self.values.items():
            self.counts[k] = len(vals)
        signals, score = [], 0
        for sig, (weight, threshold, desc) in SIGNALS.items():
            n = self.counts.get(sig, 0)
            fired = n > threshold
            allowed = fired and sig in allow
            if fired and not allowed:
                score += weight
            signals.append({"id": sig, "count": n, "threshold": threshold, "weight": weight, "fired": fired,
                            "allowed": allowed, "description": desc, "evidence": self.evidence[sig]})
        score = min(score, 100)
        return {"files": self.files, "skipped": self.skipped, "score": score, "max_score": max_score,
                "pass": score <= max_score, "signals": signals}


def render(r: dict) -> str:
    lines = [f"slop_scan: {r['files']} file(s), score {r['score']}/100 (fails above {r['max_score']})"]
    for s in sorted(r["signals"], key=lambda s: (not s["fired"], -s["weight"])):
        tag = "ALLOW" if s["allowed"] else ("FLAG " if s["fired"] else " ok  ")
        lines.append(f"[{tag}] {s['id']:<22} {s['count']:>4} (fires above {s['threshold']}, weight {s['weight']}): "
                     f"{s['description']}")
        if s["fired"]:
            lines += [f"          {e}" for e in s["evidence"]]
    for sk in r["skipped"]:
        lines.append(f"skipped: {sk}")
    lines.append("PASS" if r["pass"] else "FAIL: fix the flagged signals, or justify them in the brief and --allow them")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Scan UI source for measurable 'generic AI look' signals.")
    ap.add_argument("paths", nargs="+", help="files or directories (.html .css .scss .jsx .tsx .js .ts .vue .svelte .astro)")
    ap.add_argument("--max-score", type=int, default=20, help="fail when the score is above this (0-100)")
    ap.add_argument("--allow", default="", help="comma-separated signal ids the design brief deliberately calls for")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if not 0 <= a.max_score <= 100:
            raise InputError("--max-score must be between 0 and 100")
        allow = {x.strip() for x in a.allow.split(",") if x.strip()}
        unknown = allow - set(SIGNALS)
        if unknown:
            raise InputError(f"unknown signal id(s) in --allow: {sorted(unknown)}; known: {', '.join(SIGNALS)}")
        files = iter_files(a.paths)
        if not files:
            raise InputError("no .html/.css/.jsx/.tsx (etc.) files found")
        scan = Scan()
        for f in files:
            scan.scan_file(f)
        r = scan.report(a.max_score, allow)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles (cp1252) cannot print emoji evidence
        sys.stdout.reconfigure(errors="backslashreplace")
    print(json.dumps(r, indent=2) if a.json else render(r))
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
