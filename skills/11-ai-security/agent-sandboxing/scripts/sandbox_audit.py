#!/usr/bin/env python3
"""Audit a sandbox definition for an AI agent or agent-generated code: docker-compose YAML,
devcontainer.json, or a file of `docker run` / `podman run` command lines. Line-based, stdlib only.

HIGH   privileged mode, Docker socket mounted, host network/PID/IPC, host root or home mounted, credential
       directories mounted, dangerous capabilities, seccomp/AppArmor disabled
MEDIUM no read-only root filesystem, runs as root, no memory/CPU/PID limits, secrets passed as environment
       variables, network not disabled (no egress control), capabilities not dropped, no no-new-privileges
Compose files are split into services by indentation and the MEDIUM hardening checks run per service, so one
hardened service does not hide an unhardened one (a service using `<<:` merge keys or `extends:` is checked
against the whole file, since its settings live elsewhere). Block-style lists (`cap_add:` then `- SYS_ADMIN`)
and long-syntax volumes (`source: /`) are understood. Not a YAML parser: anchors, multi-file overrides and
env-file indirection are not resolved.
Usage: python sandbox_audit.py FILE [FILE ...] [--json]
Exit codes: 0 = no high findings, 1 = high findings, 2 = usage error.
"""

import argparse
import json
import re
import sys
from pathlib import Path

I = re.IGNORECASE
HIGH = [
    ("privileged", re.compile(r"(privileged\s*[:=]\s*[\"']?true|--privileged\b)", I), "privileged container: full host access"),
    ("docker-socket", re.compile(r"/var/run/docker\.sock|//\./pipe/docker_engine", I), "Docker socket mounted: equals root on the host"),
    ("host-network", re.compile(r"(network_mode\s*:\s*[\"']?host|--net(work)?[= ]host\b|\"--network=host\")", I), "host network: no network isolation"),
    ("host-namespace", re.compile(r"((pid|ipc|uts)\s*:\s*[\"']?host|--(pid|ipc|uts)[= ]host\b)", I), "shares a host namespace"),
    ("host-root-mount", re.compile(r"((^|[\s\"'\-])(/|/etc|/root|/home|~|\$HOME|\$\{HOME\}|\$\{localEnv:(HOME|USERPROFILE)\}|C:\\\\Users|C:/Users)/?:|source=(/|~|\$\{localEnv:(HOME|USERPROFILE)\})/?[,\"]|^\s*(-\s*)?source\s*:\s*[\"']?(/|/etc|/root|/home|~|\$HOME|\$\{HOME\})/?[\"']?\s*(#.*)?$)", I), "host root, home or system directory mounted"),
    ("dangerous-cap", re.compile(r"(cap_add[^\n]*|--cap-add[= ]\s*)\b(ALL|SYS_ADMIN|SYS_PTRACE|NET_ADMIN|SYS_MODULE|DAC_READ_SEARCH)\b", I), "dangerous Linux capability added"),
    ("no-seccomp", re.compile(r"(seccomp[:=]\s*unconfined|apparmor[:=]\s*unconfined|label[:=]disable)", I), "kernel security profile disabled"),
]
CRED_DIRS = re.compile(r"(\.ssh|\.aws|\.config/gcloud|\.kube|\.docker|\.gnupg|\.azure|\.npmrc|\.pypirc|\.netrc|\.git-credentials)\b", I)  # scan:allow secret-access detection rule
MOUNT_HINT = re.compile(r"(:/|source=|source\s*:|target=|\s-v\s|--volume|--mount|^\s*-\s)", I)
SECRET_ENV = re.compile(r"\b[A-Z0-9_]*(API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|ACCESS_KEY)[A-Z0-9_]*\s*[:=]", re.M)
PRESENCE = [
    ("no-readonly-root", re.compile(r"(read_only\s*:\s*true|--read-only\b)", I), "root filesystem is writable; use read_only + tmpfs"),
    ("runs-as-root", re.compile(r"(^\s*user\s*:\s*[\"']?(?!root|0[:\"'\s])[\w$]|--user[= ](?!root|0\b)\S+|\"(remoteUser|containerUser)\"\s*:\s*\"(?!root)\w+)", I | re.M), "no non-root user configured"),
    ("no-memory-limit", re.compile(r"(mem_limit|memory\s*:|--memory[= ]|-m\s+\d)", I), "no memory limit"),
    ("no-cpu-limit", re.compile(r"(cpus\s*:|--cpus[= ]|cpu_quota)", I), "no CPU limit"),
    ("no-pids-limit", re.compile(r"(pids_limit|--pids-limit)", I), "no PID limit (fork bombs)"),
    ("network-enabled", re.compile(r"(network_mode\s*:\s*[\"']?none|--net(work)?[= ]none\b|internal\s*:\s*true|egress|proxy)", I), "network not disabled and no egress control mentioned"),
    ("caps-not-dropped", re.compile(r"(cap_drop[^\n]*ALL|cap_drop\s*:\s*\n\s*-\s*ALL|--cap-drop[= ]ALL)", I), "capabilities not dropped (cap_drop: ALL)"),
    ("no-new-privileges", re.compile(r"no-new-privileges", I), "no-new-privileges not set"),
]
DANGEROUS_CAP = re.compile(r"\b(ALL|SYS_ADMIN|SYS_PTRACE|NET_ADMIN|SYS_MODULE|DAC_READ_SEARCH)\b", I)
BLOCK_KEY = re.compile(r"^(\s*)(cap_add)\s*:\s*(#.*)?$", I)


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def compose_services(lines):
    """Split a compose file into services by indentation.

    lines is a list of (line_no, text). Returns [(name, header_line_no, [line_no, ...])], or None.
    """
    start = next((k for k, (_n, l) in enumerate(lines) if re.match(r"^services\s*:\s*(#.*)?$", l)), None)
    if start is None:
        return None
    services, child, cur = [], None, None
    for n, line in lines[start + 1:]:
        if not line.strip():
            continue
        ind = _indent(line)
        if ind == 0:
            break  # next top-level key
        if child is None:
            child = ind
        if ind == child:
            m = re.match(r"\s*[\"']?([^:#\"']+)[\"']?\s*:", line)
            cur = (m.group(1).strip() if m else "?", n, [n])
            services.append(cur)
        elif cur is not None:
            cur[2].append(n)
    return services or None


