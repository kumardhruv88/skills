#!/usr/bin/env python3
"""Lint JS/TS/HTML for three.js APIs that were removed or renamed, plus common resource-handling slips.

    python three_lint.py src/ index.html            # text report
    python three_lint.py src/ --json                 # machine-readable
    python three_lint.py src/ --strict               # warnings also fail

Each API rule names the release where the change happened, taken from the three.js wiki Migration Guide
(https://github.com/mrdoob/three.js/wiki/Migration-Guide). Severities:
  removed   API is gone from current three.js; code breaks or silently does nothing -> exit 1
  warning   works but wrong for production (uncapped pixel ratio, no resize handling, missing dispose)
  info      modernisation hint

Heuristics are line based and bounded (safe on minified bundles); they can miss cases and can flag
code in comments. Python 3.10+, standard library only, no network.
Exit codes: 0 = no removed APIs (and no warnings with --strict), 1 = findings, 2 = usage/input error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

EXTS = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts", ".html", ".htm", ".vue", ".svelte"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".next", ".nuxt", ".svelte-kit"}
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 5000
MAX_FINDINGS_PER_RULE_FILE = 20
LOOP_WINDOW = 6  # lines above a creation call that are searched for a loop / frame callback

# (id, severity, regex, message, changed_in, fix)
RULES = [
    ("geometry-class", "removed", re.compile(r"\bTHREE\.Geometry\b|\bnew\s+Geometry\s*\("),
     "legacy Geometry was removed from core", "r125",
     "use BufferGeometry with Float32BufferAttribute / setAttribute"),
    ("face3", "removed", re.compile(r"\b(?:THREE\.)?Face3\b"),
     "Face3 belonged to legacy Geometry and was removed from core", "r126",
     "use an index buffer on BufferGeometry (setIndex)"),
    ("output-encoding", "removed", re.compile(r"\.outputEncoding\b"),
     "WebGLRenderer.outputEncoding was replaced by outputColorSpace", "r152",
     "renderer.outputColorSpace = THREE.SRGBColorSpace (already the default)"),
    ("texture-encoding", "removed", re.compile(r"\.encoding\s*=\s*(?:THREE\.)?\w{0,40}Encoding\b"),
     "Texture.encoding was replaced by Texture.colorSpace", "r152",
     "texture.colorSpace = THREE.SRGBColorSpace for colour maps; leave data maps (normal, roughness) linear"),
    ("encoding-constants", "removed", re.compile(r"\b(?:sRGBEncoding|LinearEncoding)\b"),
     "sRGBEncoding/LinearEncoding were replaced by SRGBColorSpace/LinearSRGBColorSpace", "r152",
     "THREE.SRGBColorSpace / THREE.LinearSRGBColorSpace"),
    ("physically-correct-lights", "removed", re.compile(r"\bphysicallyCorrectLights\b"),
     "physicallyCorrectLights was replaced (physical light units are now the only mode)", "r150",
     "delete the line; retune light intensities in physical units (candela, lux, nits)"),
    ("use-legacy-lights", "removed", re.compile(r"\buseLegacyLights\b"),
     "useLegacyLights defaulted to false and was deprecated in r155, then removed", "r155",
     "delete the line; retune intensities (point/spot lights often need far higher values, e.g. x PI or more)"),
    ("examples-js", "removed", re.compile(r"examples/js/"),
     "the examples/js (global THREE.*) add-ons were removed; only ES modules remain", "r148",
     "import from 'three/addons/...' (maps to examples/jsm)"),
    ("apply-matrix", "removed", re.compile(r"\.applyMatrix\s*\("),
     "applyMatrix() was renamed applyMatrix4()", "r113", "object.applyMatrix4(m)"),
    ("gamma-output", "removed", re.compile(r"\.gammaOutput\b|\.gammaFactor\b|\.gammaInput\b"),
     "gamma* renderer flags were removed", "r112",
     "renderer.outputColorSpace = THREE.SRGBColorSpace (the default)"),
    ("three-math", "removed", re.compile(r"\bTHREE\.Math\."),
     "THREE.Math was renamed MathUtils", "r113", "THREE.MathUtils.degToRad(...) etc."),
    ("examples-jsm-path", "info", re.compile(r"""['"]three/examples/jsm/"""),
     "deep import into three/examples/jsm", None, "prefer the 'three/addons/...' alias (same files)"),
    ("pixel-ratio-uncapped", "warning",
     re.compile(r"setPixelRatio\s*\(\s*(?:window\.|globalThis\.|self\.)?devicePixelRatio\s*\)"),
     "uncapped devicePixelRatio renders 9x the pixels on 3x phones", None,
     "renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))"),
]

