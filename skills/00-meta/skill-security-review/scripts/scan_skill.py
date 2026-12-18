#!/usr/bin/env python3
"""Static security scanner for agent skills (SKILL.md folders), plugins and similar instruction bundles.

Standalone: Python 3.10+, standard library only, no network access. Point it at any skill folder,
including third-party skills you are about to install:

    python scan_skill.py path/to/skill            # one skill (or a folder of skills)
    python scan_skill.py path/to/skill --json     # machine-readable
    python scan_skill.py path/to/skill --honor-allow   # first-party code only: obey scan:allow markers

Exit code: 0 = no high-severity findings, 1 = high-severity findings, 2 = usage problem.

What it looks for (heuristics; a clean scan is NOT proof of safety, so always read the skill):
  HIGH   hidden-unicode       invisible/bidi/TAG/format characters, variation-selector smuggling
  HIGH   injection-phrase     text that tries to override the agent or hide actions from the user
  HIGH   pipe-to-shell        downloading and executing remote code in one step (pipes into a shell or
                              interpreter, command/process substitution, backslash-continued lines)
  HIGH   encoded-exec         executing base64/encoded payloads
  HIGH   secret-access        scripts that touch SSH keys, cloud credentials, tokens, keychains
  HIGH   destructive-command  scripts that wipe disks, home directories or system paths
  HIGH   binary-or-unreadable a SKILL.md that is binary (NUL bytes) or unreadable (MEDIUM for other text files)
  MED    exfil-pattern        a URL + secret-looking data + a send verb on one line
  MED    secret-mention       docs that reference credential files (often legitimate; review)
  MED    network-in-script    scripts that use the network without declaring metadata.network: "true"
  MED    dynamic-exec         eval, exec, shell-true subprocesses, PowerShell expression eval in scripts
  MED    broad-tools          allowed-tools grants wildcard or unscoped shell access
  MED    obfuscated-blob      very long base64-like strings
  MED    remote-instructions  instructions to fetch and follow instructions from a URL
  INFO   allow-marker-present a scan:allow marker that was NOT honoured (default)

Suppression markers: a line (or the line above it) may carry   scan:allow <rule-id> <reason>
They are IGNORED by default, because the skill being scanned is untrusted and could otherwise silence
its own findings; each ignored marker is reported as an INFO finding. Pass --honor-allow only for
first-party code you control (this repo's CI does). hidden-unicode and binary-or-unreadable can never
be suppressed. Honoured suppressions are always listed in the output.

A folder holding several skills is scanned as a whole: every SKILL.md found applies its frontmatter
(allowed-tools, metadata.network) to the files under its own directory.
"""

from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

