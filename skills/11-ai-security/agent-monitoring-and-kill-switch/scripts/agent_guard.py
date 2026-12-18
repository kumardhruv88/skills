#!/usr/bin/env python3
"""Runtime guard for agent loops: budgets, loop detection, circuit breaker, scope checks and a kill switch.

Library (wrap your agent loop):
    guard = AgentGuard(limits, log_path="agent-events.jsonl")
    guard.before_tool("search", {"q": "..."})   # raises Halt if the run must stop
    guard.after_tool(ok=True)
    guard.add_usage(tokens=1200, cost=0.002)

CLI (offline replay of a recorded trace, to tune limits or investigate an incident):
    python agent_guard.py trace.jsonl [--limits limits.json] [--json]
Trace lines: {"type": "tool", "tool": "...", "args": {...}, "ok": true} | {"type": "usage", "tokens": n, "cost": x}
Exit codes: 0 = run stays within limits, 1 = guard would halt, 2 = usage error.

Limits (all optional): max_steps, max_tool_calls {tool: n}, max_tokens, max_cost, max_seconds,
repeat_limit (identical tool+args calls), consecutive_error_limit, allowed_tools [list],
kill_switch_file (path; existing file stops every guarded run), kill_switch_env (env var name set to "1").
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter

DEFAULT_LIMITS = {"max_steps": 50, "max_tokens": 200_000, "max_cost": 1.0, "max_seconds": 900,
                  "repeat_limit": 3, "consecutive_error_limit": 4, "max_tool_calls": {}}


class Halt(Exception):
    """Raised when the agent run must stop. .reason is machine-readable."""

    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


class AgentGuard:
    def __init__(self, limits=None, log_path=None, clock=time.monotonic, run_id=None):
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        self.log_path, self.clock = log_path, clock
        self.run_id = run_id or hashlib.sha256(str(time.time()).encode()).hexdigest()[:12]
        self.start = clock()
        self.steps, self.tokens, self.cost, self.consecutive_errors = 0, 0, 0.0, 0
        self.per_tool, self.signatures = Counter(), Counter()
        self.halted = None

    # -- helpers
    def _log(self, event, **data):
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"run": self.run_id, "t": round(self.clock() - self.start, 3), "event": event, **data},
                                   default=str) + "\n")

    def _halt(self, reason, detail):
        self.halted = (reason, detail)
        self._log("halt", reason=reason, detail=detail)
        raise Halt(reason, detail)

    def check_kill_switch(self):
        f, env = self.limits.get("kill_switch_file"), self.limits.get("kill_switch_env")
        if f and os.path.exists(f):
            self._halt("kill-switch", f"file {f} present")
        if env and os.environ.get(env) == "1":
            self._halt("kill-switch", f"env {env}=1")

    # -- hooks
    def before_tool(self, tool, args=None):
        if self.halted:
            raise Halt(*self.halted)
        self.check_kill_switch()
        L = self.limits
        allowed = L.get("allowed_tools")
        if allowed is not None and tool not in allowed:
            self._halt("out-of-scope-tool", f"{tool!r} is not in allowed_tools")
        self.steps += 1
        if self.steps > L["max_steps"]:
            self._halt("max-steps", f"{self.steps} > {L['max_steps']}")
        self.per_tool[tool] += 1
        cap = (L.get("max_tool_calls") or {}).get(tool)
        if cap is not None and self.per_tool[tool] > cap:
            self._halt("tool-budget", f"{tool} called {self.per_tool[tool]} times (max {cap})")
        sig = hashlib.sha256(json.dumps([tool, args], sort_keys=True, default=str).encode()).hexdigest()
        self.signatures[sig] += 1
        if self.signatures[sig] > L["repeat_limit"]:
            self._halt("loop", f"identical {tool} call repeated {self.signatures[sig]} times")
        if self.clock() - self.start > L["max_seconds"]:
            self._halt("time-budget", f"run exceeded {L['max_seconds']}s")
        self._log("tool", tool=tool, args=args)

    def after_tool(self, ok=True, error=None):
        if ok:
            self.consecutive_errors = 0
        else:
            self.consecutive_errors += 1
            self._log("tool-error", error=str(error)[:300] if error else None)
            if self.consecutive_errors >= self.limits["consecutive_error_limit"]:
                self._halt("circuit-breaker", f"{self.consecutive_errors} consecutive tool errors")

    def add_usage(self, tokens=0, cost=0.0):
        self.tokens += tokens
        self.cost += cost
        if self.tokens > self.limits["max_tokens"]:
            self._halt("token-budget", f"{self.tokens} tokens > {self.limits['max_tokens']}")
        if self.cost > self.limits["max_cost"]:
            self._halt("cost-budget", f"${self.cost:.4f} > ${self.limits['max_cost']}")

    def summary(self):
        return {"run": self.run_id, "steps": self.steps, "tokens": self.tokens, "cost": round(self.cost, 6),
                "per_tool": dict(self.per_tool), "halted": self.halted}


def replay(events, limits):
    """Feed a recorded trace through the guard; return (summary, halt or None)."""
    guard = AgentGuard(limits, clock=lambda: 0.0)
    try:
        for e in events:
            if e.get("type") == "tool":
                guard.before_tool(e["tool"], e.get("args"))
                guard.after_tool(ok=e.get("ok", True), error=e.get("error"))
            elif e.get("type") == "usage":
                guard.add_usage(e.get("tokens", 0), e.get("cost", 0.0))
    except Halt as h:
        return guard.summary(), h
    return guard.summary(), None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay an agent trace through the runtime guard.")
    ap.add_argument("trace")
    ap.add_argument("--limits")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        limits = json.load(open(a.limits, encoding="utf-8")) if a.limits else {}
        events = [json.loads(l) for l in open(a.trace, encoding="utf-8") if l.strip()]
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    summary, halt = replay(events, limits)
    out = {**summary, "verdict": "halt" if halt else "ok",
           "reason": halt.reason if halt else None, "detail": halt.detail if halt else None}
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"steps={summary['steps']} tokens={summary['tokens']} cost=${summary['cost']} tools={summary['per_tool']}")
        print(f"verdict: {'HALT (' + halt.reason + '): ' + halt.detail if halt else 'OK - within limits'}")
    return 1 if halt else 0


if __name__ == "__main__":
    sys.exit(main())
