#!/usr/bin/env python3
"""Redact PII and secrets from text before it reaches a model, a log, a trace or an eval dataset.

Detects (regex + checksums, stdlib only): private key blocks (PEM and PGP), provider API keys/tokens (OpenAI,
Anthropic, AWS AKIA/ASIA key IDs, GitHub, GitLab, Slack, Google, Hugging Face, Stripe), AWS secret access keys
(in an aws_secret_access_key context), Authorization / Bearer tokens, passwords in URLs (only the password
is replaced), JWTs, emails, payment cards (Luhn), IBANs (mod-97), US SSNs, Indian PAN, IPv4 addresses and
phone numbers (dotted digit groups such as versions are not treated as phones). Names and addresses need NER: use Presidio
(MIT) for those; this script is the fast, dependency-free first layer.

Replacement is consistent per value: the same email becomes <EMAIL_1> everywhere, so the model can still
reason ("reply to <EMAIL_1>"). With --map, a JSON mapping is written so an app can restore values in the
model's answer *outside* the model. The map is sensitive: store it like the original data.

Usage: python redact.py FILE [--map map.json] [--mask] [--only email,card] [--json]   (FILE "-" = stdin)
       python redact.py --restore map.json FILE
Exit codes: 0 = nothing found, 1 = something redacted, 2 = usage error.
"""

import argparse
import ipaddress
import json
import re
import sys
from pathlib import Path

class _PrivateKeys:
    """PEM / PGP private-key blocks, found with str.find so hostile input cannot make it quadratic.

    Mimics the small part of the re.Pattern interface that Redactor uses (.sub with a callable).
    A BEGIN line without a matching END line within MAX_BODY characters is still redacted together with
    the base64-looking lines that follow it: a truncated key in a log is still a leaked key.
    """

    BEGIN = re.compile(r"-----BEGIN ((?:[A-Z0-9]+ ){0,4}PRIVATE KEY(?: BLOCK)?)-----")
    TAIL = re.compile(r"(?:\r?\n[A-Za-z0-9+/=:. -]{0,200}(?=\r?\n|$)){0,1000}")
    MAX_BODY = 32768

    class _M:
        def __init__(self, value):
            self.value = value

        def group(self, _n=0):
            return self.value

    groupindex = {}

    def sub(self, fn, text):
        out, pos = [], 0
        while True:
            m = self.BEGIN.search(text, pos)
            if not m:
                break
            footer = f"-----END {m.group(1)}-----"
            stop = text.find(footer, m.end(), m.end() + self.MAX_BODY + len(footer))
            end = stop + len(footer) if stop >= 0 else self.TAIL.match(text, m.end()).end()
            out.append(text[pos:m.start()])
            out.append(fn(self._M(text[m.start():end])))
            pos = end
        out.append(text[pos:])
        return "".join(out)


# (kind, regex, validator) - order matters: specific before generic. A pattern with a named group "v" replaces
# only that group (the password in a URL, the token after "Bearer") and keeps the surrounding context.
PATTERNS = [
    ("PRIVATE_KEY", _PrivateKeys(), None),
    ("API_KEY", re.compile(r"\b(sk-ant-[A-Za-z0-9_-]{20,}|sk-(proj-)?[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|"
                           r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_-]{20,}|"
                           r"xox[abposr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|"
                           r"[rs]k_(live|test)_[A-Za-z0-9]{20,})\b"), None),
    ("AWS_SECRET", re.compile(r"(?i)\baws_?secret_?(?:access_?)?key[\"']?\s{0,5}[:=]\s{0,5}[\"']?"
                              r"(?P<v>[A-Za-z0-9/+=]{40})(?![A-Za-z0-9/+=])"), None),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), None),
    ("AUTH_TOKEN", re.compile(r"(?i)(?:\bauthorization[\"']?\s{0,5}[:=]\s{0,5}[\"']?(?:(?:bearer|basic|token|bot|digest)[ \t]+)?"
                              r"|\bbearer[ \t]+)(?P<v>[A-Za-z0-9._~+/=-]{12,})"), None),
    ("PASSWORD", re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]{1,20}://[^\s:/@<>]{1,256}:(?P<v>[^\s@/<>]{1,256})@"), None),
    ("EMAIL", re.compile(r"(?<![\w.%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+"), None),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b"), "iban"),
    ("CARD", re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])"), "luhn"),
    ("SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), None),
    ("PAN_IN", re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b"), None),
    ("IP", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]?\d)"), "ipv4"),  # before PHONE: IPs look dotted
    ("PHONE", re.compile(r"(?<![\w+.])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d{2,5}(?:[ .-]\d{2,5}){1,4}(?![\w])"),
     "phone"),
]


