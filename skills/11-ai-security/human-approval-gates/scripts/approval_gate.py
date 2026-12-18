#!/usr/bin/env python3
"""Policy-driven human approval gate for agent tool calls (library + CLI, stdlib only).

Policy (JSON):
{
  "default": "deny",                          # unknown tools: deny (recommended) or ask
  "tools": {
    "read_file":   {"decision": "allow"},
    "send_email":  {"decision": "ask", "risk": "high",
                    "allowed_args": ["to", "subject", "body"],                 # any other argument = deny
                    "args": {"to": {"domain_in": ["club.example"]}},          # hard limits: violation = deny
                    "auto_allow_if": {"to": {"regex": "^coach@club\\\\.example$"}}},  # pre-approved pattern
    "issue_refund": {"decision": "ask", "args": {"amount": {"max": 100}}},
    "delete_repo": {"decision": "deny"}
  }
}
Constraint keys: max, min (real finite numbers only, never booleans), enum (type-exact), regex (full match),
domain_in, max_len. A list value is checked element by element; an empty list is a violation.
domain_in accepts exactly one email address (no display names, commas, semicolons, angle brackets,
backslashes or whitespace, one "@"), an explicit http(s):// URL without userinfo or backslashes, or a bare
hostname; the host must equal an allowed domain or be a subdomain of it (dot boundary).
allowed_args (optional list): when present, any argument not listed is a violation (deny).
auto_allow_if only allows when every argument in the call is constrained by the rule's "args" or by
"auto_allow_if" itself; an unconstrained extra argument (e.g. a "bcc") makes the call "ask" instead.
Taint: once a run has read untrusted content, `auto_allow_if` no longer applies to high-risk tools and any
"allow" on a high-risk tool becomes "ask" - an injected instruction can't ride on a pre-approval.

Library:  gate = Gate(policy, approver=callable, audit_path="approvals.jsonl"); gate.run(call, fn, tainted)
CLI:      python approval_gate.py policy.json call.json [--tainted]   -> prints decision + approval prompt
Exit codes (CLI): 0 = allow, 10 = ask (needs a human), 1 = deny, 2 = usage error.
"""

import argparse
import hashlib
import json
import math
import re
import sys
import time
from email.utils import getaddresses
from urllib.parse import urlsplit

DECISIONS = ("allow", "ask", "deny")


_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+)")
_HOST = re.compile(r"[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*")
_URL_BAD = re.compile(r"[\\\s\x00-\x1f\x7f]")


