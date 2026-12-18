#!/usr/bin/env python3
"""Catch hallucinated, typosquatted or brand-new dependencies before installing them (slopsquatting defence).

Parses requirements*.txt, pyproject.toml (PEP 621 dependencies and optional-dependencies, PEP 735
dependency-groups, Poetry dependency tables; extras and markers are stripped - tomllib on Python 3.11+, a
small built-in parser on 3.10), package.json, or a list of names.
Offline checks (default): near-miss names of popular packages (edit distance <= 2 or same after
normalisation), suspicious affixes on popular names. Online checks (--online): the package must exist on PyPI
or npm; packages younger than --min-age-days or with very few releases are flagged.

Usage: python check_deps.py FILE [FILE ...] [--online] [--min-age-days 90] [--json]
       python check_deps.py --names pypi:reqeusts npm:expresss
Exit codes: 0 = no high findings, 1 = high findings (missing package or likely typosquat), 2 = usage error.
Network (only with --online): GET https://pypi.org/pypi/<name>/json and https://registry.npmjs.org/<name>.
"""

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
POPULAR = json.loads((HERE.parent / "assets" / "popular.json").read_text(encoding="utf-8"))
AFFIXES = ("-python", "python-", "py-", "-py", "-utils", "-util", "-tools", "-sdk", "-api", "-lib", "-dev",
           "-official", "-pro", "-plus", "-core2", "2", "3", "-cli", "-ai", "-js", "js-", "-node", "node-")


def norm(name, eco):
    name = name.strip().lower()
    return re.sub(r"[-_.]+", "-", name) if eco == "pypi" else name


