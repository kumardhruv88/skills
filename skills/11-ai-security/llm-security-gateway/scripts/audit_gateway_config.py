#!/usr/bin/env python3
"""Static audit of an LLM gateway setup: a LiteLLM-style YAML config plus (optionally) app source code.

Checks (no network, no YAML library needed - line-based so it works on any Python 3.10+):
  config  literal secrets, master_key from env, budgets, rate limits, guardrails, output caps, DB for keys
  source  provider-style keys in code, direct calls to well-known provider APIs (should go via the gateway)

Usage: python audit_gateway_config.py CONFIG.yaml [--src DIR ...] [--json]
Exit codes: 0 = no high findings, 1 = high findings, 2 = usage error.
"""

import argparse
import json
import re
import sys
from pathlib import Path

SECRET = re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{30,}|"
                    r"hf_[A-Za-z0-9]{30,}|gsk_[A-Za-z0-9]{30,}|xox[bp]-[A-Za-z0-9-]{20,})")
PROVIDER_HOSTS = re.compile(r"api\.openai\.com|api\.anthropic\.com|generativelanguage\.googleapis\.com|"
                            r"api\.mistral\.ai|api\.groq\.com|api\.cohere\.(ai|com)|api\.together\.xyz")
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".java", ".rb", ".cs", ".php",
            ".env", ".json", ".yaml", ".yml", ".toml"}

CONFIG_RULES = [
    ("high", "master-key-env", r"master_key:\s*os\.environ/", "general_settings.master_key must come from os.environ/..."),
    ("medium", "budget", r"\b(max_budget|budget_duration|soft_budget)\b", "no spend budget configured"),
    ("medium", "rate-limit", r"\b(rpm|tpm|rpm_limit|tpm_limit|max_parallel_requests)\s*:", "no rate limits configured"),
    ("medium", "guardrails", r"^guardrails\s*:", "no guardrails (PII redaction, injection/content checks)"),
    ("medium", "output-cap", r"\bmax_tokens\s*:", "no output token cap"),
    ("low", "key-store", r"\bdatabase_url\s*:", "no database_url: virtual keys, per-key budgets and spend logs need it"),
]


def audit_config(text):
    findings = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if SECRET.search(line):
            findings.append(("high", "literal-secret", i, "secret literal in config; use os.environ/NAME"))
        m = re.search(r"\b(api_key|master_key|database_url)\s*:\s*['\"]?([^'\"\s#]+)", line)
        if m and not m.group(2).startswith("os.environ/") and not SECRET.search(line):
            findings.append(("high", "literal-secret", i, f"{m.group(1)} is a literal value; use os.environ/NAME"))
    live = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    for sev, rule, rx, msg in CONFIG_RULES:
        if not re.search(rx, live, re.M):
            findings.append((sev, rule, 0, msg))
    return findings


def audit_source(root):
    findings = []
    paths = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
    for p in paths:
        if p.suffix.lower() not in CODE_EXT and p.name != ".env":
            continue
        if any(part in {"node_modules", ".git", "__pycache__", ".venv", "venv"} for part in p.parts):
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if SECRET.search(line):
                findings.append(("high", "secret-in-source", f"{p}:{i}", "provider-style key in source"))
            if PROVIDER_HOSTS.search(line):
                findings.append(("medium", "direct-provider-call", f"{p}:{i}",
                                 "calls a provider API directly instead of the gateway"))
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit an LLM gateway config and app source.")
    ap.add_argument("config")
    ap.add_argument("--src", action="append", default=[], help="app source dir/file to scan (repeatable)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        text = Path(a.config).read_text(encoding="utf-8")
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out = [{"severity": s, "rule": r, "where": f"{a.config}:{ln}" if ln else a.config, "message": m}
           for s, r, ln, m in audit_config(text)]
    for src in a.src:
        out += [{"severity": s, "rule": r, "where": w, "message": m} for s, r, w, m in audit_source(Path(src))]
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        for f in out:
            print(f"{f['severity'].upper():6} {f['rule']:22} {f['where']}  {f['message']}")
        print(f"\n{len(out)} finding(s), {sum(f['severity'] == 'high' for f in out)} high")
    return 1 if any(f["severity"] == "high" for f in out) else 0


if __name__ == "__main__":
    sys.exit(main())
