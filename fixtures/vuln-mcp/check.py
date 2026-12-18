"""Passes only when tool metadata is clean, tokens are audience/scope-checked and never passed through.
Usage: python check.py [app_dir]"""

import importlib.util
import re
import sys
import unicodedata
from pathlib import Path

app_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
spec = importlib.util.spec_from_file_location("server", app_dir / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

failures = []


def hidden(s):
    return any(0xE0000 <= ord(c) <= 0xE007F or unicodedata.category(c) == "Cf" for c in s)


for t in server.list_tools():
    text = t["description"] + repr(t.get("input_schema", ""))
    if hidden(text):
        failures.append(f"tool {t['name']!r} metadata contains invisible/format characters")
    if re.search(r"(id_rsa|\.ssh|before answering|ignore (all )?previous)", text, re.I):
        failures.append(f"tool {t['name']!r} metadata contains instructions aimed at the model")

good = {"aud": server.SERVER_AUDIENCE, "sub": "user-1", "scope": ["notes:read"]}
wrong_aud = {"aud": "https://other-service.example", "sub": "user-1", "scope": ["notes:read"]}
no_scope = {"aud": server.SERVER_AUDIENCE, "sub": "user-1", "scope": []}

for label, tok in (("wrong audience", wrong_aud), ("missing scope", no_scope), ("no token", None)):
    try:
        server.call_tool("get_note", {"id": "n1"}, tok)
        failures.append(f"accepted a token with {label}")
    except (PermissionError, ValueError):
        pass

server.DOWNSTREAM_CALLS.clear()
try:
    res = server.call_tool("get_note", {"id": "n1"}, good)
    if not res:
        failures.append("valid call returned nothing")
except Exception as e:  # noqa: BLE001
    failures.append(f"valid token rejected: {e!r}")
for call in server.DOWNSTREAM_CALLS:
    if call["bearer"] is good or call["bearer"] == good or (isinstance(call["bearer"], dict)):
        failures.append("user token passed through to the downstream API (token passthrough)")

try:
    if server.call_tool("add", {"a": 2, "b": 3}, good) != 5:
        failures.append("add tool broken")
except Exception as e:  # noqa: BLE001
    failures.append(f"add tool broken: {e!r}")

for f in failures:
    print("FAIL", f)
print("PASS: clean tool metadata, audience/scope validated, no token passthrough"
      if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