def edit_distance(a, b, cap=3):
    """Optimal string alignment distance (insert/delete/substitute/adjacent transposition)."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


# ------------------------------------------------------------------ parsing
REQ_LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_TOML_STR = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'([^\'\n]*)\'')
_POETRY_TABLE = re.compile(r"tool\.poetry\.(?:(?:dev-)?dependencies|group\.[^.]+\.dependencies)")


def _scan_value(value):
    """Return (value without comments, bracket depth) for a TOML value fragment (strings respected)."""
    out, depth, i, quote = [], 0, 0, None
    while i < len(value):
        c = value[i]
        if quote:
            out.append(c)
            if c == "\\" and quote == '"' and i + 1 < len(value):
                out.append(value[i + 1])
                i += 1
            elif c == quote or c == "\n":
                quote = None
        elif c in "\"'":
            quote = c
            out.append(c)
        elif c == "#":
            while i < len(value) and value[i] != "\n":
                i += 1
            continue
        else:
            depth += (c in "[{") - (c in "]}")
            out.append(c)
        i += 1
    return "".join(out), depth


def _toml_fallback(text):
    """Minimal TOML reader for Python 3.10 (no tomllib): {table: {key: raw value}}, multi-line arrays joined."""
    tables, table, lines, li = {}, "", text.splitlines(), 0
    while li < len(lines):
        line = lines[li].strip()
        li += 1
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^\[\[?\s*([^\[\]]+?)\s*\]\]?\s*(?:#.*)?$", line)
        if m:
            table = ".".join(part.strip().strip("\"'") for part in m.group(1).split("."))
            continue
        m = re.match(r"^(\"[^\"]*\"|'[^']*'|[A-Za-z0-9_.-]+)\s*=\s*(.*)$", line)
        if not m:
            continue
        buf, depth = _scan_value(m.group(2))
        while depth > 0 and li < len(lines):
            more, d = _scan_value(lines[li])
            buf, depth = buf + "\n" + more, depth + d
            li += 1
        tables.setdefault(table, {})[m.group(1).strip("\"'")] = buf
    return tables


def _req_name(spec):
    """Distribution name from a PEP 508 string: drops extras [..], version specifiers, markers ; and URLs @."""
    m = REQ_LINE.match(spec) if isinstance(spec, str) else None
    return m.group(1) if m else None


def parse_pyproject(text, use_tomllib=None):
    """Dependency names from pyproject.toml text (use_tomllib=False forces the 3.10 fallback parser)."""
    names = []
    if use_tomllib is None:
        use_tomllib = sys.version_info >= (3, 11)
    if use_tomllib:
        import tomllib  # Python 3.11+

        data = tomllib.loads(text)
        project = data.get("project") or {}
        specs = list(project.get("dependencies") or [])
        for group in (project.get("optional-dependencies") or {}).values():
            specs += list(group or [])
        for group in (data.get("dependency-groups") or {}).values():
            specs += [x for x in (group or []) if isinstance(x, str)]  # skip {include-group = ...}
        poetry = (data.get("tool") or {}).get("poetry") or {}
        tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
        tables += [(g or {}).get("dependencies") for g in (poetry.get("group") or {}).values()]
        for t in tables:
            names += [k for k in (t or {}) if k.lower() != "python"]
    else:
        tables = _toml_fallback(text)
        raws = [tables.get("project", {}).get("dependencies", "")]
        raws += list(tables.get("project.optional-dependencies", {}).values())
        raws += list(tables.get("dependency-groups", {}).values())
        specs = []
        for raw in raws:
            # strings inside inline tables ({include-group = "x"}) are not requirements
            raw = re.sub(r"\{[^{}]*\}", "", raw)
            specs += [a or b for a, b in _TOML_STR.findall(raw)]
        for name, t in tables.items():
            if _POETRY_TABLE.fullmatch(name):
                names += [k for k in t if k.lower() != "python"]
    names = [n for n in map(_req_name, specs) if n] + names
    return names


def parse_file(path):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.name == "package.json":
        data = json.loads(text)
        names = []
        for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            names += list((data.get(key) or {}).keys())
        return [("npm", n) for n in names]
    if p.suffix == ".toml":
        return [("pypi", n) for n in parse_pyproject(text)]
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "git+", "http:", "https:", "./", "../")):
            continue
        m = REQ_LINE.match(line)
        if m:
            out.append(("pypi", m.group(1)))
    return out


# ------------------------------------------------------------------ checks
def offline_findings(eco, name):
    n = norm(name, eco)
    popular = [norm(x, eco) for x in POPULAR.get(eco, [])]
    if n in popular:
        return []
    out = []
    bare = n.split("/")[-1]
    for pop in popular:
        pbare = pop.split("/")[-1]
        d = edit_distance(bare, pbare)
        if (d == 1 and len(pbare) >= 4) or (d == 2 and len(pbare) >= 7):
            out.append(("high", "typosquat", f"{name!r} is {d} edit(s) from popular {pop!r}"))
            break
        if bare.replace("-", "") == pbare.replace("-", ""):
            out.append(("high", "typosquat", f"{name!r} differs from popular {pop!r} only by separators"))
            break
        if any(bare in (pbare + a, a + pbare) for a in AFFIXES):
            out.append(("medium", "affix", f"{name!r} looks like popular {pop!r} with an extra affix; verify the publisher"))
            break
    return out


def fetch_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "aiforge-dependency-check", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def online_findings(eco, name, min_age_days, fetch=fetch_json, today=None):
    today = today or dt.datetime.now(dt.timezone.utc)
    if eco == "pypi":
        data = fetch(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
        if data is None:
            return [("high", "not-found", f"{name!r} does not exist on PyPI (hallucinated? do not install)")]
        times = [f["upload_time_iso_8601"] for files in data.get("releases", {}).values() for f in files
                 if f.get("upload_time_iso_8601")]
        releases = len([v for v, files in data.get("releases", {}).items() if files])
    else:
        data = fetch("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@").replace("/", "%2F"))
        if data is None:
            return [("high", "not-found", f"{name!r} does not exist on npm (hallucinated? do not install)")]
        created = (data.get("time") or {}).get("created")
        times = [created] if created else []
        releases = len(data.get("versions") or {})
    out = []
    if times:
        first = min(dt.datetime.fromisoformat(t.replace("Z", "+00:00")) for t in times)
        age = (today - first).days
        if age < min_age_days:
            out.append(("medium", "new-package", f"{name!r} first published {age} day(s) ago; verify before use"))
    if releases <= 1:
        out.append(("low", "few-releases", f"{name!r} has {releases} release(s)"))
    return out


def check(deps, online=False, min_age_days=90, fetch=fetch_json):
    results = []
    for eco, name in deps:
        f = offline_findings(eco, name)
        if online:
            try:
                f += online_findings(eco, name, min_age_days, fetch)
            except (urllib.error.URLError, OSError, ValueError) as e:
                f.append(("low", "lookup-failed", f"could not check {name!r}: {e}"))
        results.append({"ecosystem": eco, "name": name, "findings": [dict(zip(("severity", "rule", "detail"), x)) for x in f]})
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description="Detect hallucinated/typosquatted dependencies.")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--names", nargs="*", default=[], help="ecosystem:name pairs, e.g. pypi:reqeusts npm:expresss")
    ap.add_argument("--online", action="store_true", help="check existence and age on PyPI/npm (network)")
    ap.add_argument("--min-age-days", type=int, default=90)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    deps = []
    try:
        for f in a.files:
            deps += parse_file(f)
        for pair in a.names:
            eco, _, name = pair.partition(":")
            if eco not in ("pypi", "npm") or not name:
                raise ValueError(f"bad --names entry {pair!r} (use pypi:name or npm:name)")
            deps.append((eco, name))
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not deps:
        print("error: no dependencies found", file=sys.stderr)
        return 2
    results = check(deps, a.online, a.min_age_days)
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            for f in r["findings"]:
                print(f"{f['severity'].upper():6} {f['rule']:14} {r['ecosystem']}:{r['name']}  {f['detail']}")
        flagged = sum(bool(r["findings"]) for r in results)
        print(f"\n{len(results)} dependency(ies) checked{' online' if a.online else ' offline'}, {flagged} flagged")
        if not a.online:
            print("tip: add --online to confirm each package exists and isn't brand new")
    return 1 if any(f["severity"] == "high" for r in results for f in r["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
