#!/usr/bin/env python3
"""skillctl marketplace: generate .claude-plugin/marketplace.json so Claude Code can install AIFORGE as plugins.

Claude Code discovers plugin skills one level deep (`<dir>/<name>/SKILL.md`), and this repo nests skills by
domain (`skills/<domain>/<name>/SKILL.md`). So the marketplace lists:
  * one plugin per domain that has skills, whose source is the domain folder and whose `skills` path is
    the folder itself ("./"), e.g. `aiforge-ai-security` -> skills appear as `aiforge-ai-security:<skill>`;
  * one `aiforge` plugin with every skill, sourced at the repository root with one `skills` path per domain.
No plugin.json is needed: a marketplace entry without one is its own manifest.

Usage:
    python tools/skillctl/marketplace.py           # write .claude-plugin/marketplace.json
    python tools/skillctl/marketplace.py --check   # exit 1 if the committed file is stale (used in CI)

Install (Claude Code):
    claude plugin marketplace add kumardhruv88/skills
    claude plugin install aiforge-ai-security@aiforge      # one domain
    claude plugin install aiforge@aiforge                  # everything

Output is deterministic (sorted, no timestamps) so --check is reliable.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO_ROOT, FrontmatterError, find_skill_dirs, load_skill  # noqa: E402

OUT_PATH = REPO_ROOT / ".claude-plugin" / "marketplace.json"
MARKETPLACE = "aiforge"
OWNER = "kumardhruv88"
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def domain_slug(domain: str) -> str:
    """'11-ai-security' -> 'ai-security'."""
    return re.sub(r"^\d+-", "", domain)


def domain_summary(domain_dir: Path) -> str:
    """First prose line of the domain README (the line after the '# title')."""
    readme = domain_dir / "README.md"
    if readme.is_file():
        for line in readme.read_text(encoding="utf-8").splitlines()[1:]:
            line = line.strip()
            if line and not line.startswith("#"):
                return line
    return ""


def build() -> dict:
    domains: dict[str, list[str]] = {}
    for skill_dir in find_skill_dirs():
        try:
            load_skill(skill_dir)
        except FrontmatterError as e:
            raise SystemExit(f"error: {skill_dir}: {e}")
        domains.setdefault(skill_dir.parent.name, []).append(skill_dir.name)

    plugins = []
    total = sum(len(v) for v in domains.values())
    plugins.append({
        "name": MARKETPLACE,
        "source": "./",
        "description": f"All {total} AIFORGE AI engineering skills in one plugin.",
        "category": "development",
        "skills": [f"./skills/{d}/" for d in sorted(domains)],
    })
    for d in sorted(domains):
        name = f"{MARKETPLACE}-{domain_slug(d)}"
        if not NAME_RE.match(name):
            raise SystemExit(f"error: domain folder {d!r} gives an invalid plugin name {name!r}")
        n = len(domains[d])
        summary = domain_summary(REPO_ROOT / "skills" / d)
        desc = f"{n} skill{'s' if n != 1 else ''}: " + ", ".join(sorted(domains[d]))
        plugins.append({
            "name": name,
            "source": f"./skills/{d}/",
            "description": (summary + " " if summary else "") + f"({desc})",
            "category": "development",
            "skills": ["./"],
        })
    return {
        "name": MARKETPLACE,
        "owner": {"name": OWNER},
        "metadata": {"description": "AIFORGE: tested, free and open-source AI engineering skills for coding agents."},
        "plugins": plugins,
    }


def render(doc: dict) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the Claude Code plugin marketplace file.")
    ap.add_argument("--check", action="store_true", help="exit 1 if the committed file is stale")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    text = render(build())
    rel = OUT_PATH.relative_to(REPO_ROOT).as_posix()
    if a.check:
        current = OUT_PATH.read_text(encoding="utf-8") if OUT_PATH.is_file() else None
        if current != text:
            print(f"{rel} is stale: run python tools/skillctl/marketplace.py", file=sys.stderr)
            return 1
        print(f"{rel} is up to date")
        return 0
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"wrote {rel} ({len(build()['plugins'])} plugins)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
