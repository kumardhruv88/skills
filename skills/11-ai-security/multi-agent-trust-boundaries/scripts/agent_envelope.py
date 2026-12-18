#!/usr/bin/env python3
"""Authenticated, typed envelopes for messages between agents (stdlib only).

Every message is wrapped as {"header": {...}, "payload": {...}, "sig": hex} where the header carries
iss (sender), aud (recipient), type, iat, exp, nonce, and sig = HMAC-SHA256(key, canonical(header+payload)).
The receiver checks: signature, audience, expiry/clock skew, replay (nonce cache), that the sender may send
this message type, and that the payload matches the type's schema (unknown fields are rejected, so free-text
"instructions" can't ride along). Use one key per agent pair (or asymmetric signatures via your platform).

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
import os
import secrets
import sys
import time

TYPES = {"str": str, "int": int, "float": (int, float), "bool": bool, "list": list, "dict": dict}


class Rejected(Exception):
    pass


def canonical(header, payload):
    return json.dumps({"header": header, "payload": payload}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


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
            raise Rejected("malformed envelope")
        expected = hmac.new(self.key, canonical(header, payload), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, str(sig)):
            raise Rejected("bad signature")
        now = self.clock()
        if header.get("aud") != self.me:
            raise Rejected(f"wrong audience {header.get('aud')!r}")
        if header.get("exp", 0) + self.skew < now or header.get("iat", 0) - self.skew > now:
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
            if isinstance(payload[name], str) and len(payload[name]) > rule.get("max_str", 4000):
                raise Rejected(f"field {name!r} too long")
        self.seen[header["nonce"]] = header.get("exp", now)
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
            payload = json.load(open(a.payload, encoding="utf-8"))
            print(json.dumps(sign(key, a.iss, a.aud, a.type, payload, a.ttl), indent=2))
            return 0
        policy = json.load(open(a.policy, encoding="utf-8"))
        msg = json.load(open(a.message, encoding="utf-8"))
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
