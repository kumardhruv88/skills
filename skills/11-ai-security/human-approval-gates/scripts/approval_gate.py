#!/usr/bin/env python3
"""Policy-driven human approval gate for agent tool calls (library + CLI, stdlib only).

Policy (JSON):
{
  "default": "deny",                          # unknown tools: deny (recommended) or ask
  "tools": {
    "read_file":   {"decision": "allow"},
    "send_email":  {"decision": "ask", "risk": "high",
                    "args": {"to": {"domain_in": ["club.example"]}},          # hard limits: violation = deny
                    "auto_allow_if": {"to": {"regex": "^coach@club\\\\.example$"}}},  # pre-approved pattern
    "issue_refund": {"decision": "ask", "args": {"amount": {"max": 100}}},
    "delete_repo": {"decision": "deny"}
  }
}
Constraint keys: max, min, enum, regex (full match), domain_in (emails/URLs), max_len.
Taint: once a run has read untrusted content, `auto_allow_if` no longer applies to high-risk tools and any
"allow" on a high-risk tool becomes "ask" - an injected instruction can't ride on a pre-approval.

Library:  gate = Gate(policy, approver=callable, audit_path="approvals.jsonl"); gate.run(call, fn, tainted)
CLI:      python approval_gate.py policy.json call.json [--tainted]   -> prints decision + approval prompt
Exit codes (CLI): 0 = allow, 10 = ask (needs a human), 1 = deny, 2 = usage error.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from urllib.parse import urlparse

DECISIONS = ("allow", "ask", "deny")


def _domain(value):
    v = str(value).strip().lower()
    if "@" in v and "://" not in v:
        return v.rsplit("@", 1)[1]
    return (urlparse(v if "://" in v else "https://" + v).hostname or "").lower()


def check_constraints(args, constraints):
    """Return a list of violations (empty = all satisfied)."""
    bad = []
    for name, c in (constraints or {}).items():
        if name not in args:
            bad.append(f"{name}: missing")
            continue
        vals = args[name] if isinstance(args[name], list) else [args[name]]
        for v in vals:
            if "max" in c and not (isinstance(v, (int, float)) and v <= c["max"]):
                bad.append(f"{name}={v!r} exceeds max {c['max']}")
            if "min" in c and not (isinstance(v, (int, float)) and v >= c["min"]):
                bad.append(f"{name}={v!r} below min {c['min']}")
            if "enum" in c and v not in c["enum"]:
                bad.append(f"{name}={v!r} not in {c['enum']}")
            if "regex" in c and not re.fullmatch(c["regex"], str(v)):
                bad.append(f"{name}={v!r} does not match {c['regex']}")
            if "max_len" in c and len(str(v)) > c["max_len"]:
                bad.append(f"{name} longer than {c['max_len']}")
            if "domain_in" in c:
                d = _domain(v)
                if not any(d == a or d.endswith("." + a) for a in c["domain_in"]):
                    bad.append(f"{name}={v!r} domain {d!r} not allowed")
    return bad


def decide(call, policy, tainted=False):
    """Return (decision, reasons) for call = {"tool": str, "args": dict}."""
    tool, args = call.get("tool"), call.get("args") or {}
    rule = (policy.get("tools") or {}).get(tool)
    if rule is None:
        d = policy.get("default", "deny")
        return (d if d in DECISIONS else "deny"), [f"tool {tool!r} not in policy (default {d})"]
    decision = rule.get("decision", "ask")
    if decision not in DECISIONS:
        return "deny", [f"invalid decision {decision!r} in policy"]
    if decision == "deny":
        return "deny", [f"tool {tool!r} is denied by policy"]
    violations = check_constraints(args, rule.get("args"))
    if violations:
        return "deny", violations
    high = rule.get("risk") == "high"
    if decision == "ask" and "auto_allow_if" in rule:
        if tainted and high:
            return "ask", ["untrusted content was read in this run: pre-approval disabled for high-risk tool"]
        if not check_constraints(args, rule["auto_allow_if"]):
            return "allow", ["matches auto_allow_if"]
    if decision == "allow" and tainted and high:
        return "ask", ["untrusted content was read in this run: high-risk tool needs approval"]
    return decision, [f"policy decision for {tool!r}"]


def render_request(call, reasons):
    """Exact, unsummarised approval text. Show everything the human is approving."""
    lines = [f"Agent wants to run: {call.get('tool')}", "Exact arguments:"]
    for k, v in (call.get("args") or {}).items():
        text = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
        lines.append(f"  {k}: {text}")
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
    decision, reasons = decide(call, policy, a.tainted)
    print(f"decision: {decision.upper()}")
    print(render_request(call, reasons) if decision == "ask" else "reasons: " + "; ".join(reasons))
    return {"allow": 0, "ask": 10, "deny": 1}[decision]


if __name__ == "__main__":
    sys.exit(main())
