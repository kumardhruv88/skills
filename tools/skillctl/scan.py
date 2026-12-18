#!/usr/bin/env python3
"""skillctl scan: run the skill security scanner over repo skills.

The scanner implementation lives in the skill itself so it ships to users:
skills/00-meta/skill-security-review/scripts/scan_skill.py (single source of truth).

Usage:
    python tools/skillctl/scan.py                    # every skill in the repo
    python tools/skillctl/scan.py skills/11-ai-security
    python tools/skillctl/scan.py --fail-on medium   # stricter gate
    python tools/skillctl/scan.py --json

Exit code: 0 = pass, 1 = findings at/above the --fail-on severity (or no skills under the given
paths), 2 = usage problem.

This repo's skills are first-party, so `scan:allow <rule> <reason>` markers are honoured here
(honor_allow=True) and every suppression is listed. The standalone scanner ignores markers by default
because third-party skills are untrusted.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO_ROOT, find_skill_dirs, rel  # noqa: E402

SCANNER = REPO_ROOT / "skills" / "00-meta" / "skill-security-review" / "scripts" / "scan_skill.py"
SEVERITY = {"info": 0, "medium": 1, "high": 2}
FAIL_ON = ("high", "medium")


def load_scanner():
    spec = importlib.util.spec_from_file_location("scan_skill", SCANNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_skill"] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="Scan repo skills for security problems.")
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--fail-on", choices=sorted(FAIL_ON), default="high")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    for p in args.paths:
        if not p.exists():
            print(f"error: path does not exist: {p}", file=sys.stderr)
            return 2
    scanner = load_scanner()
    threshold = SEVERITY[args.fail_on]
    results, failed = [], 0
    dirs = find_skill_dirs(args.paths or None)
    if args.paths and not dirs:
        print("error: no SKILL.md found under the given path(s)", file=sys.stderr)
        return 1
    for d in dirs:
        res = scanner.scan(d, honor_allow=True)  # first-party repo skills: honour scan:allow markers
        findings = res.findings
        results.append({"skill": rel(d), "suppressed": len(res.suppressed),
                        "suppressed_findings": [asdict(f) for f in res.suppressed],
                        "findings": [asdict(f) for f in findings]})
        if any(SEVERITY.get(f.severity, 0) >= threshold for f in findings):
            failed += 1
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            fs = r["findings"]
            bad = any(SEVERITY.get(f["severity"], 0) >= threshold for f in fs)
            status = "FAIL" if bad else ("WARN" if any(SEVERITY.get(f["severity"], 0) >= 1 for f in fs) else "ok")
            extra = f"  ({r['suppressed']} suppressed)" if r["suppressed"] else ""
            print(f"[{status:4}] {r['skill']}{extra}")
            for f in fs:
                print(f"  {f['severity'].upper():6} {f['rule']:20} {f['file']}:{f['line']}  {f['message']}")
            for f in r["suppressed_findings"]:
                print(f"  ALLOW  {f['rule']:20} {f['file']}:{f['line']}  ({f['severity']}) {f['message']}")
        print(f"\n{len(results)} skill(s) scanned, {failed} failing at '{args.fail_on}' or above")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
