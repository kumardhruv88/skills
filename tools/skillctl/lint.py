#!/usr/bin/env python3
"""skillctl lint: validate skills against the Agent Skills spec and this repo's house style.

Usage:
    python tools/skillctl/lint.py                     # lint every skill in the repo
    python tools/skillctl/lint.py skills/08-rag       # lint a domain or a single skill
    python tools/skillctl/lint.py --json PATH         # machine-readable output
    python tools/skillctl/lint.py --strict PATH       # warnings fail too

Exit code: 0 = clean, 1 = errors (or warnings with --strict), 2 = usage problem.
See CONTRIBUTING.md (skill format) for the rules enforced here.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterator, List, Tuple
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    NAME_RE, SPEC_KEYS, FrontmatterError, Report, find_skill_dirs, load_skill, rel,
)

TYPES = {"playbook", "diagnostic", "decision", "review", "workflow"}
TIERS = {"bronze", "silver", "gold"}
HARDWARE = {"cpu", "free-gpu", "multi-gpu"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
DOMAIN_RE = re.compile(r"^\d{2}-[a-z0-9-]+$")

REQUIRED_SECTIONS = ("When to use", "Procedure", "Verification")
RECOMMENDED_SECTIONS = ("When not to use", "Common mistakes", "References")
SECURITY_SECTION = "Security notes"
SECURITY_HINT_TAGS = {"security", "rag", "agents", "mcp", "llm", "voice", "gateway", "data"}

MAX_BODY_LINES = 500
MIN_DESCRIPTION = 40
MIN_EVAL_CASES = 3
# [text](target "title") or [text](<target with spaces>)
LINK_RE = re.compile(r"\[[^\]]*\]\(\s*(<[^>\n]*>|[^)\s]+)")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(`+).+?\1")


def iter_links(text: str) -> Iterator[Tuple[int, str]]:
    """(line number, link target) for markdown links outside fenced code blocks and inline code spans.
    <...> targets are unwrapped and %-escapes decoded."""
    fence = None
    for lineno, line in enumerate(text.splitlines(), start=1):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        for target in LINK_RE.findall(INLINE_CODE_RE.sub("", line)):
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1].strip()
            yield lineno, target


def lint_skill(skill_dir: Path) -> Report:
    report = Report(skill=rel(skill_dir))
    skill_md = rel(skill_dir / "SKILL.md")
    try:
        skill = load_skill(skill_dir)
    except FrontmatterError as e:
        report.add("error", "frontmatter", str(e), skill_md)
        return report
    except UnicodeDecodeError:
        report.add("error", "encoding", "SKILL.md must be UTF-8", skill_md)
        return report

    fm = skill.frontmatter

    # ---- spec: keys -------------------------------------------------------
    for key in fm:
        if key not in SPEC_KEYS:
            report.add("error", "spec-unknown-key",
                       f"top-level key {key!r} is not in the spec; put project data under 'metadata'", skill_md)

    # ---- spec: name -------------------------------------------------------
    name = fm.get("name")
    if not isinstance(name, str) or not name:
        report.add("error", "spec-name", "missing required 'name'", skill_md)
    else:
        if len(name) > 64:
            report.add("error", "spec-name", f"name is {len(name)} chars (max 64)", skill_md)
        if not NAME_RE.match(name):
            report.add("error", "spec-name", "name must be lowercase letters/digits separated by single hyphens", skill_md)
        if name != skill_dir.name:
            report.add("error", "spec-name", f"name {name!r} must equal folder name {skill_dir.name!r}", skill_md)

    # ---- spec: description ------------------------------------------------
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        report.add("error", "spec-description", "missing required 'description'", skill_md)
    else:
        if len(desc) > 1024:
            report.add("error", "spec-description", f"description is {len(desc)} chars (max 1024)", skill_md)
        if len(desc) < MIN_DESCRIPTION:
            report.add("warning", "description-short",
                       "description is very short; say WHAT the skill does and WHEN to use it", skill_md)
        if not re.search(r"\b(use when|use it when|use this when|when the user|use for)\b", desc, re.I):
            report.add("warning", "description-trigger",
                       "description should state when to use the skill (e.g. 'Use when ...')", skill_md)

    comp = fm.get("compatibility")
    if isinstance(comp, str) and len(comp) > 500:
        report.add("error", "spec-compatibility", f"compatibility is {len(comp)} chars (max 500)", skill_md)

    if "metadata" in fm and not isinstance(fm["metadata"], dict):
        report.add("error", "spec-metadata", "metadata must be a mapping of string keys to string values", skill_md)

    # ---- project metadata --------------------------------------------------
    meta = skill.metadata
    parent = skill_dir.parent.name
    in_domain = bool(DOMAIN_RE.match(parent))
    domain = meta.get("domain")
    if in_domain:
        if not domain:
            report.add("error", "meta-domain", "metadata.domain is required", skill_md)
        elif domain != parent:
            report.add("error", "meta-domain", f"metadata.domain {domain!r} must equal parent folder {parent!r}", skill_md)
    for key, allowed in (("type", TYPES), ("tier", TIERS), ("hardware", HARDWARE)):
        val = meta.get(key)
        if val is None:
            report.add("error", f"meta-{key}", f"metadata.{key} is required ({', '.join(sorted(allowed))})", skill_md)
        elif val not in allowed:
            report.add("error", f"meta-{key}", f"metadata.{key} {val!r} not in {sorted(allowed)}", skill_md)
    verified = meta.get("verified")
    if not verified:
        report.add("error", "meta-verified", "metadata.verified (YYYY-MM-DD) is required", skill_md)
    elif not DATE_RE.match(verified):
        report.add("error", "meta-verified", f"metadata.verified {verified!r} must be YYYY-MM-DD", skill_md)
    version = meta.get("version")
    if not version:
        report.add("warning", "meta-version", "metadata.version (semver) is recommended", skill_md)
    elif not SEMVER_RE.match(version):
        report.add("error", "meta-version", f"metadata.version {version!r} must be MAJOR.MINOR.PATCH", skill_md)
    tags = {t.strip() for t in meta.get("tags", "").split(",") if t.strip()}
    if not tags:
        report.add("warning", "meta-tags", "metadata.tags helps discovery (comma-separated)", skill_md)

    # ---- body structure ----------------------------------------------------
    headings = {m.group(1).strip().lower() for m in re.finditer(r"^##\s+(.+?)\s*$", skill.body, re.M)}

    def has(section: str) -> bool:
        s = section.lower()
        return any(h == s or h.startswith(s + " ") or h.startswith(s + "/") for h in headings)

    if not re.search(r"^#\s+\S", skill.body, re.M):
        report.add("warning", "body-title", "body should start with a '# Title' heading", skill_md)
    for section in REQUIRED_SECTIONS:
        if not has(section):
            report.add("error", "body-section", f"missing required section '## {section}'", skill_md)
    for section in RECOMMENDED_SECTIONS:
        if not has(section):
            report.add("warning", "body-section", f"recommended section '## {section}' is missing", skill_md)
    needs_security = (domain or "").startswith("11-") or bool(tags & SECURITY_HINT_TAGS)
    if needs_security and not has(SECURITY_SECTION):
        report.add("error", "body-security",
                   f"skills touching models, data, tools or input need '## {SECURITY_SECTION}' (ADR-0006)", skill_md)
    body_lines = skill.body.count("\n") + 1
    if body_lines > MAX_BODY_LINES:
        report.add("warning", "body-length",
                   f"body is {body_lines} lines; move detail into references/ (target < {MAX_BODY_LINES})", skill_md)

    # ---- relative links resolve -------------------------------------------
    for md in sorted(skill_dir.rglob("*.md")):
        try:
            text = md.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, target in iter_links(text):
            if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
                continue
            path = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if path and not (md.parent / path).exists():
                report.add("error", "broken-link", f"link target not found: {target}", rel(md), lineno)

    # ---- evals --------------------------------------------------------------
    cases_file = skill_dir / "evals" / "cases.yaml"
    if not cases_file.is_file():
        report.add("error", "evals-missing", "evals/cases.yaml is required (see CONTRIBUTING.md)", rel(skill_dir))
    else:
        try:
            text = cases_file.read_text(encoding="utf-8")
        except UnicodeDecodeError as e:
            report.add("error", "encoding", f"cases.yaml must be UTF-8 ({e.reason} at byte {e.start})",
                       rel(cases_file))
            return report
        ids = re.findall(r"^\s*-\s+id:\s*(\S+)", text, re.M)
        if len(ids) < MIN_EVAL_CASES:
            report.add("error", "evals-count", f"{len(ids)} eval cases found; at least {MIN_EVAL_CASES} required",
                       rel(cases_file))
        if len(ids) != len(set(ids)):
            report.add("error", "evals-duplicate-id", "eval case ids must be unique", rel(cases_file))
        m = re.search(r"^skill:\s*(\S+)", text, re.M)
        if not m or m.group(1) != skill_dir.name:
            report.add("error", "evals-skill", f"cases.yaml must declare 'skill: {skill_dir.name}'", rel(cases_file))
        if not re.search(r"type:\s*(contains_any|not_contains|regex|file_exists|command_succeeds|json_schema)", text):
            report.add("warning", "evals-deterministic", "add at least one deterministic check", rel(cases_file))
    return report


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", type=Path, help="skill, domain or repo paths (default: all skills)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = ap.parse_args(argv)

    for p in args.paths:
        if not p.exists():
            print(f"error: path does not exist: {p}", file=sys.stderr)
            return 2
    dirs = find_skill_dirs(args.paths or None)
    if args.paths and not dirs:
        print("error: no SKILL.md found under the given path(s)", file=sys.stderr)
        return 1
    reports = [lint_skill(d) for d in dirs]
    errors = sum(r.errors for r in reports)
    warnings = sum(r.warnings for r in reports)

    if args.json:
        print(json.dumps([{"skill": r.skill, "findings": [f.__dict__ for f in r.findings]} for r in reports], indent=2))
    else:
        for r in reports:
            status = "FAIL" if r.errors else ("WARN" if r.warnings else "ok")
            print(f"[{status:4}] {r.skill}")
            for f in r.findings:
                print(f.format())
        print(f"\n{len(reports)} skill(s) linted: {errors} error(s), {warnings} warning(s)")
    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
