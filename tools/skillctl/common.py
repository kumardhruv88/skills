"""Shared helpers for skillctl: skill discovery and frontmatter parsing.

Standard library only (Python 3.10+), so the tools run anywhere with no installs.

The parser supports the subset of YAML that Agent Skills frontmatter uses:
top-level ``key: value`` pairs, plus one nested mapping (``metadata:``) of
indented ``key: value`` pairs. Values may be bare, single- or double-quoted.
Anything more complex is reported as a parse error rather than guessed at.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]

SKILL_FILE = "SKILL.md"
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SPEC_KEYS = ("name", "description", "license", "compatibility", "allowed-tools", "metadata")

# Folders under the repo that may contain skills.
SKILL_ROOTS = ("skills", "workflows")

# Files and folders that are never part of an installed skill. Shared by index.py (checksums) and
# install.py (copying) so the two always agree. Matched case-insensitively against each path component.
IGNORE = (".DS_Store", "Thumbs.db", "desktop.ini", "__pycache__", "*.pyc", "node_modules", ".git")


def is_ignored(name: str, extra: Tuple[str, ...] = ()) -> bool:
    """True if a single path component matches IGNORE (or the extra patterns)."""
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, pat.lower()) for pat in IGNORE + tuple(extra))


class FrontmatterError(ValueError):
    """Raised when SKILL.md frontmatter is missing or malformed."""


@dataclass
class Skill:
    path: Path                      # skill directory
    frontmatter: Dict[str, object]  # parsed frontmatter (metadata is a dict)
    body: str                       # markdown after the frontmatter
    body_start_line: int            # 1-based line where the body starts

    @property
    def name(self) -> str:
        return str(self.frontmatter.get("name", ""))

    @property
    def metadata(self) -> Dict[str, str]:
        meta = self.frontmatter.get("metadata")
        return meta if isinstance(meta, dict) else {}


def _closing_quote(value: str) -> int:
    """Index of the quote that closes value[0], or -1. Handles \\" in double and '' in single quotes."""
    q = value[0]
    i = 1
    while i < len(value):
        c = value[i]
        if q == '"' and c == "\\":
            i += 2
            continue
        if c == q:
            if q == "'" and value[i + 1:i + 2] == "'":
                i += 2
                continue
            return i
        i += 1
    return -1


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] in ("'", '"'):
        end = _closing_quote(value)
        rest = value[end + 1:].strip() if end > 0 else None
        # accept `"value"` and `"value"  # comment`; '#' inside the quotes is kept
        if rest is not None and (rest == "" or rest.startswith("#")):
            inner = value[1:end]
            if value[0] == '"':
                inner = inner.replace('\\"', '"').replace("\\\\", "\\")
            else:
                inner = inner.replace("''", "'")
            return inner
    # strip trailing comments on bare values: "foo  # comment"
    return re.sub(r"\s+#.*$", "", value)


def split_frontmatter(text: str) -> Tuple[str, str, int]:
    """Return (frontmatter_text, body, body_start_line)."""
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FrontmatterError("SKILL.md must start with a '---' frontmatter line")
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            fm = "\n".join(lines[1:i])
            body = "\n".join(lines[i + 1:])
            return fm, body, i + 2
    raise FrontmatterError("frontmatter is not closed with a second '---' line")


def parse_frontmatter(fm_text: str) -> Dict[str, object]:
    data: Dict[str, object] = {}
    current_map: Optional[Dict[str, str]] = None
    for lineno, raw in enumerate(fm_text.splitlines(), start=2):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indented = raw[0] in (" ", "\t")
        line = raw.strip()
        if ":" not in line:
            raise FrontmatterError(f"line {lineno}: expected 'key: value', got {raw!r}")
        key, _, value = line.partition(":")
        key = key.strip()
        if indented:
            if current_map is None:
                raise FrontmatterError(f"line {lineno}: indented key {key!r} outside a mapping")
            if value.strip() == "":
                raise FrontmatterError(f"line {lineno}: nested mappings deeper than one level are not supported")
            current_map[key] = _unquote(value)
            continue
        if key in data:
            raise FrontmatterError(f"line {lineno}: duplicate key {key!r}")
        if value.strip() == "":
            current_map = {}
            data[key] = current_map
        else:
            current_map = None
            v = value.strip()
            if v.startswith(("|", ">")):
                raise FrontmatterError(f"line {lineno}: block scalars are not supported; use a single line")
            data[key] = _unquote(v)
    return data


def load_skill(skill_dir: Path) -> Skill:
    text = (skill_dir / SKILL_FILE).read_text(encoding="utf-8")
    fm_text, body, start = split_frontmatter(text)
    return Skill(path=skill_dir, frontmatter=parse_frontmatter(fm_text), body=body, body_start_line=start)


def find_skill_dirs(paths: Optional[List[Path]] = None) -> List[Path]:
    """Every directory containing a SKILL.md under the given paths (default: repo skill roots)."""
    if not paths:
        paths = [REPO_ROOT / r for r in SKILL_ROOTS]
    found = []
    for base in paths:
        base = Path(base)
        if (base / SKILL_FILE).is_file():
            found.append(base)
            continue
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "node_modules")
            if SKILL_FILE in files:
                found.append(Path(root))
    return sorted(set(found))


def iter_text_files(skill_dir: Path) -> Iterator[Path]:
    """All files in a skill directory that we can read as text."""
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = sorted(d for d in dirs if d != "node_modules")
        for f in sorted(files):
            p = Path(root) / f
            try:
                p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            yield p


@dataclass
class Finding:
    level: str      # "error" | "warning"
    rule: str
    message: str
    file: str = ""
    line: int = 0

    def format(self) -> str:
        loc = self.file + (f":{self.line}" if self.line else "")
        return f"  {self.level.upper():7} {self.rule:22} {loc}  {self.message}"


@dataclass
class Report:
    skill: str
    findings: List[Finding] = field(default_factory=list)

    def add(self, level: str, rule: str, message: str, file: str = "", line: int = 0) -> None:
        self.findings.append(Finding(level, rule, message, file, line))

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if f.level == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.level == "warning")


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()
