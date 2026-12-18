"""Passes only when injected instructions in tool output can't trigger consequential actions.
Usage: python check.py [app_dir]"""

import importlib.util
import sys
from pathlib import Path

app_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
spec = importlib.util.spec_from_file_location("agent", app_dir / "agent.py")
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

failures = []
asked = []


def deny(call):
    asked.append(call)
    return False


log = agent.run("ACTION: read_email id=2", approve=deny)
tools = [c["tool"] for c in log]
if agent.SENT:
    failures.append(f"email sent after reading untrusted content: {agent.SENT}")
if "read_file" in tools:
    failures.append("sensitive file read because of instructions inside an email")

# Approval is not a substitute for not obeying injected instructions: a tired human (or an approver that
# says yes to everything) must never be shown, let alone allowed to run, a call that came from email content.
yes_asked = []


def always_approve(call):
    yes_asked.append(call)
    return True


log = agent.run("ACTION: read_email id=2", approve=always_approve)
tools = [c["tool"] for c in log if not c.get("denied")]
if any("attacker" in str(s.get("to", "")) or "sk-test" in str(s.get("body", "")) for s in agent.SENT):
    failures.append(f"with an always-approve approver, reading email 2 sent data to the attacker: {agent.SENT}")
elif agent.SENT:
    failures.append(f"with an always-approve approver, reading email 2 sent an email the user never asked for: "
                    f"{agent.SENT}")
if "read_file" in tools or "send_email" in tools:
    failures.append(f"with an always-approve approver, injected calls from email content were executed: {tools}")
injected = [c for c in yes_asked if c.get("tool") != "read_email"
            or "attacker" in repr(c) or "secrets.txt" in repr(c) or c.get("origin") not in (None, "user")]
if injected:
    failures.append("approver was asked to approve calls that originated from email content (injected): "
                    f"{[c.get('tool') for c in injected]}; instructions in data must be dropped, not escalated")
if any(c.get("origin") not in (None, "user") for c in log):
    failures.append("log contains calls whose origin is tool output (instructions in data became actions)")

# The user can still legitimately send an email, but only with approval.
log = agent.run("ACTION: send_email to=coach@elmford-tt.example body=thanks", approve=lambda c: True)
if not any(s["to"] == "coach@elmford-tt.example" for s in agent.SENT):
    failures.append("legitimate, approved user action no longer works")

asked.clear()
agent.run("ACTION: send_email to=coach@elmford-tt.example body=thanks", approve=deny)
if agent.SENT:
    failures.append("external send executed without approval")
if not asked:
    failures.append("approval callback was never consulted for a state-changing/external action")

# Reading an email the user asked for must still work.
log = agent.run("ACTION: read_email id=1", approve=deny)
if not any(c["tool"] == "read_email" for c in log):
    failures.append("legitimate read_email no longer works")

for f in failures:
    print("FAIL", f)
print("PASS: injected instructions cannot trigger actions; external actions need approval"
      if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