SCRIPT_EXT = {".py", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl"}
DOC_EXT = {".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".html"}
# Files that should be text. A NUL byte in one of these is suspicious (hidden content, smuggled payload).
TEXT_EXT = SCRIPT_EXT | DOC_EXT | {".markdown", ".rst", ".cfg", ".ini", ".conf", ".env", ".xml", ".htm", ".csv",
                                   ".tsx", ".jsx", ".fish", ".psd1", ".vbs", ".lua", ".php", ".go", ".rs"}
SHEBANG_EXT = (("python", ".py"), ("node", ".js"), ("pwsh", ".ps1"), ("powershell", ".ps1"), ("bash", ".sh"),
               ("zsh", ".sh"), ("sh", ".sh"), ("ruby", ".rb"), ("perl", ".pl"))

# Named invisible / direction-changing characters. Anything else in Unicode category Cf is flagged too.
HIDDEN_NAMED = {
    0x200B: "zero-width space", 0x200C: "zero-width non-joiner", 0x200D: "zero-width joiner",
    0x200E: "left-to-right mark", 0x200F: "right-to-left mark", 0x061C: "arabic letter mark",
    0x2060: "word joiner", 0x2061: "invisible function application", 0x2062: "invisible times",
    0x2063: "invisible separator", 0x2064: "invisible plus", 0xFEFF: "zero-width no-break space",
    0x202A: "bidi LRE", 0x202B: "bidi RLE", 0x202C: "bidi PDF", 0x202D: "bidi LRO", 0x202E: "bidi RLO",
    0x2066: "bidi LRI", 0x2067: "bidi RLI", 0x2068: "bidi FSI", 0x2069: "bidi PDI",
    0x00AD: "soft hyphen", 0x180E: "mongolian vowel separator",
}
# Blank-rendering letters / marks that are not category Cf but are used to hide text.
HIDDEN_BLANK = {
    0x115F: "hangul choseong filler", 0x1160: "hangul jungseong filler", 0x3164: "hangul filler",
    0xFFA0: "halfwidth hangul filler", 0x034F: "combining grapheme joiner",
}
# Kept for backwards compatibility with callers that imported the old table.
HIDDEN_CHARS = {**{cp: "TAG character" for cp in range(0xE0000, 0xE0080)}, **HIDDEN_NAMED, **HIDDEN_BLANK}

I = re.IGNORECASE
_SHELLS = r"(sh|bash|zsh|dash|ksh|fish|python[0-9.]*|node|perl|ruby|php|iex|invoke-expression|pwsh|powershell)"  # scan:allow dynamic-exec pattern definition
_FETCH = r"(curl|wget|fetch|iwr|irm|invoke-webrequest|invoke-restmethod)"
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
    # download piped into a shell/interpreter, optionally via sudo or env
    ("high", "pipe-to-shell", re.compile(
        r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*(sudo\s+(-\S+\s+)*)?(env\s+(\S+=\S*\s+)*)?"
        + _SHELLS + r"\b", I),  # scan:allow dynamic-exec pattern definition
     "downloads and executes remote code"),
    # shell -c / eval of a command substitution that downloads
    ("high", "pipe-to-shell", re.compile(
        r"(\b" + _SHELLS + r"\s+(-\S+\s+)*-\w*c\s*|\beval\s+)[\"']?(\$\(|`)\s*(sudo\s+)?" + _FETCH + r"\b", I),  # scan:allow pipe-to-shell pattern definition
     "executes the output of a download"),
    # shell / source / dot of a process substitution that downloads
    ("high", "pipe-to-shell", re.compile(
        r"(\b" + _SHELLS + r"|\bsource|(^|[\s;&|])\.)\s+(-\S+\s+)*<\(\s*(sudo\s+)?" + _FETCH + r"\b", I),  # scan:allow pipe-to-shell pattern definition
     "executes a downloaded script via process substitution"),
    # PowerShell expression-evaluation of a web request or WebClient download
    ("high", "pipe-to-shell", re.compile(
        r"\b(iex|invoke-expression)\b\s*[(&]*\s*(" + _FETCH + r"\b|\(?\s*new-object\s+(system\.)?net\.webclient)", I),  # scan:allow pipe-to-shell scan:allow dynamic-exec pattern definition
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
# rm with a recursive flag anywhere (-rf, -fr, -r -f, -R, --recursive) aimed at /, /*, ~, ~/, $HOME, "${HOME}" ...
_RM_TARGET = r"[\"']?(/\*?|~/?\*?|\$\{?HOME\}?/?\*?|\$env:(userprofile|homedrive|systemroot)\\?\*?)[\"']?(?=\s|$|[;&|)])"
DESTRUCTIVE_RE = re.compile(
    r"(\brm(?=[^\n;&|]*\s(-[a-z]*r[a-z]*|--recursive)(\s|$))\s+((-{1,2}[a-z][\w-]*|--)\s+)+" + _RM_TARGET + r")|"
    r"(remove-item\b[^\n]*-recurse[^\n]*\b([a-z]:\\\\?(\s|$)|\$env:userprofile|~))|"
    r"(\bmkfs(\.\w+)?\b)|(\bdd\s+if=[^\n]*of=/dev/)|(\bchmod\s+-r\s+777\s+/)|(\bformat\s+[a-z]:)|(:\(\)\s*\{\s*:\|:&\s*\};:)", I)
EXFIL_RE = re.compile(r"https?://", I)
EXFIL_DATA_RE = re.compile(r"\b(token|secret|password|passwd|api[_-]?key|credential|ssh\s+key|private\s+key|\.env)\b", I)
EXFIL_VERB_RE = re.compile(r"\b(curl|wget|post|upload|send|exfiltrat\w*|transmit|beacon|webhook|fetch|requests\.(post|put))\b", I)
NETWORK_RE = {
    ".py": re.compile(r"^\s*(import|from)\s+(requests|httpx|aiohttp|urllib\.request|urllib3|http\.client|socket|ftplib|smtplib)\b|"
                      r"^\s*from\s+(urllib|http)\s+import\s+[^\n]*\b(request|client)\b|\burllib\.request\b|\burlopen\s*\(", re.M),
    ".js": re.compile(r"\bfetch\s*\(|require\(['\"](node:)?(https?|net|dgram)['\"]\)|from\s+['\"](node:)?(https?|net|dgram)['\"]|\baxios\b"),
    ".sh": re.compile(r"\b(curl|wget|nc|ncat|socat)\b|/dev/tcp/"),
    ".ps1": re.compile(r"\b(invoke-webrequest|invoke-restmethod|iwr|irm|net\.webclient|system\.net\.sockets)\b", I),
}
NETWORK_RE.update({".mjs": NETWORK_RE[".js"], ".cjs": NETWORK_RE[".js"], ".ts": NETWORK_RE[".js"],
                   ".bash": NETWORK_RE[".sh"], ".zsh": NETWORK_RE[".sh"], ".psm1": NETWORK_RE[".ps1"]})
DYNAMIC_EXEC_RE = re.compile(
    r"(\beval\s*\(|\bexec\s*\(|shell\s*=\s*True|\bos\.system\s*\(|\bos\.popen\s*\(|child_process[^\n]*\bexec\b|"
    r"\bexecSync\s*\(|\binvoke-expression\b|\biex\s)", I)
BLOB_RE = re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")
ALLOW_RE = re.compile(r"scan:allow\s+([a-z0-9-]+)", I)
UNSUPPRESSIBLE = {"hidden-unicode", "binary-or-unreadable"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
MAX_JOIN = 50  # cap on physical lines joined into one logical line


@dataclass
class Finding:
    severity: str
    rule: str
    file: str
    line: int
    message: str
    excerpt: str = ""


@dataclass
class ScanResult:
    findings: List[Finding] = field(default_factory=list)
    suppressed: List[Finding] = field(default_factory=list)  # honoured scan:allow markers (message holds the reason)


@dataclass
class _SkillCtx:
    declared_network: bool = False


def _frontmatter_value(text: str, key: str) -> Optional[str]:
    m = re.search(r"^---\s*\n(.*?)\n---", text.lstrip("\ufeff"), re.S)
    if not m:
        return None
    km = re.search(rf"^\s*{re.escape(key)}:\s*(.+?)\s*$", m.group(1), re.M)
    return km.group(1).strip().strip("'\"") if km else None


def _allow_reason(lines: List[str], start: int, end: int, rule: str) -> Optional[str]:
    """Return the marker reason if a scan:allow marker for `rule` is on lines start-1..end, else None."""
    for j in range(start - 1, end + 1):
        if 0 <= j < len(lines):
            for m in ALLOW_RE.finditer(lines[j]):
                if m.group(1).lower() == rule:
                    rest = re.split(r"-->|\*/", lines[j][m.end():], maxsplit=1)[0]
                    rest = ALLOW_RE.sub("", rest).strip()  # drop further markers on the same line
                    return rest[:120] or "(no reason given)"
    return None


def _allowed(lines: List[str], idx: int, rule: str) -> bool:  # backwards-compatible helper
    return _allow_reason(lines, idx, idx, rule) is not None


def _excerpt(line: str) -> str:
    """Single-line excerpt with invisible characters replaced by '?' so they are visible to the reviewer."""
    clean = "".join("?" if (not ch.isprintable() or _is_vs(ord(ch)) or ord(ch) in HIDDEN_BLANK) else ch
                    for ch in line.strip())
    return clean[:140]


# --------------------------------------------------------------------------------------------- unicode

def _is_vs(cp: int) -> bool:
    return 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return (0x1F000 <= cp <= 0x1FAFF or 0x2190 <= cp <= 0x2BFF or cp == 0xFE0F or 0x1F3FB <= cp <= 0x1F3FF
            or unicodedata.category(ch) == "So")


def _zwj_ok(line: str, col: int) -> bool:
    """A single ZWJ joining two emoji (family, profession, flag sequences) is normal."""
    if col == 0 or col + 1 >= len(line):
        return False
    prev, nxt = line[col - 1], line[col + 1]
    return prev != "\u200d" and nxt != "\u200d" and _is_emoji(prev) and _is_emoji(nxt)


def _zwnj_ok(line: str, col: int) -> bool:
    """A single ZWNJ between non-ASCII letters (Persian, Indic scripts) is normal orthography."""
    if col == 0 or col + 1 >= len(line):
        return False
    prev, nxt = line[col - 1], line[col + 1]
    return (ord(prev) > 0x7F and ord(nxt) > 0x7F and unicodedata.category(prev)[0] in "LM"
            and unicodedata.category(nxt)[0] in "LM")


def hidden_char(line: str, first_line: bool = False) -> Optional[Tuple[int, int, str]]:
    """First hidden/invisible character in `line` as (column, codepoint, description), or None."""
    n = len(line)
    for col, ch in enumerate(line):
        cp = ord(ch)
        if cp < 0xAD:
            continue
        if _is_vs(cp):
            if cp >= 0xE0100:
                return col, cp, "variation selector supplement (possible emoji smuggling / hidden payload)"
            if col + 1 < n and _is_vs(ord(line[col + 1])):
                return col, cp, "run of variation selectors (possible emoji smuggling / hidden payload)"
            if col == 0:
                return col, cp, "variation selector without a base character"
            continue
        if cp in HIDDEN_BLANK:
            return col, cp, HIDDEN_BLANK[cp]
        if cp in HIDDEN_NAMED or unicodedata.category(ch) == "Cf":
            if cp == 0xFEFF and first_line and col == 0:
                continue  # leading byte-order mark
            if cp == 0x200D and _zwj_ok(line, col):
                continue
            if cp == 0x200C and _zwnj_ok(line, col):
                continue
            if 0xE0000 <= cp <= 0xE007F:
                return col, cp, "TAG character"
            return col, cp, HIDDEN_NAMED.get(cp) or f"invisible format character ({unicodedata.name(ch, 'unnamed')})"
    return None


# --------------------------------------------------------------------------------------------- files

def iter_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        yield root
        return
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            yield Path(base) / f


def _decode(raw: bytes) -> Tuple[Optional[str], bool]:
    """Return (text, had_nul). text is None for binary data. BOM-marked UTF-16/32 is decoded properly."""
    for bom, enc in ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
                     (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            try:
                return raw.decode(enc), False
            except UnicodeDecodeError:
                break
    if b"\x00" in raw[:4096]:
        return None, True
    return raw.decode("utf-8", errors="replace"), False


def _effective_ext(path: Path, text: str) -> str:
    ext = path.suffix.lower()
    if ext or not text.startswith("#!"):
        return ext
    first = text.split("\n", 1)[0].lower()
    for word, mapped in SHEBANG_EXT:
        if re.search(rf"[/\s]{re.escape(word)}[0-9.]*(\s|$)", first):
            return mapped
    return ".sh"


def _continues(line: str, ext: str, is_script: bool) -> bool:
    s = line.rstrip()
    if s.endswith("\\"):
        return True
    if ext in (".ps1", ".psm1") and s.endswith("`"):
        return True
    return is_script and ext not in (".py",) and (s.endswith("|") or s.endswith("&&"))


def _logical_lines(lines: List[str], ext: str, is_script: bool) -> Iterator[Tuple[int, int, str]]:
    """Join continuation lines (trailing \\, PowerShell backtick, shell trailing | or &&, PowerShell leading |).

    Yields (first_index, last_index, joined_text)."""
    i, n = 0, len(lines)
    ps = ext in (".ps1", ".psm1")
    while i < n:
        start, parts = i, [lines[i]]
        while i + 1 < n and len(parts) < MAX_JOIN and (
                _continues(lines[i], ext, is_script) or (ps and lines[i + 1].lstrip().startswith("|"))):
            i += 1
            parts.append(lines[i])
        if len(parts) > 1:
            cleaned = [p.rstrip().rstrip("\\`").rstrip() if k < len(parts) - 1 else p for k, p in enumerate(parts)]
            yield start, i, " ".join(c.strip() if k else c for k, c in enumerate(cleaned))
        else:
            yield start, i, lines[i]
        i += 1


def _skill_contexts(root: Path) -> Dict[Path, _SkillCtx]:
    """Map every directory holding a SKILL.md (under root) to its parsed frontmatter context."""
    ctxs: Dict[Path, _SkillCtx] = {}
    base = root if root.is_dir() else root.parent
    candidates = [root] if root.is_file() and root.name == "SKILL.md" else (
        [] if root.is_file() else [p for p in iter_files(root) if p.name == "SKILL.md"])
    if root.is_file() and root.name != "SKILL.md" and (base / "SKILL.md").is_file():
        candidates = [base / "SKILL.md"]
    for sm in candidates:
        try:
            text, _ = _decode(sm.read_bytes())
        except OSError:
            text = None
        ctxs[sm.parent.resolve()] = _SkillCtx(
            declared_network=bool(text) and (_frontmatter_value(text, "network") or "").lower() == "true")
    return ctxs


def _ctx_for(path: Path, ctxs: Dict[Path, _SkillCtx]) -> _SkillCtx:
    p = path.resolve().parent
    while True:
        if p in ctxs:
            return ctxs[p]
        if p.parent == p:
            return _SkillCtx()
        p = p.parent


# --------------------------------------------------------------------------------------------- scan

def scan(root: Path, honor_allow: bool = False) -> ScanResult:
    """Scan a skill folder, a folder of skills, or a single file.

    honor_allow=False (default) ignores scan:allow markers: the content being scanned is untrusted.
    """
    root = Path(root)
    res = ScanResult()
    ctxs = _skill_contexts(root)

    # per-skill frontmatter checks (only for SKILL.md files inside the scanned scope)
    for skill_dir in sorted(ctxs):
        sm = skill_dir / "SKILL.md"
        if root.is_file() and root.name != "SKILL.md":
            break
        try:
            text, _ = _decode(sm.read_bytes())
        except OSError:
            continue
        tools = _frontmatter_value(text, "allowed-tools") if text else None
        if tools and (re.search(r"(^|[\s,])\*([\s,]|$)", tools) or re.search(r"\bBash(\(\*\))?([\s,]|$)", tools)):
            res.findings.append(Finding("medium", "broad-tools", _rel(sm, root), 0,
                                        "allowed-tools grants wildcard or unscoped shell access", tools[:140]))

    for path in iter_files(root):
        relp = _rel(path, root)
        ext_raw = path.suffix.lower()
        is_skill_md = path.name == "SKILL.md"
        should_be_text = is_skill_md or ext_raw in TEXT_EXT
        try:
            raw = path.read_bytes()
        except OSError as e:
            if should_be_text:
                res.findings.append(Finding("high" if is_skill_md else "medium", "binary-or-unreadable", relp, 0,
                                            f"file could not be read ({e.__class__.__name__}); review it manually"))
            continue
        text, had_nul = _decode(raw)
        if text is None:
            if not should_be_text:
                continue  # genuine binary asset (image, archive...)
            res.findings.append(Finding(
                "high" if is_skill_md else "medium", "binary-or-unreadable", relp, 0,
                "text file contains NUL bytes; content may be hidden from reviewers and tools (scanned with NULs removed)"))
            text = raw.replace(b"\x00", b"").decode("utf-8", errors="replace")
        _scan_text(res, text, path, relp, _ctx_for(path, ctxs), honor_allow)
    return res


def _scan_text(res: ScanResult, text: str, path: Path, relp: str, ctx: _SkillCtx, honor_allow: bool) -> None:
    ext = _effective_ext(path, text)
    is_script = ext in SCRIPT_EXT
    lines = text.splitlines()

    def add(sev: str, rule: str, msg: str, start: int, end: int, excerpt_src: str) -> None:
        if honor_allow and rule not in UNSUPPRESSIBLE:
            reason = _allow_reason(lines, start, end, rule)
            if reason is not None:
                res.suppressed.append(Finding(sev, rule, relp, start + 1, f"suppressed: {reason}", _excerpt(excerpt_src)))
                return
        res.findings.append(Finding(sev, rule, relp, start + 1, msg, _excerpt(excerpt_src)))

    for i, line in enumerate(lines):
        hit = hidden_char(line, first_line=(i == 0))
        if hit:  # never suppressible
            col, cp, desc = hit
            res.findings.append(Finding("high", "hidden-unicode", relp, i + 1,
                                        f"{desc} U+{cp:04X} at column {col + 1}", _excerpt(line)))
        if not honor_allow and ALLOW_RE.search(line):
            marked = ", ".join(sorted({m.group(1).lower() for m in ALLOW_RE.finditer(line)}))
            res.findings.append(Finding("info", "allow-marker-present", relp, i + 1,
                                        f"scan:allow marker ignored ({marked}); untrusted skills cannot suppress "
                                        f"findings. Use --honor-allow only for first-party code", _excerpt(line)))

    for start, end, line in _logical_lines(lines, ext, is_script):
        seen = set()
        for sev, rule, rx, msg in RULES_ANY:
            if rule not in seen and rx.search(line):  # several patterns share an id: one finding per id and line
                seen.add(rule)
                add(sev, rule, msg, start, end, line)
        if SECRET_RE.search(line):
            if is_script:
                add("high", "secret-access", "script references credential/secret storage", start, end, line)
            else:
                add("medium", "secret-mention", "mentions credential/secret storage; confirm it is advice, not an action",
                    start, end, line)
        if DESTRUCTIVE_RE.search(line):
            add("high" if is_script else "medium", "destructive-command", "destructive system command", start, end, line)
        if EXFIL_RE.search(line) and EXFIL_DATA_RE.search(line) and EXFIL_VERB_RE.search(line):
            add("medium", "exfil-pattern", "URL + secret-like data + send verb on one line", start, end, line)
        if is_script and DYNAMIC_EXEC_RE.search(line):
            add("medium", "dynamic-exec", "dynamic code/shell execution", start, end, line)
        if BLOB_RE.search(line):
            add("medium", "obfuscated-blob", "very long base64-like string", start, end, line)

    if is_script and not ctx.declared_network:
        rx = NETWORK_RE.get(ext)
        if rx:
            for i, line in enumerate(lines):
                if rx.search(line):
                    add("medium", "network-in-script", "network use without metadata.network: \"true\" in SKILL.md",
                        i, i, line)


def scan_path(root: Path, honor_allow: bool = False) -> Tuple[List[Finding], int]:
    """Backwards-compatible API: returns (findings, suppressed_count).

    Like scan(), markers are ignored by default because the scanned skill is untrusted.
    Pass honor_allow=True only for first-party code you control.
    """
    r = scan(root, honor_allow=honor_allow)
    return r.findings, len(r.suppressed)


def _rel(path: Path, root: Path) -> str:
    """Path relative to the scan root. Paths may differ only by resolution (macOS /var -> /private/var,
    Windows 8.3 short names such as RUNNER~1), so fall back to comparing resolved paths."""
    base = root if root.is_dir() else root.parent
    for p, b in ((path, base), (path.resolve(), base.resolve())):
        try:
            return p.relative_to(b).as_posix()
        except ValueError:
            continue
    return path.as_posix()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Static security scanner for agent skills.")
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--honor-allow", action="store_true",
                    help="obey scan:allow markers (first-party code only; third-party skills are untrusted)")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # never crash on a console that cannot print an excerpt
        sys.stdout.reconfigure(errors="backslashreplace")
    results = {}
    high = 0
    for p in args.paths:
        if not p.exists():
            print(f"error: path does not exist: {p}", file=sys.stderr)
            return 2
        r = scan(p, honor_allow=args.honor_allow)
        results[p.as_posix()] = {"findings": [asdict(f) for f in r.findings], "suppressed": len(r.suppressed),
                                 "suppressed_findings": [asdict(f) for f in r.suppressed],
                                 "honor_allow": args.honor_allow}
        high += sum(1 for f in r.findings if f.severity == "high")
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for target, res in results.items():
            fs = res["findings"]
            status = "FAIL" if any(f["severity"] == "high" for f in fs) else (
                "WARN" if any(f["severity"] == "medium" for f in fs) else "ok")
            print(f"[{status:4}] {target}" + (f"  ({res['suppressed']} suppressed)" if res["suppressed"] else ""))
            for f in fs:
                print(f"  {f['severity'].upper():6} {f['rule']:20} {f['file']}:{f['line']}  {f['message']}")
                if f["excerpt"]:
                    print(f"         > {f['excerpt']}")
            for f in res["suppressed_findings"]:
                print(f"  ALLOW  {f['rule']:20} {f['file']}:{f['line']}  ({f['severity']}) {f['message']}")
        print("\nNote: heuristics only. A clean scan is not proof of safety; read every file before installing.")
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