def luhn(s):
    digits = [int(c) for c in s if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def iban_ok(s):
    s = s.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(num) % 97 == 1


def phone_ok(s):
    digits = re.sub(r"\D", "", s)
    if re.fullmatch(r"\d+(?:\.\d+)+", s):
        return False  # dotted digit groups without +country prefix: versions, build numbers, dates
    return 8 <= len(digits) <= 15 and not re.fullmatch(r"(19|20)\d{2}[01]\d[0-3]\d", digits)


def ipv4_ok(s):
    try:
        ip = ipaddress.IPv4Address(s)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_unspecified)


VALIDATORS = {"luhn": luhn, "iban": iban_ok, "phone": phone_ok, "ipv4": ipv4_ok}


class Redactor:
    def __init__(self, only=None, mask=False):
        self.only, self.mask = (set(only) if only else None), mask
        self.forward, self.counts = {}, {}

    def _token(self, kind, value):
        key = (kind, value)
        if key not in self.forward:
            self.counts[kind] = self.counts.get(kind, 0) + 1
            self.forward[key] = (f"[{kind}]" if self.mask else f"<{kind}_{self.counts[kind]}>")
        return self.forward[key]

    def redact(self, text):
        for kind, rx, check in PATTERNS:
            if self.only and kind not in self.only:
                continue
            fn = VALIDATORS.get(check)

            def sub(m, kind=kind, fn=fn, rx=rx):
                v = m.group(0)
                if fn and not fn(v.strip()):
                    return v
                if "v" in rx.groupindex:
                    a, b = m.start("v") - m.start(), m.end("v") - m.start()
                    return v[:a] + self._token(kind, m.group("v")) + v[b:]
                return self._token(kind, v)
            text = rx.sub(sub, text)
        return text

    def mapping(self):
        if self.mask:
            return {}
        return {tok: val for (kind, val), tok in self.forward.items()}


def restore(text, mapping):
    for tok in sorted(mapping, key=len, reverse=True):
        text = text.replace(tok, mapping[tok])
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description="Redact PII and secrets from text.")
    ap.add_argument("file")
    ap.add_argument("--map", help="write placeholder->value JSON here (sensitive!)")
    ap.add_argument("--mask", action="store_true", help="use [KIND] without numbering (not restorable)")
    ap.add_argument("--only", help="comma-separated kinds, e.g. EMAIL,CARD,API_KEY")
    ap.add_argument("--restore", metavar="MAP", help="restore placeholders in FILE using a map")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
        if a.restore:
            print(restore(text, json.loads(Path(a.restore).read_text(encoding="utf-8"))), end="")
            return 0
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    only = [k.strip().upper() for k in a.only.split(",")] if a.only else None
    r = Redactor(only, a.mask)
    out = r.redact(text)
    if a.map:
        with open(a.map, "w", encoding="utf-8") as f:
            json.dump(r.mapping(), f, indent=2)
    if a.json:
        print(json.dumps({"text": out, "counts": r.counts}, indent=2))
    else:
        print(out, end="" if out.endswith("\n") else "\n")
        if r.counts:
            print("redacted: " + ", ".join(f"{k}={v}" for k, v in sorted(r.counts.items())), file=sys.stderr)
    return 1 if r.counts else 0


if __name__ == "__main__":
    sys.exit(main())