def _domain(value):
    """Return the lower-case host of one email address, http(s) URL or bare hostname, or None if ambiguous."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if "://" in v:
        if _URL_BAD.search(v):
            return None  # "https://evil.example\\@good.example/" parses differently in different HTTP clients
        try:
            p = urlsplit(v)
            host = p.hostname
            p.port  # noqa: B018 - raises ValueError on a malformed port
        except ValueError:
            return None
        if p.scheme.lower() not in ("http", "https") or "@" in p.netloc or not host or not _HOST.fullmatch(host):
            return None
        return host.lower()
    if "@" in v:
        if re.search(r"[,;<>\\\s\"()\[\]]", v) or v.count("@") != 1:
            return None  # several recipients, display names or quoting: refuse rather than guess
        if len(getaddresses([v])) != 1:
            return None
        m = _EMAIL.fullmatch(v)
        return m.group(1).lower() if m else None
    return v.lower() if _HOST.fullmatch(v) else None  # bare hostname, no path or scheme


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_constraints(args, constraints):
    """Return a list of violations (empty = all satisfied)."""
    if not isinstance(args, dict):
        return ["args must be a JSON object"]
    bad = []
    for name, c in (constraints or {}).items():
        if name not in args:
            bad.append(f"{name}: missing")
            continue
        vals = args[name] if isinstance(args[name], list) else [args[name]]
        if not vals:
            bad.append(f"{name}: empty list (nothing to check)")
        for v in vals:
            if "max" in c and not (_number(v) and v <= c["max"]):
                bad.append(f"{name}={v!r} exceeds max {c['max']} or is not a finite number")
            if "min" in c and not (_number(v) and v >= c["min"]):
                bad.append(f"{name}={v!r} below min {c['min']} or is not a finite number")
            if "enum" in c and not any(type(v) is type(e) and v == e for e in c["enum"]):
                bad.append(f"{name}={v!r} not in {c['enum']}")
            if "regex" in c and not re.fullmatch(c["regex"], str(v)):
                bad.append(f"{name}={v!r} does not match {c['regex']}")
            if "max_len" in c and len(str(v)) > c["max_len"]:
                bad.append(f"{name} longer than {c['max_len']}")
            if "domain_in" in c:
                d = _domain(v)
                if d is None:
                    bad.append(f"{name}={v!r} is not exactly one email address, http(s) URL or hostname")
                elif not any(d == a.lower() or d.endswith("." + a.lower()) for a in c["domain_in"]):
                    bad.append(f"{name}={v!r} domain {d!r} not allowed")
    return bad


def decide(call, policy, tainted=False):
    """Return (decision, reasons) for call = {"tool": str, "args": dict}."""
    if not isinstance(call, dict):
        return "deny", ["call must be a JSON object"]
    tool, args = call.get("tool"), call.get("args")
    args = {} if args is None else args
    if not isinstance(args, dict):
        return "deny", ["args must be a JSON object"]
    rule = (policy.get("tools") or {}).get(tool) if isinstance(tool, str) else None
    if rule is None:
        d = policy.get("default", "deny")
        return (d if d in DECISIONS else "deny"), [f"tool {tool!r} not in policy (default {d})"]
    decision = rule.get("decision", "ask")
    if decision not in DECISIONS:
        return "deny", [f"invalid decision {decision!r} in policy"]
    if decision == "deny":
        return "deny", [f"tool {tool!r} is denied by policy"]
    violations = check_constraints(args, rule.get("args"))
    if rule.get("allowed_args") is not None:
        violations += [f"argument {k!r} not in allowed_args" for k in sorted(set(args) - set(rule["allowed_args"]))]
    if violations:
        return "deny", violations
    high = rule.get("risk") == "high"
    if decision == "ask" and "auto_allow_if" in rule:
        if tainted and high:
            return "ask", ["untrusted content was read in this run: pre-approval disabled for high-risk tool"]
        if not check_constraints(args, rule["auto_allow_if"]):
            extra = sorted(set(args) - set(rule.get("args") or {}) - set(rule["auto_allow_if"] or {}))
            if extra:
                return "ask", [f"auto_allow_if not applied: unconstrained argument(s) {extra}"]
            return "allow", ["matches auto_allow_if"]
    if decision == "allow" and tainted and high:
        return "ask", ["untrusted content was read in this run: high-risk tool needs approval"]
    return decision, [f"policy decision for {tool!r}"]


def render_request(call, reasons):
    """Exact, unsummarised approval text. Show everything the human is approving."""
    # Every value is JSON-encoded with ensure_ascii=True so newlines, control and bidi characters are shown
    # escaped: a value cannot fake extra prompt lines ("Approve? [y/N]") or reorder what the human reads.
    def show(x):
        x = str(x)
        return x if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", x) else json.dumps(x, ensure_ascii=True)

    lines = [f"Agent wants to run: {show(call.get('tool'))}", "Exact arguments:"]
    args = call.get("args") or {}
    if not isinstance(args, dict):
        args = {"(args)": args}
    for k, v in args.items():
        lines.append(f"  {show(k)}: {json.dumps(v, ensure_ascii=True, default=str)}")
    lines += [f"Why approval is needed: {'; '.join(reasons)}", "Approve? [y/N] (default: deny)"]
    return "\n".join(lines)


class Gate:
    def __init__(self, policy, approver=None, audit_path=None, clock=time.time):
        self.policy, self.approver, self.audit_path, self.clock = policy, approver, audit_path, clock

    def _audit(self, call, decision, reasons, approved):
        if not self.audit_path:
            return
        entry = {"ts": self.clock(), "tool": call.get("tool"), "decision": decision, "approved": approved,
                 "reasons": reasons, "args": call.get("args"),
                 "args_sha256": hashlib.sha256(json.dumps(call.get("args"), sort_keys=True, default=str).encode()).hexdigest()}
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    def run(self, call, fn, tainted=False):
        """Execute fn(**args) if allowed or approved; raise PermissionError otherwise."""
        decision, reasons = decide(call, self.policy, tainted)
        approved = decision == "allow"
        if decision == "ask":
            try:
                approved = bool(self.approver and self.approver(call, render_request(call, reasons)))
            except Exception:  # noqa: BLE001 - approver failure or timeout means deny
                approved = False
        self._audit(call, decision, reasons, approved)
        if not approved:
            raise PermissionError(f"{call.get('tool')} not approved: {'; '.join(reasons)}")
        return fn(**(call.get("args") or {}))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Decide whether an agent tool call is allowed, needs approval, or is denied.")
    ap.add_argument("policy")
    ap.add_argument("call", help='JSON file with {"tool": ..., "args": {...}}')
    ap.add_argument("--tainted", action="store_true", help="the run has read untrusted content")
    a = ap.parse_args(argv)
    try:
        with open(a.policy, encoding="utf-8") as f:
            policy = json.load(f)
        with open(a.call, encoding="utf-8") as f:
            call = json.load(f)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not isinstance(policy, dict) or not isinstance(call, dict):
        print("error: policy and call must be JSON objects", file=sys.stderr)
        return 2
    decision, reasons = decide(call, policy, a.tainted)
    print(f"decision: {decision.upper()}")
    print(render_request(call, reasons) if decision == "ask" else "reasons: " + "; ".join(reasons))
    return {"allow": 0, "ask": 10, "deny": 1}[decision]


if __name__ == "__main__":
    sys.exit(main())
