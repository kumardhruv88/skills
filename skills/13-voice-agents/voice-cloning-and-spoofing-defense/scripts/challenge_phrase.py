#!/usr/bin/env python3
"""Random spoken challenges against replayed or pre-generated audio (a replay check, NOT authentication).

A caller is asked to say a fresh random phrase ("seven two nine four one" or "river candle orbit").
A recording, or a deepfake generated before the call, cannot contain it. Real-time voice conversion CAN
say it, so always combine this with a real factor (OTP to a registered device, app push, call-back).

Library use:
    ch = new_challenge(kind="digits", length=6, ttl_s=30)        # dict: id, phrase, expected, expires_at
    ok, reason = verify(ch, transcript, now=time.time(), store=used_ids)

CLI:
    python challenge_phrase.py new [--kind digits|words] [--length 6] [--ttl 30]
    python challenge_phrase.py check --expected "7 2 9 4 1 3" --transcript "seven two nine four one three"

Exit codes for check: 0 match, 1 no match. Standard library only; randomness from `secrets`.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
import unicodedata

DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": "2", "too": "2", "three": "3",
    "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "ate": "8", "nine": "9",
}
# Short, common, acoustically distinct words; no homophones of each other or of digits.
WORDS = (
    "apple", "river", "candle", "orbit", "garden", "pencil", "rocket", "silver", "forest", "window",
    "tiger", "planet", "bottle", "camera", "dragon", "lemon", "marble", "violin", "harbor", "jacket",
    "ladder", "mirror", "nickel", "oyster", "parrot", "quartz", "saddle", "tunnel", "velvet", "walnut",
    "yellow", "zebra", "anchor", "basket", "copper", "desert", "engine", "falcon", "glacier", "hammer",
    "island", "jungle", "kettle", "lantern", "meadow", "napkin", "olive", "pepper", "rabbit", "sunset",
    "thunder", "umbrella", "valley", "wizard", "button", "cactus", "dolphin", "feather", "guitar", "helmet",
    "igloo", "jigsaw", "koala", "lobster",
)


def new_challenge(kind: str = "digits", length: int = 6, ttl_s: float = 30.0, now: float | None = None) -> dict:
    if kind not in ("digits", "words"):
        raise ValueError("kind must be 'digits' or 'words'")
    low, high = (4, 10) if kind == "digits" else (3, 6)
    if isinstance(length, bool) or not isinstance(length, int) or not low <= length <= high:
        raise ValueError(f"length for {kind} must be {low}-{high}")
    if ttl_s <= 0:
        raise ValueError("ttl must be positive")
    now = time.time() if now is None else now
    if kind == "digits":
        expected = [str(secrets.randbelow(10)) for _ in range(length)]
        phrase = " ".join(expected)
    else:
        pool = list(WORDS)
        expected = []
        for _ in range(length):
            expected.append(pool.pop(secrets.randbelow(len(pool))))
        phrase = " ".join(expected)
    return {"id": secrets.token_urlsafe(12), "kind": kind, "phrase": phrase, "expected": expected,
            "issued_at": now, "expires_at": now + ttl_s}


def tokens(transcript: str, kind: str) -> list[str]:
    text = unicodedata.normalize("NFKC", transcript).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    out: list[str] = []
    for tok in text.split():
        if kind == "digits":
            if tok.isdigit():
                out.extend(tok)          # "729" -> 7, 2, 9
            elif tok in DIGIT_WORDS:
                out.append(DIGIT_WORDS[tok])
            elif tok in ("double", "triple"):
                out.append(tok)
            # other words ("um", "it's") are ignored
        else:
            out.append(tok)
    if kind == "digits":  # "double seven" -> 7 7
        expanded: list[str] = []
        repeat = 1
        for tok in out:
            if tok in ("double", "triple"):
                repeat = 2 if tok == "double" else 3
                continue
            expanded.extend([tok] * repeat)
            repeat = 1
        out = expanded
    return out


def _edit_distance(a: list[str], b: list[str]) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def matches(expected: list[str], transcript: str, kind: str) -> bool:
    got = tokens(transcript, kind)
    if kind == "digits":
        return got == list(expected)  # digits must be exact and in order
    # words: allow one STT slip, but every expected word must be attempted in order
    filtered = [t for t in got if t not in ("um", "uh", "er", "the", "a", "and")]
    return _edit_distance(list(expected), filtered) <= (1 if len(expected) >= 4 else 0)


def verify(challenge: dict, transcript: str, now: float | None = None, store: set | None = None) -> tuple[bool, str]:
    """Check a spoken answer. `store` is a set of used challenge ids (single use); keep it server-side."""
    now = time.time() if now is None else now
    if store is not None:
        if challenge["id"] in store:
            return False, "challenge already used"
        store.add(challenge["id"])  # burn it on the first attempt, pass or fail
    if now > challenge["expires_at"]:
        return False, "challenge expired"
    if not isinstance(transcript, str) or not transcript.strip():
        return False, "empty answer"
    if not matches(challenge["expected"], transcript, challenge["kind"]):
        return False, "answer does not match"
    return True, "match (replay check only: still require a real authentication factor)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("--kind", choices=["digits", "words"], default="digits")
    n.add_argument("--length", type=int, default=6)
    n.add_argument("--ttl", type=float, default=30.0)
    c = sub.add_parser("check")
    c.add_argument("--expected", required=True, help="the phrase that was asked for")
    c.add_argument("--transcript", required=True)
    c.add_argument("--kind", choices=["digits", "words"], default=None)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "new":
            print(json.dumps(new_challenge(args.kind, args.length, args.ttl), indent=2))
            return 0
        kind = args.kind or ("digits" if re.fullmatch(r"[\d\s]+", args.expected.strip()) else "words")
        expected = tokens(args.expected, kind)
        ok = matches(expected, args.transcript, kind)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("MATCH" if ok else "NO MATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
