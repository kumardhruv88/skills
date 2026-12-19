#!/usr/bin/env python3
"""skillctl release: check version consistency and build reproducible release artefacts.

The library version lives in VERSION (semver). A release is a `vX.Y.Z` tag on a commit where:
  * VERSION, package.json and the MCP server's SERVER_INFO agree;
  * CHANGELOG.md has a `## [X.Y.Z] - YYYY-MM-DD` section.
The release workflow (.github/workflows/release.yml) runs `check --tag`, `build` and `notes`, then signs
the artefacts with a GitHub build-provenance attestation (Sigstore, free for public repos).

Usage:
    python tools/skillctl/release.py check [--tag v1.2.3]   # exit 1 on any mismatch
    python tools/skillctl/release.py build [--out dist]     # zip + SHA256SUMS, byte-for-byte reproducible
    python tools/skillctl/release.py notes [--version X]    # print the changelog section for a version

Verify a downloaded release:
    sha256sum -c SHA256SUMS
    gh attestation verify aiforge-skills-X.Y.Z.zip --repo kumardhruv88/skills
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO_ROOT, is_ignored  # noqa: E402

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")
HEADING = re.compile(r"^## \[(?P<v>[^\]]+)\](?: - (?P<d>\d{4}-\d{2}-\d{2}))?\s*$")
MCP_VERSION = re.compile(r'SERVER_INFO\s*=\s*\{[^}]*"version":\s*"([^"]+)"')
PACKAGE_NAME = "aiforge-skills"
# What a release bundle carries: the skills, the installer and MCP server, the catalogue, and the legal files.
BUNDLE_DIRS = ("skills", "tools/skillctl", "tools/mcp", "registry")
BUNDLE_FILES = ("VERSION", "CHANGELOG.md", "README.md", "LICENSE", "NOTICE.md", "SECURITY.md")
BUNDLE_EXCLUDE = ("tools/skillctl/tests/",)
ZIP_DATE = (2020, 1, 1, 0, 0, 0)  # fixed timestamp, so the same commit always gives the same bytes


def read_version(root: Path = REPO_ROOT) -> str:
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def changelog_sections(text: str) -> dict:
    """Map version -> (date or None, body) for every `## [version] - date` heading."""
    out, cur, date, body = {}, None, None, []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            if cur is not None:
                out[cur] = (date, "\n".join(body).strip())
            cur, date, body = m.group("v"), m.group("d"), []
        elif cur is not None:
            if re.match(r"^\[[^\]]+\]:\s", line):  # link reference definitions at the end
                continue
            body.append(line)
    if cur is not None:
        out[cur] = (date, "\n".join(body).strip())
    return out


def check(root: Path = REPO_ROOT, tag: Optional[str] = None) -> List[str]:
    """Return a list of problems (empty when the release metadata is consistent)."""
    problems: List[str] = []
    try:
        version = read_version(root)
    except OSError as e:
        return [f"VERSION: cannot read ({e})"]
    if not SEMVER.match(version):
        problems.append(f"VERSION: {version!r} is not semantic versioning (X.Y.Z)")
    try:
        pkg = json.loads((root / "package.json").read_text(encoding="utf-8")).get("version")
        if pkg != version:
            problems.append(f"package.json: version {pkg!r} != VERSION {version!r}")
    except (OSError, ValueError) as e:
        problems.append(f"package.json: cannot read ({e})")
    try:
        m = MCP_VERSION.search((root / "tools/mcp/aiforge_mcp.py").read_text(encoding="utf-8"))
        if not m or m.group(1) != version:
            problems.append(f"tools/mcp/aiforge_mcp.py: SERVER_INFO version {m.group(1) if m else None!r} "
                            f"!= VERSION {version!r}")
    except OSError as e:
        problems.append(f"tools/mcp/aiforge_mcp.py: cannot read ({e})")
    try:
        sections = changelog_sections((root / "CHANGELOG.md").read_text(encoding="utf-8"))
        if version not in sections:
            problems.append(f"CHANGELOG.md: no '## [{version}] - YYYY-MM-DD' section")
        elif not sections[version][0]:
            problems.append(f"CHANGELOG.md: section [{version}] has no release date")
        elif not sections[version][1]:
            problems.append(f"CHANGELOG.md: section [{version}] is empty")
    except OSError as e:
        problems.append(f"CHANGELOG.md: cannot read ({e})")
    if tag is not None and tag != f"v{version}":
        problems.append(f"tag {tag!r} != 'v{version}' (bump VERSION or retag)")
    return problems


def bundle_files(root: Path = REPO_ROOT) -> List[str]:
    """POSIX relative paths to ship, sorted. Uses `git ls-files` (tracked plus untracked-but-not-ignored) so
    git-ignored local files never leak into a release; falls back to walking the tree when git is unavailable (e.g. a source zip)."""
    paths: List[str]
    try:
        res = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *BUNDLE_DIRS, *BUNDLE_FILES], cwd=root,
                             capture_output=True, check=True)
        paths = [p for p in res.stdout.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        paths = [f for f in BUNDLE_FILES if (root / f).is_file()]
        for d in BUNDLE_DIRS:
            paths += [p.relative_to(root).as_posix() for p in (root / d).rglob("*") if p.is_file()]
    keep = []
    for p in paths:
        if any(p.startswith(x) for x in BUNDLE_EXCLUDE) or any(is_ignored(part) for part in p.split("/")):
            continue
        if (root / p).is_file():  # tracked but deleted in the working tree
            keep.append(p)
    return sorted(set(keep))


def lf_paths(root: Path, paths: List[str]) -> set:
    """Paths whose .gitattributes say `eol=lf`. Their CRLFs are normalised in the bundle, so a Windows
    working copy with stray CRLF line endings builds the same bytes as a Linux CI checkout."""
    if not paths:
        return set()
    try:
        res = subprocess.run(["git", "check-attr", "-z", "--stdin", "text", "eol"], cwd=root, check=True,
                             input="\0".join(paths).encode("utf-8") + b"\0", capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        return set()
    f = res.stdout.decode("utf-8").split("\0")
    attrs: dict = {}
    for k in range(0, len(f) - 2, 3):
        attrs.setdefault(f[k], {})[f[k + 1]] = f[k + 2]
    # `-text` files (e.g. CRLF test fixtures) keep their bytes even though they inherit eol=lf
    return {p for p, a in attrs.items() if a.get("eol") == "lf" and a.get("text") != "unset"}


def build(root: Path = REPO_ROOT, out: Optional[Path] = None) -> List[Path]:
    """Write <out>/aiforge-skills-<version>.zip and <out>/SHA256SUMS; return their paths."""
    version = read_version(root)
    out = (out or root / "dist").resolve()
    out.mkdir(parents=True, exist_ok=True)
    prefix = f"{PACKAGE_NAME}-{version}"
    zpath = out / f"{prefix}.zip"
    files = bundle_files(root)
    if not any(f.startswith("skills/") for f in files):
        raise SystemExit("release: no skills found to bundle")
    to_lf = lf_paths(root, files)
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            info = zipfile.ZipInfo(f"{prefix}/{rel}", date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3  # unix, so the mode bits are honoured on extraction
            data = (root / rel).read_bytes()
            if rel in to_lf and b"\0" not in data[:8192]:
                data = data.replace(b"\r\n", b"\n")
            z.writestr(info, data)
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    sums = out / "SHA256SUMS"
    sums.write_text(f"{digest}  {zpath.name}\n", encoding="utf-8", newline="\n")
    return [zpath, sums]


def notes(root: Path = REPO_ROOT, version: Optional[str] = None) -> str:
    version = version or read_version(root)
    sections = changelog_sections((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    if version not in sections:
        raise SystemExit(f"release: CHANGELOG.md has no section for {version}")
    body = sections[version][1]
    return (f"{body}\n\n### Verify this release\n\n```bash\nsha256sum -c SHA256SUMS\n"
            f"gh attestation verify {PACKAGE_NAME}-{version}.zip --repo kumardhruv88/skills\n```\n")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Release checks and reproducible artefacts for AIFORGE.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="VERSION, package.json, MCP server and CHANGELOG agree")
    c.add_argument("--tag", help="the git tag being released, e.g. v1.0.0")
    c.add_argument("--json", action="store_true")
    b = sub.add_parser("build", help="write the release zip and SHA256SUMS")
    b.add_argument("--out", type=Path, default=None, help="output folder (default: dist/)")
    b.add_argument("--json", action="store_true")
    n = sub.add_parser("notes", help="print release notes from CHANGELOG.md")
    n.add_argument("--version", default=None)
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0

    if args.cmd == "check":
        problems = check(tag=args.tag)
        if args.json:
            print(json.dumps({"version": read_version() if (REPO_ROOT / "VERSION").is_file() else None,
                              "ok": not problems, "problems": problems}, indent=2))
        else:
            for p in problems:
                print(f"error: {p}")
            if not problems:
                print(f"release metadata is consistent (version {read_version()})")
        return 1 if problems else 0
    if args.cmd == "build":
        problems = check()
        if problems:
            for p in problems:
                print(f"error: {p}", file=sys.stderr)
            return 1
        paths = build(out=args.out)
        if args.json:
            print(json.dumps({"files": [str(p) for p in paths],
                              "sha256": paths[1].read_text(encoding="utf-8").split()[0]}, indent=2))
        else:
            for p in paths:
                print(f"wrote {p}")
        return 0
    try:
        sys.stdout.write(notes(version=args.version))
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
