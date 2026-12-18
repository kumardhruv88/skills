#!/usr/bin/env python3
"""skillctl index: generate registry/index.json, the machine-readable catalogue of every skill.

Each entry carries discovery fields (domain, type, tags, description) and a sha256 checksum over the
skill's installable files (everything except evals/), which the installer verifies.

Usage:
    python tools/skillctl/index.py           # write registry/index.json
    python tools/skillctl/index.py --check   # exit 1 if the committed index is stale (used in CI)

Output is deterministic (sorted, no timestamps) so --check is reliable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO_ROOT, FrontmatterError, find_skill_dirs, is_ignored, load_skill, rel  # noqa: E402

INDEX_PATH = REPO_ROOT / "registry" / "index.json"
EXCLUDED_DIRS = {"evals"}  # plus common.IGNORE, which the installer also skips
SCHEMA_VERSION = 1


def installable_files(skill_dir: Path) -> List[Path]:
    """Installable files, ordered by case-sensitive POSIX relative path so checksums match on every OS
    (Windows sorts paths case-insensitively, Linux does not)."""
    files = []
    for p in sorted(skill_dir.rglob("*"), key=lambda q: q.relative_to(skill_dir).as_posix()):
        if not p.is_file():
            continue
        parts = p.relative_to(skill_dir).parts
        if any(part in EXCLUDED_DIRS for part in parts[:-1]) or any(is_ignored(part) for part in parts):
            continue
        files.append(p)
    return files


def skill_checksum(skill_dir: Path) -> str:
    """sha256 over (relative path, content) of installable files; CRLF normalised to LF."""
    h = hashlib.sha256()
    for p in installable_files(skill_dir):
        h.update(p.relative_to(skill_dir).as_posix().encode("utf-8") + b"\0")
        data = p.read_bytes()
        if b"\0" not in data[:4096]:
            data = data.replace(b"\r\n", b"\n")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()


def build_index() -> Dict[str, object]:
    skills = []
    for d in find_skill_dirs():
        try:
            s = load_skill(d)
        except FrontmatterError as e:
            raise SystemExit(f"cannot index {rel(d)}: {e} (run lint)")
        meta = s.metadata
        skills.append({
            "name": s.name,
            "path": rel(d),
            "domain": meta.get("domain", ""),
            "type": meta.get("type", ""),
            "tier": meta.get("tier", ""),
            "hardware": meta.get("hardware", ""),
            "tags": sorted(t.strip() for t in meta.get("tags", "").split(",") if t.strip()),
            "requires": sorted(t.strip() for t in meta.get("requires", "").split(",") if t.strip()),
            "owasp_llm": sorted(t.strip() for t in meta.get("owasp-llm", "").split(",") if t.strip()),
            "owasp_agentic": sorted(t.strip() for t in meta.get("owasp-agentic", "").split(",") if t.strip()),
            "atlas": sorted(t.strip() for t in meta.get("atlas", "").split(",") if t.strip()),
            "version": meta.get("version", ""),
            "verified": meta.get("verified", ""),
            "description": s.frontmatter.get("description", ""),
            "files": len(installable_files(d)),
            "sha256": skill_checksum(d),
        })
    names = [s["name"] for s in skills]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise SystemExit(f"duplicate skill names: {', '.join(dupes)}")
    missing = sorted({f"{s['name']} -> {r}" for s in skills for r in s["requires"] if r not in names})
    if missing:
        raise SystemExit(f"unknown required skills: {', '.join(missing)}")
    return {"schema": SCHEMA_VERSION, "repo": "kumardhruv88/skills", "count": len(skills),
            "skills": sorted(skills, key=lambda s: (s["domain"], s["name"]))}


def render(index: Dict[str, object]) -> str:
    return json.dumps(index, indent=2, ensure_ascii=False) + "\n"


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="Generate or check registry/index.json")
    ap.add_argument("--check", action="store_true", help="fail if the committed index is out of date")
    args = ap.parse_args(argv)
    fresh = render(build_index())
    if args.check:
        current = INDEX_PATH.read_text(encoding="utf-8").replace("\r\n", "\n") if INDEX_PATH.exists() else ""
        if current != fresh:
            print("registry/index.json is stale: run `python tools/skillctl/index.py` and commit the result")
            return 1
        print("registry/index.json is up to date")
        return 0
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(fresh, encoding="utf-8", newline="\n")
    print(f"wrote {rel(INDEX_PATH)} ({json.loads(fresh)['count']} skills)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
