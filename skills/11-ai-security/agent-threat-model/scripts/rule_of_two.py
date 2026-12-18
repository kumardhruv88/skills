#!/usr/bin/env python3
"""Check an agent design against Meta's "Agents Rule of Two" / Willison's "lethal trifecta".

Within one model context an agent should have AT MOST TWO of:
  [A] untrusted input     - reads content an attacker can influence (web, email, docs, tickets, tool output)
  [B] sensitive access    - can read private data, secrets or sensitive systems
  [C] external effect     - can communicate externally or change state (send, write, pay, run code)
All three together means a prompt injection can steal or act. Then the context must not run autonomously:
every [C] tool needs human approval (reported as SUPERVISED), or the design must be split.

Input: a JSON file (or - for stdin):
{
  "agent": "support-bot",
  "contexts": [
    {"name": "triage",
     "tools": [
       {"name": "read_email", "untrusted_output": true},
       {"name": "lookup_order", "sensitive": true},
       {"name": "send_email", "external": true, "approval": false}
     ],
     "untrusted_inputs": ["customer chat"]}
  ]
}
Tool flags: untrusted_output, sensitive, external, state_change, approval (optional; when present they must be
JSON booleans true/false - a string such as "false" is rejected with exit 2, never read as truthy).

Exit codes: 0 = no violations, 1 = at least one context violates the rule, 2 = bad input.
Usage: python rule_of_two.py design.json [--json]
"""

import argparse
import json
import sys
from pathlib import Path


FLAGS = ("untrusted_output", "sensitive", "external", "state_change", "approval")


def validate(ctx):
    """Raise ValueError unless ctx is well-formed with real JSON booleans for every tool flag."""
    if not isinstance(ctx, dict):
        raise ValueError("each context must be a JSON object")
    where = f"context {ctx.get('name', '?')!r}"
    tools = ctx.get("tools", [])
    if not isinstance(tools, list):
        raise ValueError(f"{where}: 'tools' must be a list")
    for t in tools:
        if not isinstance(t, dict) or not isinstance(t.get("name"), str):
            raise ValueError(f"{where}: each tool must be an object with a string 'name'")
        for flag in FLAGS:
            if flag in t and not isinstance(t[flag], bool):
                raise ValueError(f"{where}: tool {t['name']!r} flag {flag!r} must be true or false, got {t[flag]!r}")
    for key in ("untrusted_inputs", "sensitive_data"):
        v = ctx.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise ValueError(f"{where}: {key!r} must be a list of strings")


def assess(ctx):
    validate(ctx)
    tools = ctx.get("tools", [])
    a = [t["name"] for t in tools if t.get("untrusted_output")] + list(ctx.get("untrusted_inputs", []))
    b = [t["name"] for t in tools if t.get("sensitive")] + list(ctx.get("sensitive_data", []))
    c_tools = [t for t in tools if t.get("external") or t.get("state_change")]
    c = [t["name"] for t in c_tools]
    unapproved = [t["name"] for t in c_tools if not t.get("approval")]
    count = sum(bool(x) for x in (a, b, c))
    if count < 3:
        verdict = "OK"
    elif unapproved:
        verdict = "VIOLATION"
    else:
        verdict = "SUPERVISED"
    advice = []
    if verdict == "VIOLATION":
        advice = [
            f"Require human approval for: {', '.join(unapproved)}",
            "Or split the work: a quarantined context reads untrusted content and returns only structured, "
            "validated data (no free text) to a privileged context that never sees the raw content",
            "Or remove one leg: drop sensitive access, or make external tools write to a draft/outbox a human sends",
        ]
    elif verdict == "SUPERVISED":
        advice = ["All three properties present; safe only while every external/state-changing call is approved "
                  "by a human who sees the exact arguments. Watch for approval fatigue."]
    return {"context": ctx.get("name", "?"), "untrusted_input": a, "sensitive_access": b,
            "external_effect": c, "unapproved_effects": unapproved, "verdict": verdict, "advice": advice}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("design", help="JSON design file, or - for stdin")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    try:
        raw = sys.stdin.read() if args.design == "-" else Path(args.design).read_text(encoding="utf-8")
        design = json.loads(raw)
        contexts = design["contexts"]
        if not isinstance(contexts, list) or not contexts:
            raise ValueError("'contexts' must be a non-empty list")
        results = [assess(c) for c in contexts]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"agent": design.get("agent"), "results": results}, indent=2))
    else:
        print(f"Agent: {design.get('agent', '?')}")
        for r in results:
            print(f"\n[{r['verdict']}] context '{r['context']}'")
            for key, label in (("untrusted_input", "A untrusted input"), ("sensitive_access", "B sensitive access"),
                               ("external_effect", "C external effect")):
                print(f"  {label:20} {', '.join(r[key]) or '-'}")
            for line in r["advice"]:
                print(f"  -> {line}")
    return 1 if any(r["verdict"] == "VIOLATION" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
