#!/usr/bin/env python3
"""RoPE reference maths in plain Python: rotate vectors, check properties, identify a convention.

Two layouts of rotary position embeddings exist in the wild, and they are NOT interchangeable:
  half         pairs dim i with dim i + d/2   (Hugging Face Llama `rotate_half`, this skill's model.py)
  interleaved  pairs dim 2i with dim 2i + 1   (original RoFormer / Meta Llama complex-number code)
Pair i rotates by angle position * theta^(-2i/d). Loading weights trained with one layout into code that uses
the other gives a model that runs but produces garbage, unless the q/k projection rows are permuted.

Subcommands:
  selftest  [--head-dim 8] [--theta 10000]       relative-position property for both layouts, layouts differ,
                                                  and a permutation maps one onto the other
  rotate    --vector "[1,0,0,0]" --position 3 [--convention half|interleaved] [--theta 10000]
  identify  --vector "[...]" --position 3 --output "[...]" [--theta 10000]
            which layout (and frequency base) produced `output` from `vector`? Use it on one head of your
            implementation's rotated query to catch a convention or rope_theta mismatch.
Exit codes: 0 pass / match, 1 property failed / no match, 2 usage or input error. --json for machine output.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys

CONVENTIONS = ("half", "interleaved")
COMMON_THETAS = (10000.0, 500000.0, 1000000.0)


def inv_freq(head_dim: int, theta: float) -> list[float]:
    return [theta ** (-(2 * i) / head_dim) for i in range(head_dim // 2)]


def pairs(head_dim: int, convention: str) -> list[tuple[int, int]]:
    """Index pairs (a, b) that rotate together, in frequency order."""
    if convention == "half":
        return [(i, i + head_dim // 2) for i in range(head_dim // 2)]
    if convention == "interleaved":
        return [(2 * i, 2 * i + 1) for i in range(head_dim // 2)]
    raise ValueError(f"unknown convention {convention!r}")


def rotate(x: list[float], position: float, theta: float = 10000.0, convention: str = "half") -> list[float]:
    d = len(x)
    if d < 2 or d % 2:
        raise ValueError("vector length (head_dim) must be even and >= 2")
    out = list(x)
    for (a, b), f in zip(pairs(d, convention), inv_freq(d, theta)):
        c, s = math.cos(position * f), math.sin(position * f)
        out[a] = x[a] * c - x[b] * s
        out[b] = x[b] * c + x[a] * s
    return out


def interleaved_to_half(x: list[float]) -> list[float]:
    """The permutation used when converting Meta (interleaved) q/k weights to the rotate-half layout."""
    return list(x[0::2]) + list(x[1::2])


def dot(a: list[float], b: list[float]) -> float:
    return sum(p * q for p, q in zip(a, b))


def selftest(head_dim: int = 8, theta: float = 10000.0, seed: int = 0, tol: float = 1e-9) -> dict:
    rng = random.Random(seed)
    q = [rng.gauss(0, 1) for _ in range(head_dim)]
    k = [rng.gauss(0, 1) for _ in range(head_dim)]
    checks = []
    for conv in CONVENTIONS:
        base = dot(rotate(q, 7, theta, conv), rotate(k, 3, theta, conv))           # offset 4
        worst = max(abs(dot(rotate(q, 7 + s, theta, conv), rotate(k, 3 + s, theta, conv)) - base)
                    for s in (1, 10, 100, 1000, 4093))
        checks.append({"name": f"relative-position-{conv}", "ok": worst <= tol * max(1.0, abs(base)),
                       "detail": f"<R(m)q, R(n)k> constant for m-n=4 under shifts: max deviation {worst:.3g}"})
        norm_err = abs(math.hypot(*rotate(q, 123, theta, conv)) - math.hypot(*q))
        checks.append({"name": f"norm-preserved-{conv}", "ok": norm_err <= tol * 10,
                       "detail": f"|R(m)q| - |q| = {norm_err:.3g}"})
        ident = max(abs(a - b) for a, b in zip(rotate(q, 0, theta, conv), q))
        checks.append({"name": f"position-zero-identity-{conv}", "ok": ident == 0.0,
                       "detail": f"max |R(0)q - q| = {ident:.3g}"})
    diff = max(abs(a - b) for a, b in zip(rotate(q, 5, theta, "half"), rotate(q, 5, theta, "interleaved")))
    checks.append({"name": "conventions-differ", "ok": head_dim < 4 or diff > 1e-6,
                   "detail": f"max |half - interleaved| at position 5 = {diff:.3g} (they are not interchangeable)"})
    mapped = max(abs(a - b) for a, b in zip(rotate(interleaved_to_half(q), 5, theta, "half"),
                                           interleaved_to_half(rotate(q, 5, theta, "interleaved"))))
    checks.append({"name": "permutation-maps-conventions", "ok": mapped <= tol,
                   "detail": f"half(P q) == P interleaved(q) with P = evens then odds: max error {mapped:.3g}"})
    return {"head_dim": head_dim, "theta": theta, "ok": all(c["ok"] for c in checks), "checks": checks}


def identify(x: list[float], position: float, output: list[float], theta: float | None = None,
             tol: float = 1e-3) -> dict:
    if len(x) != len(output):
        raise ValueError("vector and output must have the same length")
    thetas = [theta] if theta is not None else list(COMMON_THETAS)
    scale = max(1e-12, max(abs(v) for v in x))
    results = []
    for th in thetas:
        for conv in CONVENTIONS:
            err = max(abs(a - b) for a, b in zip(rotate(x, position, th, conv), output)) / scale
            results.append({"convention": conv, "theta": th, "max_rel_error": err})
    results.sort(key=lambda r: r["max_rel_error"])
    best = results[0]
    match = best if best["max_rel_error"] <= tol else None
    if match is None:
        note = ("no layout/base matched: check the position offset (KV cache), head_dim slicing, "
                "partial rotary (rotary_dim < head_dim), RoPE scaling, or the frequency base")
    elif position == 0:
        note = "position 0 is the identity for every layout; use a position > 0 to tell them apart"
    elif len([r for r in results if r["max_rel_error"] <= tol]) > 1:
        note = (f"best match is the {match['convention']} layout with theta={match['theta']:g}, but other "
                "candidates are also within tolerance: use a larger position (e.g. 1000) and the full head_dim")
    else:
        note = f"matches the {match['convention']} layout with theta={match['theta']:g}"
    return {"match": match, "candidates": results, "note": note}


def _vector(text: str, name: str) -> list[float]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name}: not valid JSON ({exc.msg})") from None
    if (not isinstance(data, list) or not data
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in data)):
        raise ValueError(f"{name}: expected a non-empty JSON list of numbers")
    vec = [float(v) for v in data]
    if not all(math.isfinite(v) for v in vec):
        raise ValueError(f"{name}: values must be finite")
    if len(vec) % 2:
        raise ValueError(f"{name}: length (head_dim) must be even")
    return vec


def _positive(value: float, name: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_self = sub.add_parser("selftest", help="check RoPE properties for both layouts")
    p_self.add_argument("--head-dim", type=int, default=8)
    p_self.add_argument("--theta", type=float, default=10000.0)
    p_rot = sub.add_parser("rotate", help="rotate one vector")
    p_rot.add_argument("--vector", required=True, help="JSON list, length = head_dim")
    p_rot.add_argument("--position", type=float, required=True)
    p_rot.add_argument("--convention", choices=CONVENTIONS, default="half")
    p_rot.add_argument("--theta", type=float, default=10000.0)
    p_id = sub.add_parser("identify", help="which layout/base produced an output")
    p_id.add_argument("--vector", required=True)
    p_id.add_argument("--position", type=float, required=True)
    p_id.add_argument("--output", required=True)
    p_id.add_argument("--theta", type=float, default=None, help=f"default: try {', '.join(map(str, COMMON_THETAS))}")
    p_id.add_argument("--tolerance", type=float, default=1e-3, help="max relative error for a match")
    for p in (p_self, p_rot, p_id):
        p.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "selftest":
            if args.head_dim < 2 or args.head_dim % 2 or args.head_dim > 4096:
                raise ValueError("--head-dim must be an even number between 2 and 4096")
            result = selftest(args.head_dim, _positive(args.theta, "--theta"))
            ok = result["ok"]
        elif args.cmd == "rotate":
            if not math.isfinite(args.position):
                raise ValueError("--position must be finite")
            vec = _vector(args.vector, "--vector")
            result = {"convention": args.convention, "theta": _positive(args.theta, "--theta"),
                      "position": args.position, "output": rotate(vec, args.position, args.theta, args.convention)}
            ok = True
        else:
            if not math.isfinite(args.position):
                raise ValueError("--position must be finite")
            vec, out = _vector(args.vector, "--vector"), _vector(args.output, "--output")
            theta = None if args.theta is None else _positive(args.theta, "--theta")
            result = identify(vec, args.position, out, theta, _positive(args.tolerance, "--tolerance"))
            ok = result["match"] is not None
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.cmd == "selftest":
        for c in result["checks"]:
            print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']}: {c['detail']}")
    elif args.cmd == "rotate":
        print(json.dumps([round(v, 10) for v in result["output"]]))
    else:
        print(("MATCH  " if ok else "NO MATCH  ") + result["note"])
        for c in result["candidates"][:4]:
            print(f"  {c['convention']:<11} theta={c['theta']:<9g} max rel error {c['max_rel_error']:.3g}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