RENDERER_RE = re.compile(r"\bnew\s+(?:THREE\.)?(?:WebGLRenderer|WebGPURenderer)\b|<Canvas\b")
RESIZE_RE = re.compile(r"""['"]resize['"]|\bResizeObserver\b|\bonresize\b|\bonResize\b""")
CREATE_RE = re.compile(
    r"\bnew\s+(?:THREE\.)?(?:\w{1,40}Geometry|\w{1,40}Material|Texture|CanvasTexture|DataTexture|WebGLRenderTarget)"
    r"\s*\(|\.load\s*\(|\.loadAsync\s*\(")
LOOP_RE = re.compile(r"\bfor\s*\(|\bwhile\s*\(|\.forEach\s*\(|\.map\s*\(|setAnimationLoop\s*\(|"
                     r"requestAnimationFrame\s*\(|\bfunction\s+(?:animate|render|tick|update|loop)\b|"
                     r"\b(?:animate|render|tick|update|loop)\s*=\s*(?:\([^)]{0,80}\)|\w{1,40})\s*=>|useFrame\s*\(")
DISPOSE_RE = re.compile(r"\.dispose\s*\(")


class InputError(ValueError):
    pass


@dataclass
class Finding:
    severity: str
    rule: str
    file: str
    line: int
    message: str
    changed_in: str | None
    fix: str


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


def lint_text(text: str, name: str) -> list[Finding]:
    findings: list[Finding] = []
    lines = text.splitlines()
    per_rule: dict[str, int] = {}

    def add(f: Finding) -> None:
        n = per_rule.get(f.rule, 0)
        if n < MAX_FINDINGS_PER_RULE_FILE:
            findings.append(f)
        per_rule[f.rule] = n + 1

    for i, line in enumerate(lines, 1):
        for rid, sev, rx, msg, ver, fix in RULES:
            if rx.search(line):
                add(Finding(sev, rid, name, i, msg, ver, fix))

    has_renderer = any(RENDERER_RE.search(ln) for ln in lines)
    if has_renderer and not any(RESIZE_RE.search(ln) for ln in lines):
        line_no = next(i for i, ln in enumerate(lines, 1) if RENDERER_RE.search(ln))
        add(Finding("warning", "no-resize-handler", name, line_no,
                    "renderer created but no resize handling found in this file", None,
                    "on resize: camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h)"))

    if not any(DISPOSE_RE.search(ln) for ln in lines):
        for i, line in enumerate(lines, 1):
            if not CREATE_RE.search(line):
                continue
            window = lines[max(0, i - 1 - LOOP_WINDOW):i]
            if any(LOOP_RE.search(w) for w in window):
                add(Finding("warning", "dispose-missing", name, i,
                            "geometry/material/texture created in a loop or frame callback and nothing in this "
                            "file calls dispose()", None,
                            "create once and reuse, or call .dispose() when replacing; watch renderer.info.memory"))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Find removed/renamed three.js APIs and common resource slips.")
    ap.add_argument("paths", nargs="+", help="files or folders (JS/TS/JSX/TSX/HTML/Vue/Svelte)")
    ap.add_argument("--strict", action="store_true", help="warnings also give exit 1")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        files = iter_files(a.paths)
        findings: list[Finding] = []
        for f in files:
            size = f.stat().st_size
            if size > MAX_FILE_BYTES:
                raise InputError(f"{f}: {size} bytes exceeds the {MAX_FILE_BYTES} byte limit")
            text = f.read_bytes().decode("utf-8", errors="replace")
            findings.extend(lint_text(text, f.as_posix()))
    except (InputError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    removed = sum(f.severity == "removed" for f in findings)
    warnings = sum(f.severity == "warning" for f in findings)
    failed = removed > 0 or (a.strict and warnings > 0)
    if a.json:
        print(json.dumps({"files": len(files), "removed": removed, "warnings": warnings,
                          "findings": [asdict(f) for f in findings], "pass": not failed}, indent=2))
    else:
        for f in findings:
            ver = f" (changed {f.changed_in})" if f.changed_in else ""
            print(f"{f.severity.upper():8} {f.rule:26} {f.file}:{f.line}  {f.message}{ver}\n{'':36}fix: {f.fix}")
        print(f"{len(files)} file(s): {removed} removed-API finding(s), {warnings} warning(s) -> "
              f"{'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
