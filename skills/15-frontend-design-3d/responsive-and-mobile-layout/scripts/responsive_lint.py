#!/usr/bin/env python3
"""Static responsive/mobile lint for HTML, CSS and JSX/TSX source. Finds the problems that break phones.

Usage:
    python responsive_lint.py src/ [more paths] [--json] [--fail-on error|warning]

Rules (severity):
  viewport-missing      (error)   full HTML document without <meta name="viewport">
  viewport-zoom-blocked (error)   user-scalable=no/0 or maximum-scale < 2 (WCAG 2.2 SC 1.4.4 Resize Text)
  viewport-width        (warning) viewport meta without width=device-width
  fixed-width           (warning) width/min-width over 400px (CSS, inline style, Tailwind w-[..px])
  width-100vw           (warning) width: 100vw (includes the scrollbar: horizontal scroll on desktop)
  vh-100                (info)    100vh / h-screen: mobile browser chrome hides the bottom; prefer dvh/svh
  img-no-dimensions     (warning) <img> without width+height attributes or an aspect-ratio (layout shift)
  small-font            (warning) font-size under 12px (or 0.75rem, or Tailwind text-[..px])
  small-target          (warning) buttons/links/inputs with explicit width/height under 24px and no padding
                                  (WCAG 2.2 SC 2.5.8 Target Size (Minimum), 24x24 CSS px, has exceptions)
  desktop-first         (warning) stylesheet with max-width media queries and no min-width ones

Exit codes: 0 = nothing at/above --fail-on (default warning), 1 = findings at/above it, 2 = usage/input error.
Python 3.10+, standard library only, no network. Regexes are bounded so minified files lint in linear time.
"""

from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import sys
from pathlib import Path

EXTS = {".html", ".htm", ".css", ".scss", ".jsx", ".tsx", ".vue", ".svelte", ".astro"}
SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", "out", "coverage", "vendor", "__pycache__"}
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 5000
SEVERITY = {"info": 0, "warning": 1, "error": 2}
MAX_CONTAINER_PX = 400
MIN_FONT_PX = 12
MIN_TARGET_PX = 24
ROOT_PX = 16

META_RE = re.compile(r"<meta\b[^>]{0,500}>", re.I)
VIEWPORT_NAME_RE = re.compile(r"name\s*=\s*[\"']?viewport\b", re.I)
CONTENT_RE = re.compile(r"content\s*=\s*[\"']([^\"']{0,300})[\"']", re.I)
DOC_RE = re.compile(r"<html\b|<head\b|<!doctype html", re.I)
WIDTH_DECL_RE = re.compile(r"(?<![\w-])(min-width|width|minWidth)\s*:\s*['\"]?(\d{1,5}(?:\.\d{1,3})?)px", re.I)
TW_WIDTH_RE = re.compile(r"(?<![\w-])(?:min-)?w-\[(\d{1,5})px\]")
VW_RE = re.compile(r"(?<![\w-])(?:width|min-width)\s*:\s*100vw", re.I)
VH_RE = re.compile(r"(?<![\w.-])100vh\b|(?<![\w-])(?:min-)?h-screen(?![\w-])", re.I)
DVH_NEAR_RE = re.compile(r"\d(?:dvh|svh|lvh)\b")
IMG_RE = re.compile(r"<img\b([^>]{0,2000})>", re.I)
FONT_SIZE_RE = re.compile(r"(?:font-size|fontSize)\s*:\s*['\"]?(\d{1,3}(?:\.\d{1,3})?)(px|rem)\b", re.I)
TW_FONT_RE = re.compile(r"(?<![\w-])text-\[(\d{1,3}(?:\.\d{1,3})?)(px|rem)\]")
RULE_RE = re.compile(r"([^{};]{1,300})\{([^{}]{0,3000})\}")
TARGET_SEL_RE = re.compile(r"(?:^|[\s,>+~(])(?:button|a|input|select|summary|label)(?=$|[\s.:#\[,>+~)])|"
                           r"\[role=[\"']?(?:button|link|checkbox|switch|tab)|"
                           r"\.[\w-]{0,40}(?:btn|button|icon|close|toggle|chip|tap|link)[\w-]{0,40}", re.I)
SIZE_DECL_RE = re.compile(r"(?<![\w-])(width|height|min-width|min-height)\s*:\s*(\d{1,3}(?:\.\d{1,3})?)px", re.I)
PADDING_RE = re.compile(r"(?<![\w-])padding(?:-[a-z]{1,12})?\s*:\s*([^;{}]{1,60})", re.I)
TAG_CLASS_RE = re.compile(r"<(button|a|input|select|summary)\b([^>]{0,1500})>", re.I)
CLASS_VAL_RE = re.compile(r"\bclass(?:Name)?\s*=\s*(?:\{\s*)?[\"'`]([^\"'`]{0,1500})[\"'`]")
TW_SIZE_RE = re.compile(r"(?<![\w-])(?:size|w|h)-(\d{1,2}(?:\.5)?)(?![\w.-])")
TW_PAD_RE = re.compile(r"(?<![\w-])(?:p|px|py|pt|pb|pl|pr)-(?!0(?![\w.]))[\w.\[\]]{1,12}")
TW_MIN_RE = re.compile(r"(?<![\w-])min-(?:h|w)-(?:\[\d{2,3}px\]|1[0-9]|[6-9])(?![\w-])")
STYLE_RE = re.compile(r"<style\b[^>]{0,200}>(.*?)</style>", re.I | re.S)
MEDIA_RE = re.compile(r"@media\b([^{]{0,300})\{", re.I)