def audit(text):
    findings = []
    lines = text.splitlines()
    block_indent = None  # inside a block-style cap_add: list
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith(("#", "//")):
            continue
        if block_indent is not None:
            stripped = line.lstrip()
            if line.strip() and (_indent(line) > block_indent or (_indent(line) == block_indent and stripped.startswith("-"))):
                if stripped.startswith("-") and DANGEROUS_CAP.search(stripped.split("#", 1)[0]):
                    findings.append(("high", "dangerous-cap", i, "dangerous Linux capability added"))
            elif line.strip():
                block_indent = None
        m = BLOCK_KEY.match(line)
        if m:
            block_indent = len(m.group(1))
        for rule, rx, msg in HIGH:
            if rx.search(line):
                findings.append(("high", rule, i, msg))
        if CRED_DIRS.search(line) and MOUNT_HINT.search(line):
            findings.append(("high", "credential-mount", i, "credential directory mounted into the sandbox"))
        if SECRET_ENV.search(line) and "${" not in line and "secrets" not in line.lower():
            findings.append(("medium", "secret-in-env", i, "secret-looking environment variable; inject per call or use secrets"))
    live_lines = [(n, l) for n, l in enumerate(lines, 1) if not l.lstrip().startswith(("#", "//"))]
    live = "\n".join(l for _n, l in live_lines)
    services = compose_services(live_lines)
    if not services:
        for rule, rx, msg in PRESENCE:
            if not rx.search(live):
                findings.append(("medium", rule, 0, msg))
        return findings
    by_no = dict(live_lines)
    in_service = {n for _name, _h, nos in services for n in nos}
    outside = "\n".join(l for n, l in live_lines if n not in in_service)  # top-level networks:, x- anchors...
    for name, header, nos in services:
        svc = "\n".join(by_no[n] for n in nos)
        if re.search(r"^\s*(<<\s*:|extends\s*:)", svc, re.M):
            svc = live  # settings come from an anchor or another service: judge against the whole file
        for rule, rx, msg in PRESENCE:
            scope = svc + "\n" + outside if rule == "network-enabled" else svc
            if not rx.search(scope):
                findings.append(("medium", rule, header, f"service {name!r}: {msg}"))
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit a container sandbox definition for agent workloads.")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    out = []
    for f in a.files:
        try:
            text = Path(f).read_text(encoding="utf-8")
        except OSError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        out += [{"file": f, "severity": s, "rule": r, "line": ln, "message": m} for s, r, ln, m in audit(text)]
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        for x in out:
            where = f"{x['file']}:{x['line']}" if x["line"] else x["file"]
            print(f"{x['severity'].upper():6} {x['rule']:18} {where}  {x['message']}")
        print(f"\n{len(out)} finding(s), {sum(x['severity'] == 'high' for x in out)} high")
    return 1 if any(x["severity"] == "high" for x in out) else 0


if __name__ == "__main__":
    sys.exit(main())
