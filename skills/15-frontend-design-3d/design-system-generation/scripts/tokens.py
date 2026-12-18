#!/usr/bin/env python3
"""Design tokens: generate a small design system from a seed colour, and check a tokens file.

Subcommands
  generate  --seed "#b45309" [--ratio 1.25] [--base 16] [--grid 4|8] [--shape sharp|soft|pill]
            [--font-display "Fraunces, Georgia, serif"] [--font-body "Source Sans 3, system-ui, sans-serif"]
            [--format dtcg|css|tailwind]
            Builds an OKLCH tonal palette (accent + tinted neutral, steps 50..950) from the seed with gamut
            clipping to sRGB, a modular type scale, a 4/8-pt spacing scale, radii, shadows, durations and
            colour roles chosen so the declared contrast pairs pass WCAG 2.2 AA. Output is a W3C Design Tokens
            (DTCG 2025.10) JSON document, CSS custom properties, or a Tailwind v4 @theme block.
  check     tokens.json [--roles bg,surface,...] [--grid 4] [--json]   (on an 8px grid, 4px is allowed)
            Checks a DTCG tokens file: WCAG contrast of the pairs declared in
            $extensions["org.aiforge.contrast"] (text 4.5:1, large-text 3:1, ui 3:1), missing colour roles in
            the "color" group, near-identical colours (deltaE OK < 0.02), spacing values off the grid.
  css       tokens.json [--format css|tailwind]   emit CSS custom properties (aliases become var() refs).

Exit codes: 0 = ok, 1 = check found problems (or generate could not meet contrast), 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

MAX_BYTES = 2_000_000
MAX_TOKENS = 5000
DELTA_E_MIN = 0.02
ROOT_PX = 16.0
DEFAULT_ROLES = ("bg", "surface", "text", "text-muted", "border", "accent", "on-accent", "focus-ring")
USE_MIN = {"text": 4.5, "large-text": 3.0, "ui": 3.0}
STEPS = (50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950)
STEP_L = (0.97, 0.93, 0.87, 0.79, 0.70, 0.62, 0.54, 0.46, 0.38, 0.30, 0.23)
EXT_CONTRAST = "org.aiforge.contrast"
NAME_OK = re.compile(r"^[^{}.$][^{}.]{0,80}$")
ALIAS = re.compile(r"^\{([^{}]{1,200})\}$")


class InputError(ValueError):
    pass


# ---------- colour maths ----------

def hex_to_rgb(text: str) -> tuple[tuple[float, float, float], float]:
    v = text.strip().lower()
    m = re.fullmatch(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*([\d.]{1,8})\s*)?\)", v)
    if m:
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        if max(r, g, b) > 255:
            raise InputError(f"rgb channel out of range: {text!r}")
        return (r / 255, g / 255, b / 255), float(m.group(4)) if m.group(4) else 1.0
    v = v.lstrip("#")
    if re.fullmatch(r"[0-9a-f]{3,4}", v):
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-f]{6}(?:[0-9a-f]{2})?", v):
        raise InputError(f"unrecognised colour: {text!r}")
    rgb = tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return rgb, (int(v[6:8], 16) / 255 if len(v) == 8 else 1.0)  # type: ignore[return-value]


def rgb_to_hex(rgb) -> str:
    return "#" + "".join(f"{round(min(1.0, max(0.0, c)) * 255):02x}" for c in rgb)


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_gamma(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def srgb_to_oklab(rgb):
    """Björn Ottosson's OKLab (2020) from gamma-encoded sRGB in [0, 1]."""
    r, g, b = (_to_linear(c) for c in rgb)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(x) ** (1 / 3), x) for x in (l, m, s))
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def oklab_to_linear_srgb(lab):
    L, a, b = lab
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def oklab_to_srgb(lab):
    return tuple(_to_gamma(min(1.0, max(0.0, c))) for c in oklab_to_linear_srgb(lab))


def oklab_to_oklch(lab):
    L, a, b = lab
    c = math.hypot(a, b)
    h = math.degrees(math.atan2(b, a)) % 360 if c > 1e-6 else 0.0
    return L, c, h