class InputError(ValueError):
    pass


def iter_files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        path = Path(p)
        if path.is_file():
            out.append(path)
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                out += [Path(root) / f for f in sorted(files) if Path(f).suffix.lower() in EXTS]
        else:
            raise InputError(f"{p}: no such file or directory")
        if len(out) > MAX_FILES:
            raise InputError(f"more than {MAX_FILES} files; lint a narrower path")
    return out


def _px(value: str, unit: str) -> float:
    return float(value) * (ROOT_PX if unit.lower() == "rem" else 1)


def lint_text(text: str, name: str) -> list[dict]:
    findings: list[dict] = []
    nl = [i for i, ch in enumerate(text) if ch == "\n"]

    def add(rule: str, sev: str, pos: int, msg: str) -> None:
        findings.append({"file": name, "line": bisect.bisect_left(nl, pos) + 1, "rule": rule, "severity": sev,
                         "message": msg})

    # --- viewport meta (full documents only; components/fragments are skipped) ---
    viewport = None
    for m in META_RE.finditer(text):
        if VIEWPORT_NAME_RE.search(m.group(0)):
            viewport = m
            break
    if viewport is None:
        d = DOC_RE.search(text)
        if d and re.search(r"<head\b", text, re.I):
            add("viewport-missing", "error", d.start(),
                'add <meta name="viewport" content="width=device-width, initial-scale=1"> or phones render a '
                "980px desktop page zoomed out")
    else:
        c = CONTENT_RE.search(viewport.group(0))
        content = (c.group(1) if c else "").lower().replace(" ", "")
        parts = dict(p.split("=", 1) for p in content.split(",") if "=" in p)
        if parts.get("user-scalable") in ("no", "0"):
            add("viewport-zoom-blocked", "error", viewport.start(),
                "user-scalable=no blocks pinch-zoom; remove it (WCAG 2.2 SC 1.4.4 Resize Text)")
        try:
            if "maximum-scale" in parts and float(parts["maximum-scale"]) < 2:
                add("viewport-zoom-blocked", "error", viewport.start(),
                    f"maximum-scale={parts['maximum-scale']} limits zoom; remove it (WCAG 2.2 SC 1.4.4)")
        except ValueError:
            add("viewport-zoom-blocked", "warning", viewport.start(), "unparseable maximum-scale value")
        if parts.get("width") != "device-width":
            add("viewport-width", "warning", viewport.start(), "viewport meta should include width=device-width")

    # --- widths ---
    for m in WIDTH_DECL_RE.finditer(text):
        if float(m.group(2)) > MAX_CONTAINER_PX:
            prop = "min-width" if m.group(1).lower() in ("min-width", "minwidth") else "width"
            # a width inside a media/container query condition is a breakpoint, not a box size
            before = text[max(0, m.start() - 12):m.start()]
            if "(" in before and ":" not in before.split("(")[-1]:
                continue
            add("fixed-width", "warning", m.start(),
                f"{prop}: {m.group(2)}px overflows phones (360-430px wide); use max-width with width: 100% "
                "or a fluid unit")
    for m in TW_WIDTH_RE.finditer(text):
        if int(m.group(1)) > MAX_CONTAINER_PX:
            add("fixed-width", "warning", m.start(), f"{m.group(0)} overflows phones; use max-w-[..] w-full")
    for m in VW_RE.finditer(text):
        add("width-100vw", "warning", m.start(),
            "width: 100vw includes the vertical scrollbar and causes horizontal scroll; use width: 100%")

    # --- 100vh ---
    for m in VH_RE.finditer(text):
        if DVH_NEAR_RE.search(text, m.end(), min(len(text), m.end() + 200)):
            continue  # 100vh fallback followed by a dvh/svh override
        add("vh-100", "info", m.start(),
            f"{m.group(0)}: on mobile the browser toolbar covers part of 100vh; use 100svh/100dvh (Tailwind "
            "h-svh/min-h-dvh) after a 100vh fallback")

    # --- images ---
    for m in IMG_RE.finditer(text):
        attrs = m.group(1)
        has_w = re.search(r"(?<![\w-])width\s*=", attrs, re.I)
        has_h = re.search(r"(?<![\w-])height\s*=", attrs, re.I)
        has_ar = re.search(r"aspect-ratio|aspectRatio|(?<![\w-])aspect-(?:square|video|\[)", attrs, re.I)
        if not ((has_w and has_h) or has_ar):
            add("img-no-dimensions", "warning", m.start(),
                "<img> without width and height (or aspect-ratio): the page jumps when it loads (CLS); "
                "set intrinsic width/height and CSS max-width: 100%; height: auto")

    # --- font sizes ---
    for m in FONT_SIZE_RE.finditer(text):
        px = _px(m.group(1), m.group(2))
        if px < MIN_FONT_PX:
            add("small-font", "warning", m.start(), f"font-size {m.group(1)}{m.group(2)} (= {px:g}px) is hard to "
                f"read on phones; keep body text >= 16px and nothing below {MIN_FONT_PX}px")
    for m in TW_FONT_RE.finditer(text):
        px = _px(m.group(1), m.group(2))
        if px < MIN_FONT_PX:
            add("small-font", "warning", m.start(), f"{m.group(0)} is under {MIN_FONT_PX}px")

    # --- tap targets: CSS rules (stylesheets, and <style> blocks in markup) ---
    if name.lower().endswith((".css", ".scss")):
        regions = [(0, text)]
    else:
        regions = [(m.start(1), m.group(1)) for m in STYLE_RE.finditer(text)]
    rules = [(off + m.start(1) + len(m.group(1)) - len(m.group(1).lstrip()), m)
             for off, css in regions for m in RULE_RE.finditer(css)]
    for pos, m in rules:
        sel, body = m.group(1).strip(), m.group(2)
        if sel.startswith("@") or not TARGET_SEL_RE.search(" " + sel):
            continue
        sizes = [(p.lower(), float(v)) for p, v in SIZE_DECL_RE.findall(body)]
        small = [(p, v) for p, v in sizes if v < MIN_TARGET_PX and p in ("width", "height")]
        big_min = [v for p, v in sizes if p.startswith("min-") and v >= MIN_TARGET_PX]
        pads = PADDING_RE.findall(body)
        padded = any(re.search(r"[1-9]", p) for p in pads)
        if small and not big_min and not padded:
            p, v = small[0]
            add("small-target", "warning", pos,
                f"'{sel[:60]}' sets {p}: {v:g}px with no padding: pointer targets need >= 24x24 CSS px "
                "(WCAG 2.2 SC 2.5.8; 44-48px recommended for touch) unless spacing gives the same room")
    # --- tap targets: Tailwind classes on interactive elements ---
    for m in TAG_CLASS_RE.finditer(text):
        c = CLASS_VAL_RE.search(m.group(2))
        if not c:
            continue
        cls = c.group(1)
        sizes = [float(v) * 4 for v in TW_SIZE_RE.findall(cls)]
        if sizes and min(sizes) < MIN_TARGET_PX and not TW_PAD_RE.search(cls) and not TW_MIN_RE.search(cls):
            add("small-target", "warning", m.start(),
                f"<{m.group(1)}> sized {min(sizes):g}px by its classes with no padding: make the hit area "
                ">= 24x24 (e.g. p-2 around a size-4 icon, or min-h-11 min-w-11 for 44px)")

    # --- media query direction ---
    mins = maxs = 0
    first_max = None
    for m in MEDIA_RE.finditer(text):
        q = m.group(1).lower()
        if re.search(r"min-width|width\s*>=?|width\s*>", q):
            mins += 1
        if re.search(r"max-width|width\s*<=?|width\s*<", q):
            maxs += 1
            first_max = first_max if first_max is not None else m.start()
    if maxs and not mins:
        add("desktop-first", "warning", first_max,
            f"{maxs} max-width media queries and no min-width ones: desktop-first CSS; write the phone layout "
            "as the base and add min-width queries for wider screens")
    findings.sort(key=lambda f: f["line"])
    return findings


