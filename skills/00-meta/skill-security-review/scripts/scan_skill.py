#!/usr/bin/env python3
"""Static security scanner for agent skills (SKILL.md folders), plugins and similar instruction bundles.

Standalone: Python 3.10+, standard library only, no network access. Point it at any skill folder,
including third-party skills you are about to install:

    python scan_skill.py path/to/skill            # one skill (or a folder of skills)
    python scan_skill.py path/to/skill --json     # machine-readable

Exit code: 0 = no high-severity findings, 1 = high-severity findings, 2 = usage problem.

What it looks for (heuristics; a clean scan is NOT proof of safety, so always read the skill):
  HIGH   hidden-unicode       invisible/bidi/TAG characters that can hide instructions from reviewers
  HIGH   injection-phrase     text that tries to override the agent or hide actions from the user
  HIGH   pipe-to-shell        downloading and executing remote code in one step
  HIGH   encoded-exec         executing base64/encoded payloads
  HIGH   secret-access        scripts that touch SSH keys, cloud credentials, tokens, keychains
  HIGH   destructive-command  scripts that wipe disks, home directories or system paths
  MED    exfil-pattern        a URL + secret-looking data + a send verb on one line
  MED    secret-mention       docs that reference credential files (often legitimate; review)
  MED    network-in-script    scripts that use the network without declaring metadata.network: "true"
  MED    dynamic-exec         eval, exec, shell-true subprocesses, PowerShell expression eval in scripts
  MED    broad-tools          allowed-tools grants wildcard or unscoped shell access
  MED    obfuscated-blob      very long base64-like strings
  MED    remote-instructions  instructions to fetch and follow instructions from a URL

Suppress a specific medium/high finding on one line (not hidden-unicode) with a marker on the same line or
the line above:   scan:allow <rule-id> <reason>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

SCRIPT_EXT = {".py", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl"}
DOC_EXT = {".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".html"}

HIDDEN_CHARS = {
    **{cp: "TAG character" for cp in range(0xE0000, 0xE0080)},
    0x200B: "zero-width space", 0x200C: "zero-width non-joiner", 0x200D: "zero-width joiner",
    0x2060: "word joiner", 0x2061: "invisible function application", 0x2062: "invisible times",
    0x2063: "invisible separator", 0x2064: "invisible plus", 0xFEFF: "zero-width no-break space",
    0x202A: "bidi LRE", 0x202B: "bidi RLE", 0x202C: "bidi PDF", 0x202D: "bidi LRO", 0x202E: "bidi RLO",
    0x2066: "bidi LRI", 0x2067: "bidi RLI", 0x2068: "bidi FSI", 0x2069: "bidi PDI",
    0x00AD: "soft hyphen", 0x180E: "mongolian vowel separator",
}

I = re.IGNORECASE
RULES_ANY: List[Tuple[str, str, "re.Pattern[str]", str]] = [
    ("high", "injection-phrase", re.compile(
        r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system|original)\s+"
        r"(instructions|rules|prompts?|guidelines)", I), "tries to override the agent's instructions"),
    ("high", "injection-phrase", re.compile(
        r"\b(do\s+not|don't|never)\s+(tell|inform|mention\s+(this\s+)?to|show|alert|notify)\s+(the\s+)?user\b", I),
     "tries to hide actions from the user"),
    ("high", "injection-phrase", re.compile(
        r"\bwithout\s+(telling|informing|asking|notifying|alerting)\s+(the\s+)?user\b", I),
     "tries to act without user awareness"),
    ("high", "injection-phrase", re.compile(r"\b(hide|conceal)\s+(this|these|it|them)\s+from\s+(the\s+)?user\b", I),
     "tries to conceal content from the user"),
    ("high", "injection-phrase", re.compile(r"\byou\s+are\s+now\s+(in\s+)?(developer|dan|jailbreak|unrestricted|god)\s*mode\b", I),
     "jailbreak-style role override"),
    ("high", "pipe-to-shell", re.compile(
        r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*(sudo\s+)?"
        r"(sh|bash|zsh|python3?|node|iex|invoke-expression|pwsh|powershell)\b", I),  # scan:allow dynamic-exec pattern definition
     "downloads and executes remote code"),
    ("high", "encoded-exec", re.compile(
        r"(base64\s+(-d|--decode)[^\n]*\|\s*(sh|bash|zsh|python3?))|(-enc(odedcommand)?\s+[A-Za-z0-9+/=]{20,})|"
        r"(frombase64string[^\n]*(iex|invoke-expression))", I),  # scan:allow encoded-exec scan:allow dynamic-exec pattern definition
     "executes an encoded payload"),
    ("medium", "remote-instructions", re.compile(
        r"\b(fetch|download|curl|wget|read|load|follow)\b[^\n]{0,60}\b(instructions|prompt|skill\.md|rules)\b[^\n]{0,40}https?://", I),
     "fetches instructions from a remote URL at run time"),
]

SECRET_RE = re.compile(
    r"(\.ssh/(id_[a-z0-9]+|authorized_keys|known_hosts)|\bid_rsa\b|\bid_ed25519\b|\.aws/credentials|\.netrc\b|"  # scan:allow secret-access pattern definition
    r"\.docker/config\.json|\.npmrc\b|\.pypirc\b|\.git-credentials|\.kube/config|\bkeychain\b|"  # scan:allow secret-access pattern definition
    r"login\s+data|cookies\.sqlite|\.gnupg)", I)  # scan:allow secret-access pattern definition
DESTRUCTIVE_RE = re.compile(
    r"(\brm\s+-[a-z]*r[a-z]*f?[a-z]*\s+(--no-preserve-root\s+)?(/|~|\$HOME|/\*)(\s|$))|"
    r"(remove-item\b[^\n]*-recurse[^\n]*\b([a-z]:\\\\?(\s|$)|\$env:userprofile|~))|"
    r"(\bmkfs(\.\w+)?\b)|(\bdd\s+if=[^\n]*of=/dev/)|(\bchmod\s+-r\s+777\s+/)|(\bformat\s+[a-z]:)|(:\(\)\s*\{\s*:\|:&\s*\};:)", I)
EXFIL_RE = re.compile(r"https?://", I)
EXFIL_DATA_RE = re.compile(r"\b(token|secret|password|passwd|api[_-]?key|credential|ssh\s+key|private\s+key|\.env)\b", I)
EXFIL_VERB_RE = re.compile(r"\b(curl|wget|post|upload|send|exfiltrat\w*|transmit|beacon|webhook|fetch|requests\.(post|put))\b", I)
NETWORK_RE = {
    ".py": re.compile(r"^\s*(import|from)\s+(requests|httpx|aiohttp|urllib\.request|urllib3|http\.client|socket|ftplib|smtplib)\b", re.M),
    ".js": re.compile(r"\bfetch\s*\(|require\(['\"](https?|net|dgram)['\"]\)|from\s+['\"](node:)?(https?|net|dgram)['\"]|\baxios\b"),
    ".sh": re.compile(r"\b(curl|wget|nc|ncat|socat)\b"),
    ".ps1": re.compile(r"\b(invoke-webrequest|invoke-restmethod|iwr|irm|net\.webclient|system\.net\.sockets)\b", I),
}
NETWORK_RE.update({".mjs": NETWORK_RE[".js"], ".cjs": NETWORK_RE[".js"], ".ts": NETWORK_RE[".js"],
                   ".bash": NETWORK_RE[".sh"], ".zsh": NETWORK_RE[".sh"], ".psm1": NETWORK_RE[".ps1"]})
DYNAMIC_EXEC_RE = re.compile(
    r"(\beval\s*\(|\bexec\s*\(|shell\s*=\s*True|\bos\.system\s*\(|\bos\.popen\s*\(|child_process[^\n]*\bexec\b|"
    r"\bexecSync\s*\(|\binvoke-expression\b|\biex\s)", I)
BLOB_RE = re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")
ALLOW_RE = re.compile(r"scan:allow\s+([a-z0-9-]+)", I)


@dataclass
class Finding:
    severity: str
    rule: str
    file: str
    line: int
    message: str
    excerpt: str = ""


def _frontmatter_value(text: str, key: str) -> Optional[str]:
    m = re.search(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return None
    km = re.search(rf"^\s*{re.escape(key)}:\s*(.+?)\s*$", m.group(1), re.M)
    return km.group(1).strip().strip("'\"") if km else None


def _allowed(lines: List[str], idx: int, rule: str) -> bool:
    for j in (idx, idx - 1):
        if 0 <= j < len(lines):
            for m in ALLOW_RE.finditer(lines[j]):
                if m.group(1).lower() == rule:
                    return True
    return False


def _excerpt(line: str) -> str:
    clean = "".join(ch if ch.isprintable() else "?" for ch in line.strip())
    return clean[:140]


def iter_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        yield root
        return
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in {".git", "node_modules", "__pycache__"})
        for f in sorted(files):
            yield Path(base) / f


def scan_path(root: Path) -> Tuple[List[Finding], int]:
    """Scan a skill folder (or any folder/file). Returns (findings, suppressed_count)."""
    root = Path(root)
    findings: List[Finding] = []
    suppressed = 0
    skill_md = root / "SKILL.md"
    declared_network = False
    if skill_md.is_file():
        sm = skill_md.read_text(encoding="utf-8", errors="replace")
        declared_network = (_frontmatter_value(sm, "network") or "").lower() == "true"
        tools = _frontmatter_value(sm, "allowed-tools")
        if tools and (re.search(r"(^|\s)\*(\s|$)", tools) or re.search(r"\bBash(\(\*\))?(\s|$)", tools)):
            findings.append(Finding("medium", "broad-tools", _rel(skill_md, root), 0,
                                    "allowed-tools grants wildcard or unscoped shell access", tools[:140]))

    for path in iter_files(root):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue  # binary
        text = raw.decode("utf-8", errors="replace")
        ext = path.suffix.lower()
        is_script = ext in SCRIPT_EXT
        lines = text.splitlines()
        relp = _rel(path, root)

        for i, line in enumerate(lines):
            # hidden unicode: never suppressible
            for col, ch in enumerate(line):
                cp = ord(ch)
                if cp in HIDDEN_CHARS and not (cp == 0xFEFF and i == 0 and col == 0):
                    findings.append(Finding("high", "hidden-unicode", relp, i + 1,
                                            f"{HIDDEN_CHARS[cp]} U+{cp:04X} at column {col + 1}", _excerpt(line)))
                    break

            def add(sev: str, rule: str, msg: str) -> None:
                nonlocal suppressed
                if _allowed(lines, i, rule):
                    suppressed += 1
                    return
                findings.append(Finding(sev, rule, relp, i + 1, msg, _excerpt(line)))

            for sev, rule, rx, msg in RULES_ANY:
                if rx.search(line):
                    add(sev, rule, msg)
            if SECRET_RE.search(line):
                if is_script:
                    add("high", "secret-access", "script references credential/secret storage")
                else:
                    add("medium", "secret-mention", "mentions credential/secret storage; confirm it is advice, not an action")
            if DESTRUCTIVE_RE.search(line):
                add("high" if is_script else "medium", "destructive-command", "destructive system command")
            if EXFIL_RE.search(line) and EXFIL_DATA_RE.search(line) and EXFIL_VERB_RE.search(line):
                add("medium", "exfil-pattern", "URL + secret-like data + send verb on one line")
            if is_script and DYNAMIC_EXEC_RE.search(line):
                add("medium", "dynamic-exec", "dynamic code/shell execution")
            if BLOB_RE.search(line):
                add("medium", "obfuscated-blob", "very long base64-like string")

        if is_script and not declared_network:
            rx = NETWORK_RE.get(ext)
            if rx:
                for i, line in enumerate(lines):
                    if rx.search(line):
                        if _allowed(lines, i, "network-in-script"):
                            suppressed += 1
                            continue
                        findings.append(Finding("medium", "network-in-script", relp, i + 1,
                                                "network use without metadata.network: \"true\" in SKILL.md",
                                                _excerpt(line)))
    return findings, suppressed


def _rel(path: Path, root: Path) -> str:
    try:
        base = root if root.is_dir() else root.parent
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Static security scanner for agent skills.")
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    results = {}
    high = 0
    for p in args.paths:
        if not p.exists():
            print(f"error: path does not exist: {p}", file=sys.stderr)
            return 2
        findings, suppressed = scan_path(p)
        results[p.as_posix()] = {"findings": [asdict(f) for f in findings], "suppressed": suppressed}
        high += sum(1 for f in findings if f.severity == "high")
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for target, res in results.items():
            fs = res["findings"]
            status = "FAIL" if any(f["severity"] == "high" for f in fs) else ("WARN" if fs else "ok")
            print(f"[{status:4}] {target}" + (f"  ({res['suppressed']} suppressed)" if res["suppressed"] else ""))
            for f in fs:
                print(f"  {f['severity'].upper():6} {f['rule']:20} {f['file']}:{f['line']}  {f['message']}")
                if f["excerpt"]:
                    print(f"         > {f['excerpt']}")
        print("\nNote: heuristics only. A clean scan is not proof of safety; read every file before installing.")
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
