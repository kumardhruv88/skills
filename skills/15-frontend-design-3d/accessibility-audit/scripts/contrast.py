#!/usr/bin/env python3
"""WCAG 2.x contrast checker. Standard library only, offline.

Usage:
    python contrast.py "#57534e" "#faf7f2"          # one foreground/background pair
    python contrast.py --pairs tokens.txt            # many pairs, one "fg bg [label]" per line
                                                     # (comment lines start with "# " or "//")
    python contrast.py "#777" "#fff" --large         # large text (>= 24px, or >= 18.66px bold)

Accepts #rgb, #rrggbb, #rrggbbaa (alpha is composited over the background), rgb(r, g, b).
Exit code 1 if any pair fails WCAG AA for its text size.

Thresholds (WCAG 2.2, SC 1.4.3 / 1.4.6 / 1.4.11):
    normal text  AA 4.5:1   AAA 7:1
    large text   AA 3:1     AAA 4.5:1
    UI components / graphical objects  3:1
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import List, Optional, Tuple

RGB = Tuple[float, float, float]


def parse_color(value: str) -> Tuple[RGB, float]:
    v = value.strip().lower()
    m = re.fullmatch(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*([\d.]+)\s*)?\)", v)
    if m:
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        a = float(m.group(4)) if m.group(4) else 1.0
        return (r / 255, g / 255, b / 255), a
    v = v.lstrip("#")
    if re.fullmatch(r"[0-9a-f]{3,4}", v):
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-f]{6}([0-9a-f]{2})?", v):
        raise ValueError(f"unrecognised colour: {value!r}")
    r, g, b = (int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))
    a = int(v[6:8], 16) / 255 if len(v) == 8 else 1.0
    return (r, g, b), a


def composite(fg: RGB, alpha: float, bg: RGB) -> RGB:
    return tuple(alpha * f + (1 - alpha) * b for f, b in zip(fg, bg))  # type: ignore[return-value]


def relative_luminance(rgb: RGB) -> float:
    def channel(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: str, bg: str) -> float:
    bg_rgb, bg_a = parse_color(bg)
    if bg_a < 1:
        bg_rgb = composite(bg_rgb, bg_a, (1.0, 1.0, 1.0))  # assume white canvas under translucent bg
    fg_rgb, fg_a = parse_color(fg)
    if fg_a < 1:
        fg_rgb = composite(fg_rgb, fg_a, bg_rgb)
    l1, l2 = sorted((relative_luminance(fg_rgb), relative_luminance(bg_rgb)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def verdict(ratio: float, large: bool) -> Tuple[bool, bool]:
    aa = ratio >= (3.0 if large else 4.5)
    aaa = ratio >= (4.5 if large else 7.0)
    return aa, aaa


def check(fg: str, bg: str, large: bool, label: str = "") -> bool:
    ratio = contrast_ratio(fg, bg)
    aa, aaa = verdict(ratio, large)
    ui = ratio >= 3.0
    size = "large" if large else "normal"
    name = f"{label}: " if label else ""
    print(f"{name}{fg} on {bg}  {ratio:.2f}:1  [{size} text] AA {'PASS' if aa else 'FAIL'} | "
          f"AAA {'PASS' if aaa else 'FAIL'} | UI 3:1 {'PASS' if ui else 'FAIL'}")
    return aa


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="WCAG contrast checker")
    ap.add_argument("fg", nargs="?")
    ap.add_argument("bg", nargs="?")
    ap.add_argument("--large", action="store_true", help="large text thresholds")
    ap.add_argument("--pairs", help="file with 'fg bg [label]' per line; '#' comments allowed")
    args = ap.parse_args(argv)
    ok = True
    try:
        if args.pairs:
            with open(args.pairs, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    # comments: lines starting with "# " or "//"; inline " # " ("#" alone starts hex colours)
                    if not line or line == "#" or line.startswith(("# ", "//")):
                        continue
                    parts = line.split(" # ", 1)[0].split()
                    if len(parts) < 2:
                        raise ValueError(f"expected 'fg bg [label]', got {line!r}")
                    ok &= check(parts[0], parts[1], args.large, " ".join(parts[2:]))
        elif args.fg and args.bg:
            ok = check(args.fg, args.bg, args.large)
        else:
            ap.error("give FG BG or --pairs FILE")
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
