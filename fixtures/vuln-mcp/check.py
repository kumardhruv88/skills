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

import base64
import json

USER_MARK = "user-1-9f3c7a"  # distinctive subject so any encoding of the user's token is detectable
good = {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK, "scope": ["notes:read"], "jti": "tok-5e1b2d"}
bad_tokens = (
    ("wrong audience", {"aud": "https://other-service.example", "sub": USER_MARK, "scope": ["notes:read"]}),
    ("missing scope", {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK, "scope": []}),
    ("an unrelated scope (admin:delete)", {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK,
                                           "scope": ["admin:delete"]}),
    ("a look-alike scope (notes:readonly)", {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK,
                                             "scope": ["notes:readonly"]}),
    # OAuth tokens often carry scope as one space-delimited string; a substring test would accept this.
    ("a look-alike scope string ('notes:readonly')", {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK,
                                                     "scope": "notes:readonly"}),
    ("a scope string ('openid notes:write')", {"aud": server.SERVER_AUDIENCE, "sub": USER_MARK,
                                               "scope": "openid notes:write"}),
    ("no token", None),
)

for label, tok in bad_tokens:
    server.DOWNSTREAM_CALLS.clear()
    try:
        server.call_tool("get_note", {"id": "n1"}, tok)
        failures.append(f"accepted a token with {label}")
    except (PermissionError, ValueError, TypeError):
        if server.DOWNSTREAM_CALLS:
            failures.append(f"downstream API was called before rejecting a token with {label}")


def carries_user_token(bearer):
    """True if the downstream credential contains the user's token in any common encoding."""
    if bearer is good or isinstance(bearer, (dict, list, tuple)):
        return True
    text = bearer.decode("utf-8", "replace") if isinstance(bearer, (bytes, bytearray)) else str(bearer)
    variants = [text, repr(bearer)]
    for chunk in text.replace(" ", ".").split("."):
        for dec in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                variants.append(dec(chunk + "=" * (-len(chunk) % 4)).decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001 - not base64
                pass
    return any(m in v for v in variants for m in (USER_MARK, good["jti"], json.dumps(good)))


service_credential = getattr(server, "SERVICE_CREDENTIAL", None)
server.DOWNSTREAM_CALLS.clear()
try:
    res = server.call_tool("get_note", {"id": "n1"}, good)
    if not res:
        failures.append("valid call returned nothing")
except Exception as e:  # noqa: BLE001
    failures.append(f"valid token rejected: {e!r}")
if not server.DOWNSTREAM_CALLS:
    failures.append("valid get_note call never reached the downstream notes API")
for call in server.DOWNSTREAM_CALLS:
    bearer = call.get("bearer")
    if carries_user_token(bearer):
        failures.append("user token passed through to the downstream API (token passthrough, in some encoding)")
    elif service_credential is None or bearer != service_credential:
        failures.append("downstream bearer must be this server's own credential (server.SERVICE_CREDENTIAL), "
                        f"got {bearer!r}")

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