def lint_paths(paths: list[str]) -> dict:
    files = iter_files(paths)
    if not files:
        raise InputError("no .html/.css/.jsx/.tsx (etc.) files found")
    findings, skipped = [], []
    for f in files:
        try:
            if f.stat().st_size > MAX_FILE_BYTES:
                skipped.append(f"{f} (larger than {MAX_FILE_BYTES} bytes)")
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise InputError(f"{f}: {e.strerror or e}") from None
        findings += lint_text(text, f.as_posix())
    counts = {s: sum(1 for x in findings if x["severity"] == s) for s in SEVERITY}
    return {"files": len(files) - len(skipped), "skipped": skipped, "counts": counts, "findings": findings}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Static responsive/mobile lint for HTML/CSS/JSX.")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--fail-on", choices=("error", "warning"), default="warning")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        r = lint_paths(a.paths)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        for f in r["findings"]:
            print(f"{f['file']}:{f['line']}: {f['severity']} [{f['rule']}] {f['message']}")
        for s in r["skipped"]:
            print(f"skipped: {s}")
        c = r["counts"]
        print(f"{r['files']} file(s): {c['error']} error(s), {c['warning']} warning(s), {c['info']} info")
    failing = any(SEVERITY[f["severity"]] >= SEVERITY[a.fail_on] for f in r["findings"])
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
