#!/usr/bin/env python3
"""skillctl install: install skills from this repo into your coding agent. Windows, macOS, Linux.

Standard library only (Python 3.10+). Never executes any skill script. Verifies each skill against the
checksums in registry/index.json before installing.

Examples:
    python tools/skillctl/install.py --list
    python tools/skillctl/install.py --list --pack ai-security
    python tools/skillctl/install.py --agent claude --pack 11-ai-security
    python tools/skillctl/install.py --agent claude --agent agents --skill rag-golden-dataset
    python tools/skillctl/install.py --agent claude --scope user --tag security
    python tools/skillctl/install.py --target ./somewhere/skills --all --dry-run
    python tools/skillctl/install.py --agent claude --uninstall --all

Scopes: "project" installs into the current directory (or --project-dir); "user" into your home directory.
Existing folders that this installer did not create are never overwritten (unless --force).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from banner import show as show_banner  # noqa: E402
from index import skill_checksum  # noqa: E402

DEFAULT_SOURCE = HERE.parents[1]
MANIFEST = ".ai-eng-skills.json"
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
IGNORE_ALWAYS = ("__pycache__", "*.pyc", "node_modules", ".DS_Store")


class InstallError(Exception):
    pass


def load_agents() -> Dict[str, Dict[str, str]]:
    return json.loads((HERE / "agents.json").read_text(encoding="utf-8"))["agents"]


def load_index(source: Path) -> List[dict]:
    path = source / "registry" / "index.json"
    if not path.is_file():
        raise InstallError(f"registry index not found at {path}; run tools/skillctl/index.py")
    return json.loads(path.read_text(encoding="utf-8"))["skills"]


def select(skills: List[dict], names: List[str], packs: List[str], tags: List[str], all_: bool) -> List[dict]:
    if all_:
        return list(skills)
    chosen = {}
    by_name = {s["name"]: s for s in skills}
    for n in names:
        if n not in by_name:
            raise InstallError(f"unknown skill {n!r} (use --list)")
        chosen[n] = by_name[n]
    for p in packs:
        p = p.lower()
        matched = [s for s in skills if s["domain"] == p or s["domain"].split("-", 1)[-1] == p]
        if not matched:
            raise InstallError(f"no skills in pack {p!r} (use --list)")
        chosen.update({s["name"]: s for s in matched})
    for t in tags:
        chosen.update({s["name"]: s for s in skills if t.lower() in s["tags"]})
    return sorted(with_requirements(chosen, by_name).values(), key=lambda s: (s["domain"], s["name"]))


def with_requirements(chosen: Dict[str, dict], by_name: Dict[str, dict]) -> Dict[str, dict]:
    """Add skills listed in metadata.requires, transitively (a skill may reuse another skill's scripts)."""
    queue = list(chosen.values())
    while queue:
        s = queue.pop()
        for req in s.get("requires", []):
            if req not in by_name:
                raise InstallError(f"{s['name']} requires unknown skill {req!r}")
            if req not in chosen:
                chosen[req] = by_name[req]
                queue.append(by_name[req])
    return chosen


def target_dirs(args, agents: Dict[str, Dict[str, str]]) -> List[Path]:
    targets = []
    if args.target:
        targets.append(Path(args.target).expanduser())
    base = Path.home() if args.scope == "user" else Path(args.project_dir).expanduser()
    for a in args.agent or []:
        if a not in agents:
            raise InstallError(f"unknown agent {a!r}; choose from: {', '.join(sorted(agents))}")
        targets.append(base / agents[a][args.scope])
    unique = []
    for t in targets:
        r = t.resolve()
        if r not in [u.resolve() for u in unique]:
            unique.append(t)
    return unique


def read_manifest(target: Path) -> Dict[str, dict]:
    p = target / MANIFEST
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("installed", {})
        except (json.JSONDecodeError, OSError):
            raise InstallError(f"corrupt manifest {p}; fix or delete it")
    return {}


def write_manifest(target: Path, installed: Dict[str, dict]) -> None:
    p = target / MANIFEST
    if not installed:
        if p.exists():
            p.unlink()
        return
    p.write_text(json.dumps({"tool": "kumardhruv88/skills installer", "installed": installed},
                            indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _safe_dest(target: Path, name: str) -> Path:
    if not NAME_RE.match(name):
        raise InstallError(f"refusing unsafe skill name {name!r}")
    dest = (target / name).resolve()
    if dest.parent != target.resolve():
        raise InstallError(f"refusing path outside target: {dest}")
    return dest


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def install(source: Path, target: Path, skills: List[dict], *, link: bool = False, with_evals: bool = False,
            force: bool = False, verify: bool = True, dry_run: bool = False, log=print) -> int:
    installed = read_manifest(target)
    changes = 0
    for s in skills:
        src = (source / s["path"]).resolve()
        if not (src / "SKILL.md").is_file():
            raise InstallError(f"skill source missing: {src}")
        if verify and skill_checksum(src) != s["sha256"]:
            raise InstallError(f"checksum mismatch for {s['name']}: files differ from registry/index.json "
                               f"(re-run index.py if you edited it, or use --no-verify)")
        dest = _safe_dest(target, s["name"])
        managed = s["name"] in installed
        if dest.exists() or dest.is_symlink():
            if not managed and not force:
                log(f"  skip     {s['name']}: {dest} exists and was not installed by this tool (use --force)")
                continue
        action = "update" if (dest.exists() or dest.is_symlink()) else "install"
        mode = "link" if link else "copy"
        log(f"  {action:8} {s['name']} -> {dest} ({mode})")
        changes += 1
        if dry_run:
            continue
        target.mkdir(parents=True, exist_ok=True)
        _remove(dest)
        if link:
            try:
                os.symlink(src, dest, target_is_directory=True)
            except (OSError, NotImplementedError):
                log("           symlink not permitted here; copying instead")
                mode = "copy"
        if mode == "copy":
            ignore = IGNORE_ALWAYS if with_evals else IGNORE_ALWAYS + ("evals",)
            shutil.copytree(src, dest, ignore=shutil.ignore_patterns(*ignore))
        installed[s["name"]] = {"version": s.get("version", ""), "sha256": s["sha256"], "mode": mode,
                                "source": s["path"]}
        scripts = sorted(p.relative_to(src).as_posix() for p in (src / "scripts").rglob("*")
                         if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc") \
            if (src / "scripts").is_dir() else []
        if scripts:
            log(f"           contains scripts (review before your agent runs them): {', '.join(scripts)}")
    if not dry_run:
        write_manifest(target, installed)
    return changes


def uninstall(target: Path, names: Optional[List[str]], *, dry_run: bool = False, log=print) -> int:
    installed = read_manifest(target)
    to_remove = list(installed) if names is None else [n for n in names if n in installed]
    for n in names or []:
        if n not in installed:
            log(f"  skip     {n}: not installed by this tool in {target}")
    for n in to_remove:
        dest = _safe_dest(target, n)
        log(f"  remove   {n} <- {dest}")
        if not dry_run:
            _remove(dest)
            installed.pop(n, None)
    if not dry_run:
        write_manifest(target, installed)
    return len(to_remove)


def print_list(skills: List[dict]) -> None:
    if not skills:
        print("no skills match")
        return
    width = max(len(s["name"]) for s in skills)
    domain = None
    for s in skills:
        if s["domain"] != domain:
            domain = s["domain"]
            print(f"\n{domain}")
        print(f"  {s['name']:<{width}}  {s['type']:<10} {s['tier']:<6} {s['hardware']:<8} {', '.join(s['tags'])}")
    print(f"\n{len(skills)} skill(s)")


def main(argv: Optional[List[str]] = None) -> int:
    agents = load_agents()
    ap = argparse.ArgumentParser(description="Install AI-engineering skills into your coding agent.",
                                 epilog="Agents: " + ", ".join(f"{k} ({v['label']})" for k, v in agents.items()))
    ap.add_argument("--agent", action="append", help="target agent (repeatable)")
    ap.add_argument("--target", help="custom skills directory instead of / in addition to --agent")
    ap.add_argument("--scope", choices=("project", "user"), default="project")
    ap.add_argument("--project-dir", default=".", help="project root for project scope (default: cwd)")
    ap.add_argument("--skill", action="append", default=[], help="skill name (repeatable)")
    ap.add_argument("--pack", action="append", default=[], help="domain, e.g. 11-ai-security or ai-security")
    ap.add_argument("--tag", action="append", default=[], help="tag, e.g. security")
    ap.add_argument("--all", action="store_true", help="every skill (or every managed skill with --uninstall)")
    ap.add_argument("--list", action="store_true", help="list available skills and exit")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--link", action="store_true", help="symlink instead of copy (for contributors)")
    ap.add_argument("--with-evals", action="store_true", help="also copy evals/ folders")
    ap.add_argument("--force", action="store_true", help="overwrite folders not installed by this tool")
    ap.add_argument("--no-verify", action="store_true", help="skip checksum verification")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE), help="repo checkout to install from")
    ap.add_argument("--no-banner", action="store_true", help="don't print the AIFORGE banner")
    args = ap.parse_args(argv)
    if not args.no_banner:
        show_banner()

    try:
        source = Path(args.source).expanduser().resolve()
        skills = load_index(source)
        if args.list:
            chosen = select(skills, args.skill, args.pack, args.tag, False) if (args.skill or args.pack or args.tag) \
                else skills
            print_list(chosen)
            return 0
        targets = target_dirs(args, agents)
        if not targets:
            ap.error("choose --agent and/or --target (see --help for agents)")
        if args.uninstall:
            names = None if args.all else [s["name"] for s in select(skills, args.skill, args.pack, args.tag, False)] \
                + [n for n in args.skill if n not in {s["name"] for s in skills}]
            if names is not None and not names:
                ap.error("choose --skill/--pack/--tag or --all")
            for t in targets:
                print(f"{'[dry-run] ' if args.dry_run else ''}uninstall from {t}")
                uninstall(t, names, dry_run=args.dry_run)
            return 0
        chosen = select(skills, args.skill, args.pack, args.tag, args.all)
        if not chosen:
            ap.error("choose --skill, --pack, --tag or --all (see --list)")
        for t in targets:
            print(f"{'[dry-run] ' if args.dry_run else ''}install into {t}")
            install(source, t, chosen, link=args.link, with_evals=args.with_evals, force=args.force,
                    verify=not args.no_verify, dry_run=args.dry_run)
        print("\nDone. Restart your agent (or start a new session) so it picks up the skills.")
        return 0
    except InstallError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