def oklch_to_oklab(lch):
    L, c, h = lch
    return L, c * math.cos(math.radians(h)), c * math.sin(math.radians(h))


def in_gamut(lab, eps: float = 1e-5) -> bool:
    return all(-eps <= c <= 1 + eps for c in oklab_to_linear_srgb(lab))


def gamut_clip(lch):
    """Keep L and h, reduce chroma by binary search until the colour fits sRGB (a simplified form of the
    CSS Color 4 gamut-mapping idea: chroma reduction at constant lightness and hue)."""
    L, c, h = lch
    L = min(1.0, max(0.0, L))
    if in_gamut(oklch_to_oklab((L, c, h))):
        return L, c, h
    lo, hi = 0.0, c
    for _ in range(40):
        mid = (lo + hi) / 2
        if in_gamut(oklch_to_oklab((L, mid, h))):
            lo = mid
        else:
            hi = mid
    return L, lo, h


def delta_e_ok(rgb1, rgb2) -> float:
    a, b = srgb_to_oklab(rgb1), srgb_to_oklab(rgb2)
    return math.dist(a, b)


def relative_luminance(rgb) -> float:
    r, g, b = (_to_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def composite(fg, alpha, bg):
    return tuple(alpha * f + (1 - alpha) * b for f, b in zip(fg, bg))


def contrast(fg, fg_alpha, bg, bg_alpha=1.0) -> float:
    """WCAG 2.x contrast ratio (same maths as accessibility-audit/scripts/contrast.py)."""
    if bg_alpha < 1:
        bg = composite(bg, bg_alpha, (1.0, 1.0, 1.0))
    if fg_alpha < 1:
        fg = composite(fg, fg_alpha, bg)
    l1, l2 = sorted((relative_luminance(fg), relative_luminance(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


# ---------- generate ----------

def tonal_palette(seed_lch, chroma_scale: float = 1.0, max_chroma: float | None = None):
    _, c0, h = seed_lch
    out = {}
    for step, L in zip(STEPS, STEP_L):
        taper = 1 - 0.6 * min(1.0, abs(L - 0.6) / 0.4) ** 2  # less chroma near white and black
        c = (c0 * chroma_scale if max_chroma is None else min(c0 * chroma_scale, max_chroma)) * taper
        lch = gamut_clip((L, c, h))
        out[step] = {"oklch": lch, "rgb": oklab_to_srgb(oklch_to_oklab(lch))}
    return out


def color_value(rgb) -> dict:
    return {"colorSpace": "srgb", "components": [round(c, 4) for c in rgb], "hex": rgb_to_hex(rgb)}


def _dim(value: float, unit: str) -> dict:
    return {"value": round(value, 4), "unit": unit}


def pick_step(palette, ok, prefer_light=True):
    order = list(STEPS) if prefer_light else list(reversed(STEPS))
    for s in order:
        if ok(palette[s]["rgb"]):
            return s
    return None


def generate(seed: str, ratio: float, base: float, grid: int, shape: str, font_display: str,
             font_body: str) -> tuple[dict, list[str]]:
    rgb, alpha = hex_to_rgb(seed)
    if alpha < 1:
        raise InputError("--seed must be an opaque colour")
    seed_lch = oklab_to_oklch(srgb_to_oklab(rgb))
    if seed_lch[1] < 0.02:
        raise InputError("--seed is (almost) grey: pick a seed with some chroma, the neutral ramp is derived from it")
    accent = tonal_palette(seed_lch)
    neutral = tonal_palette(seed_lch, max_chroma=min(0.015, seed_lch[1] * 0.12))
    white = (1.0, 1.0, 1.0)
    bg = neutral[50]["rgb"]
    problems = []

    def passes(c, *backs, need=4.5):
        return all(contrast(c, 1, b) >= need for b in backs)

    muted = pick_step(neutral, lambda c: passes(c, bg, white), prefer_light=True)
    acc = pick_step(accent, lambda c: passes(c, bg, white), prefer_light=True)
    if muted is None or acc is None:  # practically unreachable: the 950 steps are very dark
        problems.append("could not find palette steps that pass 4.5:1; check the seed")
        muted, acc = muted or 950, acc or 950
    roles = {"bg": "{palette.neutral.50}", "surface": "{palette.base.white}", "text": "{palette.neutral.950}",
             "text-muted": f"{{palette.neutral.{muted}}}", "border": "{palette.neutral.200}",
             "accent": f"{{palette.accent.{acc}}}", "on-accent": "{palette.base.white}", "focus-ring": f"{{palette.accent.{acc}}}"}
    color_group: dict = {"$type": "color"}
    for k, v in roles.items():
        color_group[k] = {"$value": v}
    color_group["border"]["$description"] = "Decorative dividers only; form-control borders use text-muted (3:1)."

    def ramp(p):
        g = {}
        for s in STEPS:
            L, c, h = p[s]["oklch"]
            g[str(s)] = {"$value": color_value(p[s]["rgb"]),
                         "$extensions": {"org.aiforge.oklch": [round(L, 4), round(c, 4), round(h, 2)]}}
        return g

    steps = range(-2, 7)
    size = {f"step-{i}" if i >= 0 else f"step-minus-{-i}": {"$value": _dim(base * ratio ** i / ROOT_PX, "rem")}
            for i in steps}
    mult = (0, 1, 2, 3, 4, 6, 8, 12, 16, 24) if grid == 4 else (0, 0.5, 1, 2, 3, 4, 6, 8, 12, 16)
    space = {str(i): {"$value": _dim(grid * m / ROOT_PX, "rem")} for i, m in enumerate(mult)}
    radii = {"sharp": (0, 2, 4), "soft": (4, 8, 12), "pill": (8, 16, 9999)}[shape]
    shadow_rgb = neutral[950]["rgb"]

    def shadow(y, blur, a):
        col = color_value(shadow_rgb)
        col["alpha"] = a
        col.pop("hex")
        return {"color": col, "offsetX": _dim(0, "px"), "offsetY": _dim(y, "px"), "blur": _dim(blur, "px"),
                "spread": _dim(0, "px")}

    doc = {
        "$description": f"Generated by tokens.py from seed {rgb_to_hex(rgb)} (OKLCH "
                        f"{seed_lch[0]:.3f} {seed_lch[1]:.3f} {seed_lch[2]:.1f}); type ratio {ratio}, "
                        f"{grid}-pt spacing, {shape} shape. Edit, then re-run 'tokens.py check'.",
        "palette": {"$type": "color", "base": {"white": {"$value": color_value(white)}},
                    "accent": ramp(accent), "neutral": ramp(neutral)},
        "color": color_group,
        "font": {
            "family": {"$type": "fontFamily",
                       "display": {"$value": _split_fonts(font_display)},
                       "body": {"$value": _split_fonts(font_body)}},
            "weight": {"$type": "fontWeight", "regular": {"$value": 400}, "bold": {"$value": 700}},
            "size": {"$type": "dimension", **size},
            "line-height": {"$type": "number", "body": {"$value": 1.5}, "display": {"$value": 1.1}},
        },
        "space": {"$type": "dimension", **space},
        "radius": {"$type": "dimension", "sm": {"$value": _dim(radii[0], "px")},
                   "md": {"$value": _dim(radii[1], "px")}, "lg": {"$value": _dim(radii[2], "px")}},
        "shadow": {"$type": "shadow", "sm": {"$value": shadow(1, 2, 0.08)}, "md": {"$value": shadow(4, 12, 0.10)}},
        "duration": {"$type": "duration", "fast": {"$value": _dim(150, "ms")},
                     "base": {"$value": _dim(200, "ms")}, "slow": {"$value": _dim(300, "ms")}},
        "easing": {"$type": "cubicBezier", "standard": {"$value": [0.2, 0, 0, 1]}},
        "$extensions": {EXT_CONTRAST: [
            {"fg": "color.text", "bg": "color.bg", "use": "text"},
            {"fg": "color.text", "bg": "color.surface", "use": "text"},
            {"fg": "color.text-muted", "bg": "color.bg", "use": "text"},
            {"fg": "color.text-muted", "bg": "color.surface", "use": "text"},
            {"fg": "color.accent", "bg": "color.bg", "use": "text"},
            {"fg": "color.on-accent", "bg": "color.accent", "use": "text"},
            {"fg": "color.focus-ring", "bg": "color.bg", "use": "ui"},
        ]},
    }
    return doc, problems


def _split_fonts(text: str) -> list[str]:
    parts = [p.strip().strip("\"'") for p in text.split(",")]
    if not parts or any(not p or len(p) > 80 for p in parts) or len(parts) > 10:
        raise InputError(f"bad font stack: {text!r}")
    return parts


# ---------- load / resolve ----------

def load_tokens(path: str) -> dict:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise InputError(f"{path}: larger than {MAX_BYTES} bytes")
        doc = json.loads(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InputError(f"{path}: not valid UTF-8 JSON ({e})") from None
    if not isinstance(doc, dict):
        raise InputError(f"{path}: top level must be a JSON object (a DTCG group)")
    return doc


def collect(doc: dict) -> dict[str, dict]:
    """Flatten groups into {path: {"type", "value"}} with $type inheritance."""
    tokens: dict[str, dict] = {}

    def walk(node, path, inherited, depth):
        if depth > 20:
            raise InputError(f"{'.'.join(path)}: nesting deeper than 20 levels")
        if not isinstance(node, dict):
            raise InputError(f"{'.'.join(path) or '<root>'}: expected an object (group or token)")
        t = node.get("$type", inherited)
        if "$value" in node:
            if len(tokens) >= MAX_TOKENS:
                raise InputError(f"more than {MAX_TOKENS} tokens")
            tokens[".".join(path)] = {"type": t, "value": node["$value"]}
            return
        for k, child in node.items():
            if k.startswith("$"):
                continue
            if not NAME_OK.match(k):
                raise InputError(f"{'.'.join(path + [k])}: token/group names must not contain '{{', '}}' or '.' "
                                 "or start with '$'")
            walk(child, path + [k], t, depth + 1)

    walk(doc, [], None, 0)
    return tokens


def resolve(tokens: dict, path: str, seen=()) -> tuple[str, dict]:
    """Follow {alias} references; returns (final path, token)."""
    if path not in tokens:
        raise InputError(f"reference to unknown token {path!r}")
    if path in seen or len(seen) > 32:
        raise InputError(f"circular or too-deep alias at {path!r}")
    tok = tokens[path]
    v = tok["value"]
    if isinstance(v, str):
        m = ALIAS.match(v)
        if m:
            return resolve(tokens, m.group(1), seen + (path,))
    return path, tok


def token_type(tokens, path) -> str | None:
    tok = tokens[path]
    if tok["type"]:
        return tok["type"]
    return resolve(tokens, path)[1]["type"]


def parse_color_value(v, where: str):
    """DTCG 2025.10 colour object, or a legacy hex/rgb string (older drafts)."""
    if isinstance(v, str):
        return hex_to_rgb(v)
    if not isinstance(v, dict):
        raise InputError(f"{where}: colour $value must be an object with colorSpace/components")
    alpha = v.get("alpha", 1)
    if not isinstance(alpha, (int, float)) or not 0 <= alpha <= 1:
        raise InputError(f"{where}: alpha must be a number in [0, 1]")
    space, comps = v.get("colorSpace"), v.get("components")
    if not isinstance(comps, list) or len(comps) != 3:
        raise InputError(f"{where}: components must be a list of 3 values")
    comps = [0 if c == "none" else c for c in comps]
    if not all(isinstance(c, (int, float)) and math.isfinite(c) for c in comps):
        raise InputError(f"{where}: components must be numbers or 'none'")
    if space == "srgb":
        if not all(-1e-9 <= c <= 1 + 1e-9 for c in comps):
            raise InputError(f"{where}: srgb components must be in [0, 1]")
        return tuple(comps), float(alpha)
    if space == "oklch":
        return oklab_to_srgb(oklch_to_oklab(gamut_clip(tuple(comps)))), float(alpha)
    if space == "oklab":
        return oklab_to_srgb(tuple(comps)), float(alpha)
    if isinstance(v.get("hex"), str):
        return hex_to_rgb(v["hex"])[0], float(alpha)
    raise InputError(f"{where}: colorSpace {space!r} not supported here (use srgb/oklch/oklab or give 'hex')")


def dimension_px(v, where: str) -> float:
    if isinstance(v, str):  # legacy "16px"/"1rem"
        m = re.fullmatch(r"\s*(-?\d{1,6}(?:\.\d{1,6})?)(px|rem)\s*", v)
        if not m:
            raise InputError(f"{where}: dimension must be px or rem, got {v!r}")
        v = {"value": float(m.group(1)), "unit": m.group(2)}
    if not isinstance(v, dict) or v.get("unit") not in ("px", "rem") or not isinstance(v.get("value"), (int, float)):
        raise InputError(f"{where}: dimension $value must be {{\"value\": n, \"unit\": \"px\"|\"rem\"}}")
    return float(v["value"]) * (ROOT_PX if v["unit"] == "rem" else 1)


# ---------- check ----------

def check(doc: dict, roles: list[str], grid: int, space_group: str = "space",
          palette_group: str = "palette") -> dict:
    tokens = collect(doc)
    findings = []
    colors = {}
    for path in tokens:
        if token_type(tokens, path) != "color":
            continue
        final, tok = resolve(tokens, path)
        colors[path] = (final, parse_color_value(tok["value"], final))

    for r in roles:
        if f"color.{r}" not in colors:
            findings.append({"rule": "missing-role", "severity": "error", "token": f"color.{r}",
                             "message": f"no colour token for role '{r}' in the 'color' group"})

    pairs = doc.get("$extensions", {}).get(EXT_CONTRAST) if isinstance(doc.get("$extensions"), dict) else None
    results = []
    if not pairs:
        findings.append({"rule": "no-contrast-pairs", "severity": "error", "token": "$extensions",
                         "message": f"declare fg/bg pairs in $extensions[\"{EXT_CONTRAST}\"] so contrast can be checked"})
    else:
        if not isinstance(pairs, list) or len(pairs) > 1000:
            raise InputError(f"$extensions.{EXT_CONTRAST} must be a list (max 1000 pairs)")
        for i, p in enumerate(pairs):
            if not isinstance(p, dict) or not isinstance(p.get("fg"), str) or not isinstance(p.get("bg"), str):
                raise InputError(f"contrast pair #{i}: needs string 'fg' and 'bg' token paths")
            use = p.get("use", "text")
            if use not in USE_MIN:
                raise InputError(f"contrast pair #{i}: use must be one of {sorted(USE_MIN)}")
            missing = [k for k in (p["fg"], p["bg"]) if k not in colors]
            if missing:
                findings.append({"rule": "contrast-unknown-token", "severity": "error", "token": missing[0],
                                 "message": f"contrast pair #{i} names a token that is not a colour: {missing}"})
                continue
            (fg, fa), (bg, ba) = colors[p["fg"]][1], colors[p["bg"]][1]
            ratio = contrast(fg, fa, bg, ba)
            ok = ratio >= USE_MIN[use]
            results.append({"fg": p["fg"], "bg": p["bg"], "use": use, "ratio": round(ratio, 2),
                            "required": USE_MIN[use], "pass": ok})
            if not ok:
                findings.append({"rule": "contrast", "severity": "error", "token": p["fg"],
                                 "message": f"{p['fg']} on {p['bg']} is {ratio:.2f}:1, needs {USE_MIN[use]}:1 "
                                            f"for {use} (WCAG 2.2 SC 1.4.3/1.4.11)"})

    # Ramps legitimately converge near white/black, so compare what the UI uses: every colour token outside
    # the palette group, by its resolved (final) token. Aliases to the same token are not duplicates.
    raw_rgb = {final: rgba for path, (final, rgba) in colors.items()
               if not path.startswith(palette_group + ".")}
    raw = sorted(raw_rgb)
    if len(raw) > 2000:
        raise InputError("more than 2000 distinct colour tokens")
    for i, a in enumerate(raw):
        for b in raw[i + 1:]:
            (ra, aa), (rb, ab) = raw_rgb[a], raw_rgb[b]
            if aa != ab:
                continue
            d = delta_e_ok(ra, rb)
            if d < DELTA_E_MIN:
                findings.append({"rule": "near-duplicate-color", "severity": "warning", "token": b,
                                 "message": f"{a} and {b} are nearly identical (deltaE OK {d:.4f} < {DELTA_E_MIN}); "
                                            "merge them or alias one to the other"})

    for path in tokens:
        if not path.startswith(space_group + ".") or token_type(tokens, path) != "dimension":
            continue
        final, tok = resolve(tokens, path)
        px = dimension_px(tok["value"], final)
        half_step = grid >= 8 and abs(px - grid / 2) < 1e-6  # 8-pt systems keep one 4px step for tight UI
        if abs(px / grid - round(px / grid)) > 1e-6 and not half_step:
            findings.append({"rule": "off-grid-spacing", "severity": "warning", "token": path,
                             "message": f"{path} = {px:g}px is not a multiple of the {grid}px grid"})

    return {"tokens": len(tokens), "colors": len(colors), "contrast": results, "findings": findings,
            "ok": not findings}


# ---------- CSS / Tailwind emit ----------

def css_value(tokens, path) -> str:
    tok = tokens[path]
    v = tok["value"]
    if isinstance(v, str) and ALIAS.match(v):
        return f"var(--{ALIAS.match(v).group(1).replace('.', '-')})"
    t = token_type(tokens, path)
    if t == "color":
        rgb, a = parse_color_value(v, path)
        h = rgb_to_hex(rgb)
        return h if a >= 1 else f"rgb({' '.join(str(round(c * 255)) for c in rgb)} / {a:g})"
    if t in ("dimension", "duration"):
        if isinstance(v, dict) and "value" in v and "unit" in v:
            return f"{v['value']:g}{v['unit']}" if v["value"] else "0"
        return str(v)
    if t == "fontFamily":
        items = v if isinstance(v, list) else [v]
        generic = {"serif", "sans-serif", "monospace", "system-ui", "cursive", "ui-monospace", "ui-sans-serif"}
        return ", ".join(x if x in generic else f'"{x}"' for x in items)
    if t == "cubicBezier" and isinstance(v, list) and len(v) == 4:
        return "cubic-bezier(" + ", ".join(f"{x:g}" for x in v) + ")"
    if t == "shadow":
        layers = v if isinstance(v, list) else [v]
        out = []
        for s in layers:
            rgb, a = parse_color_value(s["color"], path)
            col = f"rgb({' '.join(str(round(c * 255)) for c in rgb)} / {a:g})"
            dims = " ".join(css_px(s[k]) for k in ("offsetX", "offsetY", "blur", "spread"))
            out.append(f"{'inset ' if s.get('inset') else ''}{dims} {col}")
        return ", ".join(out)
    return json.dumps(v) if not isinstance(v, (int, float)) else f"{v:g}"


def css_px(d) -> str:
    return f"{d['value']:g}{d['unit']}" if d["value"] else "0"


TAILWIND_NS = {"color": "color", "palette": "color", "font.size": "text", "font.family": "font",
               "font.weight": "font-weight", "font.line-height": "leading", "radius": "radius",
               "shadow": "shadow", "easing": "ease", "space": "spacing"}


def emit(doc: dict, fmt: str) -> str:
    tokens = collect(doc)
    lines = []
    if fmt == "css":
        lines.append(":root {")
        for p in tokens:
            lines.append(f"  --{p.replace('.', '-')}: {css_value(tokens, p)};")
        lines.append("}")
        dur = [p for p in tokens if token_type(tokens, p) == "duration"]
        if dur:
            lines.append("@media (prefers-reduced-motion: reduce) {")
            lines.append("  :root { " + " ".join(f"--{p.replace('.', '-')}: 0ms;" for p in dur) + " }")
            lines.append("}")
        return "\n".join(lines) + "\n"
    # Tailwind v4: CSS-first @theme with namespaced variables; values point at the :root variables.
    lines.append("/* Tailwind v4: paste after @import \"tailwindcss\"; keep the :root block from `css` too. */")
    lines.append("@theme inline {")
    for p in tokens:
        prefix = next((k for k in sorted(TAILWIND_NS, key=len, reverse=True) if p == k or p.startswith(k + ".")), None)
        if prefix is None:
            continue
        name = p[len(prefix) + 1:].replace(".", "-")
        lines.append(f"  --{TAILWIND_NS[prefix]}-{name}: var(--{p.replace('.', '-')});")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------- CLI ----------

def render_check(r: dict) -> str:
    lines = [f"{r['tokens']} tokens, {r['colors']} colour tokens"]
    for c in r["contrast"]:
        lines.append(f"  {'PASS' if c['pass'] else 'FAIL'} {c['fg']} on {c['bg']}: {c['ratio']:.2f}:1 "
                     f"(needs {c['required']}:1, {c['use']})")
    for f in r["findings"]:
        lines.append(f"{f['severity'].upper()} [{f['rule']}] {f['message']}")
    lines.append("OK" if r["ok"] else f"{len(r['findings'])} problem(s)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate and check design tokens (DTCG 2025.10 JSON, CSS, Tailwind v4).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="design system from a seed colour")
    g.add_argument("--seed", required=True, help="brand/accent colour, e.g. #b45309")
    g.add_argument("--ratio", type=float, default=1.25, help="modular type scale ratio (1.125-1.618)")
    g.add_argument("--base", type=float, default=16, help="base font size in px (>= 16 recommended)")
    g.add_argument("--grid", type=int, choices=(4, 8), default=4)
    g.add_argument("--shape", choices=("sharp", "soft", "pill"), default="soft")
    g.add_argument("--font-display", default="Georgia, serif")
    g.add_argument("--font-body", default="system-ui, sans-serif")
    g.add_argument("--format", choices=("dtcg", "css", "tailwind"), default="dtcg")
    c = sub.add_parser("check", help="check a tokens JSON file")
    c.add_argument("tokens")
    c.add_argument("--roles", default=",".join(DEFAULT_ROLES), help="required colour roles (comma-separated)")
    c.add_argument("--grid", type=int, default=4, help="spacing grid in px")
    c.add_argument("--json", action="store_true")
    e = sub.add_parser("css", help="emit CSS custom properties or a Tailwind v4 @theme block")
    e.add_argument("tokens")
    e.add_argument("--format", choices=("css", "tailwind"), default="css")
    try:
        a = ap.parse_args(argv)
    except SystemExit as ex:
        return 0 if ex.code == 0 else 2
    try:
        if a.cmd == "generate":
            if not 1.05 <= a.ratio <= 2.0:
                raise InputError("--ratio must be between 1.05 and 2.0")
            if not 10 <= a.base <= 32:
                raise InputError("--base must be between 10 and 32 px")
            doc, problems = generate(a.seed, a.ratio, a.base, a.grid, a.shape, a.font_display, a.font_body)
            print(json.dumps(doc, indent=2, ensure_ascii=False) + "\n" if a.format == "dtcg" else emit(doc, a.format),
                  end="")
            for p in problems:
                print(f"error: {p}", file=sys.stderr)
            return 1 if problems else 0
        doc = load_tokens(a.tokens)
        if a.cmd == "css":
            print(emit(doc, a.format), end="")
            return 0
        roles = [r.strip() for r in a.roles.split(",") if r.strip()]
        if a.grid < 1 or a.grid > 64:
            raise InputError("--grid must be between 1 and 64")
        r = check(doc, roles, a.grid)
    except InputError as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2) if a.json else render_check(r))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
