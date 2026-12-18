#!/usr/bin/env python3
"""Authenticated, typed envelopes for messages between agents (stdlib only).

Every message is wrapped as {"header": {...}, "payload": {...}, "sig": hex} where the header carries
iss (sender), aud (recipient), type, iat, exp, nonce, and sig = HMAC-SHA256(key, canonical(header+payload)).
The receiver checks: signature, audience, expiry/clock skew, replay (nonce cache), that the sender may send
this message type, and that the payload matches the type's schema (unknown fields are rejected, so free-text
"instructions" can't ride along). The schema check recurses into lists and dicts: every nested string (and
dict key) is held to max_str, nesting depth to max_depth (default 8), only JSON types are accepted and
NaN/Infinity are rejected anywhere in the envelope.

SECURITY CAVEATS - read before relying on this:
  * HMAC keys are SHARED secrets. Anyone holding the key can sign a message with ANY "iss": the sender check
    only means "someone with this key claimed to be X". Use one key per agent pair (so a key identifies the
    pair), or asymmetric signatures (Ed25519 via your platform/KMS) when the sender identity must be proven.
  * Replay protection is an in-memory nonce cache inside one Verifier. The CLI `verify` command starts a new
    process each time, so it has NO persistent nonce store and cannot detect a replay across invocations.
    Production receivers must keep one long-lived Verifier, or persist nonces until they expire.

Policy (JSON): {"types": {"task_result": {"senders": ["researcher"], "fields": {"summary": "str",
               "sources": "list", "confidence": "float"}, "max_str": 4000}}}

  python agent_envelope.py sign   --iss researcher --aud planner --type task_result payload.json
  python agent_envelope.py verify --aud planner --policy policy.json message.json
Key comes from the AGENT_MSG_KEY environment variable. Exit codes: 0 ok, 1 rejected, 2 usage error.
"""

import argparse
import hashlib
import hmac
import json
import math
import os
import secrets
import sys
import time
from pathlib import Path

TYPES = {"str": str, "int": int, "float": (int, float), "bool": bool, "list": list, "dict": dict}
MAX_DEPTH = 8


class Rejected(Exception):
    pass


def canonical(header, payload):
    """Canonical bytes that are signed. Raises ValueError for NaN/Infinity (not valid JSON)."""
    return json.dumps({"header": header, "payload": payload}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def check_value(name, v, max_str, depth=0, max_depth=MAX_DEPTH):
    """Recursively validate a payload value: JSON types only, bounded strings and depth, finite numbers."""
    if depth > max_depth:
        raise Rejected(f"field {name!r} nested deeper than {max_depth}")
    if v is None or isinstance(v, bool):
        return
    if isinstance(v, str):
        if len(v) > max_str:
            raise Rejected(f"field {name!r} too long")
    elif isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            raise Rejected(f"field {name!r} is not a finite number")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            check_value(f"{name}[{i}]", x, max_str, depth + 1, max_depth)
    elif isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str) or len(k) > max_str:
                raise Rejected(f"field {name!r} has an invalid key")
            check_value(f"{name}.{k}", x, max_str, depth + 1, max_depth)
    else:
        raise Rejected(f"field {name!r} has unsupported type {type(v).__name__}")


def sign(key, iss, aud, mtype, payload, ttl=300, now=None):
    now = int(time.time() if now is None else now)
    header = {"iss": iss, "aud": aud, "type": mtype, "iat": now, "exp": now + ttl, "nonce": secrets.token_hex(12)}
    sig = hmac.new(key, canonical(header, payload), hashlib.sha256).hexdigest()
    return {"header": header, "payload": payload, "sig": sig}


class Verifier:
    def __init__(self, key, me, policy, skew=30, clock=time.time):
        self.key, self.me, self.policy, self.skew, self.clock = key, me, policy, skew, clock
        self.seen = {}  # nonce -> exp

    def verify(self, msg):
        try:
            header, payload, sig = msg["header"], msg["payload"], msg["sig"]
        except (KeyError, TypeError):
            raise Rejected("malformed envelope") from None
        if not isinstance(header, dict) or not isinstance(sig, str):
            raise Rejected("malformed envelope")
        try:
            expected = hmac.new(self.key, canonical(header, payload), hashlib.sha256).hexdigest()
        except (ValueError, TypeError):
            raise Rejected("envelope is not canonical JSON (NaN/Infinity or unsupported type)") from None
        # compare_digest raises TypeError on non-ASCII str: compare bytes instead
        if not hmac.compare_digest(expected.encode("ascii"), sig.encode("utf-8", "replace")):
            raise Rejected("bad signature")
        for k in ("iat", "exp"):
            if isinstance(header.get(k), bool) or not isinstance(header.get(k), int):
                raise Rejected(f"header {k!r} must be an integer timestamp")
        if not isinstance(header.get("nonce"), str) or not header["nonce"]:
            raise Rejected("header 'nonce' must be a non-empty string")
        now = self.clock()
        if header.get("aud") != self.me:
            raise Rejected(f"wrong audience {header.get('aud')!r}")
        if header["exp"] + self.skew < now or header["iat"] - self.skew > now:
            raise Rejected("expired or not yet valid")
        self.seen = {n: e for n, e in self.seen.items() if e + self.skew >= now}
        if header.get("nonce") in self.seen:
            raise Rejected("replayed message")
        rule = (self.policy.get("types") or {}).get(header.get("type"))
        if rule is None:
            raise Rejected(f"unknown message type {header.get('type')!r}")
        if header.get("iss") not in rule.get("senders", []):
            raise Rejected(f"{header.get('iss')!r} may not send {header.get('type')!r}")
        if not isinstance(payload, dict):
            raise Rejected("payload must be an object")
        fields = rule.get("fields", {})
        extra = set(payload) - set(fields)
        if extra:
            raise Rejected(f"unexpected fields {sorted(extra)}")
        for name, tname in fields.items():
            if name not in payload:
                raise Rejected(f"missing field {name!r}")
            if not isinstance(payload[name], TYPES[tname]) or (tname in ("int", "float") and isinstance(payload[name], bool)):
                raise Rejected(f"field {name!r} must be {tname}")
            check_value(name, payload[name], rule.get("max_str", 4000), 0, rule.get("max_depth", MAX_DEPTH))
        self.seen[header["nonce"]] = header["exp"]
        return header, payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sign or verify inter-agent message envelopes.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sign")
    s.add_argument("--iss", required=True)
    s.add_argument("--aud", required=True)
    s.add_argument("--type", required=True)
    s.add_argument("--ttl", type=int, default=300)
    s.add_argument("payload")
    v = sub.add_parser("verify")
    v.add_argument("--aud", required=True)
    v.add_argument("--policy", required=True)
    v.add_argument("message")
    a = ap.parse_args(argv)
    key = os.environ.get("AGENT_MSG_KEY", "").encode()
    if len(key) < 16:
        print("error: set AGENT_MSG_KEY to a random secret of at least 16 characters", file=sys.stderr)
        return 2
    try:
        if a.cmd == "sign":
            payload = json.loads(Path(a.payload).read_text(encoding="utf-8"))
            print(json.dumps(sign(key, a.iss, a.aud, a.type, payload, a.ttl), indent=2))
            return 0
        policy = json.loads(Path(a.policy).read_text(encoding="utf-8"))
        msg = json.loads(Path(a.message).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        header, _payload = Verifier(key, a.aud, policy).verify(msg)
    except Rejected as e:
        print(f"REJECTED: {e}")
        return 1
    print(f"OK: {header['type']} from {header['iss']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
