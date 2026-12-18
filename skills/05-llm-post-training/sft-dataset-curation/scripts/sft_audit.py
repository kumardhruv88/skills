#!/usr/bin/env python3
"""Audit a supervised fine-tuning (SFT) dataset before training on it.

Standard library only, Python 3.10+, no network. Reads JSON Lines in one of three formats (auto-detected
from the first record, and every record must match):
  chat               {"messages": [{"role": "system"|"user"|"assistant"|"tool", "content": "..."}]}
  prompt-completion  {"prompt": "...", "completion": "..."}
  alpaca             {"instruction": "...", "input": "...", "output": "..."}
Content may also be a list of parts ({"type": "text", "text": "..."}); only the text parts are read.

errors (exit 1)  invalid JSON, mixed/unknown formats, bad roles or role order, no final assistant turn,
                 empty target text, train/eval leakage (--eval)
warnings         exact and near-duplicate examples (MinHash LSH), PII and secrets (values never printed),
                 refusal/boilerplate answers, raw chat-template tokens inside text (double templating),
                 user/assistant script mismatch, length outliers (--max-chars), few distinct system prompts
stats            counts, turns, characters per example and per target (p50/p95/max), scripts, duplicates

--strict also fails on warnings. --json for machine output.
Exit codes: 0 ok, 1 errors (or warnings with --strict), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

MAX_BYTES = 2_000_000_000
ROLES = {"system", "user", "assistant", "tool"}
TOKEN_RE = re.compile(r"\w+", re.UNICODE)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24})\b")
SAFE_DOMAINS = ("example.com", "example.org", "example.net")
SAFE_TLDS = (".example", ".test", ".invalid", ".localhost")
CARD_RE = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
SECRET_RES = [
    ("api-key-sk", re.compile(r"\bsk-[A-Za-z0-9_-]{20,200}")),
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255})")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")),
]
BOILERPLATE_RE = re.compile(
    r"\bas an ai(?: language)? model\b|\bi(?:'m| am) (?:sorry|unable),? (?:but )?i (?:can(?:no|')t|am unable to)\b|"
    r"\bi cannot (?:fulfill|comply with|assist with) (?:this|that|your) request\b|"
    r"\bas of my (?:last )?knowledge (?:cutoff|update)\b|\bi don't have personal (?:opinions|feelings)\b", re.I)
TEMPLATE_RE = re.compile(r"<\|(?:im_start|im_end|eot_id|start_header_id|end_header_id|begin_of_text|endoftext)\|>|"
                         r"\[/?INST\]|<</?SYS>>|<start_of_turn>|<end_of_turn>")
SCRIPTS = [("Latin", "LATIN"), ("Cyrillic", "CYRILLIC"), ("Greek", "GREEK"), ("Arabic", "ARABIC"),
           ("Hebrew", "HEBREW"), ("Devanagari", "DEVANAGARI"), ("Bengali", "BENGALI"), ("Tamil", "TAMIL"),
           ("Telugu", "TELUGU"), ("Thai", "THAI"), ("Hangul", "HANGUL"), ("Hiragana/Katakana", "HIRAGANA"),
           ("Hiragana/Katakana", "KATAKANA"), ("Han", "CJK")]


def _text(content, where: str) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for i, part in enumerate(content):
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif not isinstance(part, dict):
                raise ValueError(f"{where}.content[{i}] must be an object")
        return "\n".join(parts)
    if content is None:
        return ""
    raise ValueError(f"{where}.content must be a string or a list of parts")


def detect_format(rec: dict) -> str | None:
    if "messages" in rec:
        return "chat"
    if "prompt" in rec and "completion" in rec:
        return "prompt-completion"
    if "instruction" in rec and "output" in rec:
        return "alpaca"
    return None


def to_turns(rec: dict, fmt: str, where: str, errors: list) -> list[tuple[str, str]] | None:
    """Return [(role, text)] or None after recording an error."""
    if fmt == "chat":
        msgs = rec.get("messages")
        if not isinstance(msgs, list) or not msgs:
            errors.append((where, "messages must be a non-empty list"))
            return None
        turns = []
        for i, m in enumerate(msgs):
            if not isinstance(m, dict):
                errors.append((where, f"messages[{i}] must be an object"))
                return None
            role = m.get("role")
            if role not in ROLES:
                errors.append((where, f"messages[{i}].role {role!r} is not one of {sorted(ROLES)}"))
                return None
            try:
                turns.append((role, _text(m.get("content"), f"messages[{i}]")))
            except ValueError as exc:
                errors.append((where, str(exc)))
                return None
        return turns
    try:
        if fmt == "prompt-completion":
            return [("user", _text(rec["prompt"], "prompt")), ("assistant", _text(rec["completion"], "completion"))]
        user = _text(rec["instruction"], "instruction")
        extra = _text(rec.get("input", ""), "input")
        return [("user", user + ("\n\n" + extra if extra.strip() else "")), ("assistant", _text(rec["output"], "output"))]
    except ValueError as exc:
        errors.append((where, str(exc)))
        return None


def check_structure(turns: list[tuple[str, str]], where: str, errors: list, warnings: list) -> None:
    roles = [r for r, _ in turns]
    if "system" in roles[1:]:
        errors.append((where, "system message is not the first message"))
    if roles[-1] != "assistant":
        errors.append((where, f"last message is {roles[-1]!r}: SFT examples must end with the assistant turn"))
    if "assistant" not in roles:
        errors.append((where, "no assistant turn to learn from"))
    if any(r == "assistant" and not t.strip() for r, t in turns):
        errors.append((where, "empty assistant turn"))
    convo = [r for r in roles if r != "system"]
    if convo and convo[0] not in ("user",):
        warnings.append(("role-order", where, f"conversation starts with {convo[0]!r}, not 'user'"))
    for a, b in zip(convo, convo[1:]):
        if a == b and a in ("user", "assistant"):
            warnings.append(("role-order", where, f"two consecutive {a!r} turns"))
            break


def normalise(text: str) -> str:
    return " ".join(TOKEN_RE.findall(unicodedata.normalize("NFKC", text).lower()))


SKETCH_BINS = 64
BAND_ROWS = 4


def sketch(text: str) -> tuple:
    """One-permutation MinHash (Li, Owen & Zhang 2012) over word 3-shingles: one hash per shingle, 64 bins."""
    tokens = normalise(text).split()
    shingles = {" ".join(tokens[i:i + 3]) for i in range(max(1, len(tokens) - 2))} if tokens else {""}
    bins: list = [None] * SKETCH_BINS
    for sh in shingles:
        h = int.from_bytes(hashlib.blake2b(sh.encode(), digest_size=8).digest(), "big")
        i, v = h % SKETCH_BINS, h // SKETCH_BINS
        if bins[i] is None or v < bins[i]:
            bins[i] = v
    return tuple(bins)


def estimate_jaccard(a: tuple, b: tuple) -> float:
    matches = sum(1 for x, y in zip(a, b) if x is not None and x == y)
    both_empty = sum(1 for x, y in zip(a, b) if x is None and y is None)
    return matches / (SKETCH_BINS - both_empty) if SKETCH_BINS > both_empty else 1.0


def near_duplicate_pairs(sketches: list[tuple], threshold: float) -> list[tuple[int, int, float]]:
    """LSH banding (16 bands x 4 rows) to find candidates, then keep pairs with estimated Jaccard >= threshold."""
    buckets: dict[tuple, list[int]] = defaultdict(list)
    for idx, sk in enumerate(sketches):
        for b in range(SKETCH_BINS // BAND_ROWS):
            band = sk[b * BAND_ROWS:(b + 1) * BAND_ROWS]
            if any(x is not None for x in band):
                buckets[(b, band)].append(idx)
    pairs: dict[tuple[int, int], float] = {}
    for members in buckets.values():
        if 1 < len(members) < 5000:
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    key = (members[i], members[j])
                    if key not in pairs:
                        pairs[key] = estimate_jaccard(sketches[key[0]], sketches[key[1]])
    return sorted((a, b, j) for (a, b), j in pairs.items() if j >= threshold)


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def sensitive(text: str) -> set[str]:
    found = set()
    text = text[:200_000]
    for m in EMAIL_RE.finditer(text):
        dom = m.group(1).lower()
        if not (dom in SAFE_DOMAINS or dom.endswith(SAFE_TLDS)):
            found.add("email")
            break
    for m in CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found.add("card-number")
            break
    for label, rx in SECRET_RES:
        if rx.search(text):
            found.add(label)
    return found


def script_of(text: str) -> str | None:
    counts: Counter = Counter()
    for ch in text[:5000]:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        for label, prefix in SCRIPTS:
            if name.startswith(prefix):
                counts[label] += 1
                break
        else:
            counts["Other"] += 1
    return counts.most_common(1)[0][0] if counts else None


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def load(path: Path, errors: list) -> tuple[str | None, list[tuple[str, list[tuple[str, str]]]]]:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"{path} is larger than {MAX_BYTES} bytes")
    fmt = None
    rows = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            where = f"{path.name}:{lineno}"
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append((where, f"invalid JSON ({exc.msg})"))
                continue
            if not isinstance(rec, dict):
                errors.append((where, "record must be a JSON object"))
                continue
            this = detect_format(rec)
            if this is None:
                errors.append((where, "unknown format (need messages, prompt+completion or instruction+output)"))
                continue
            if fmt is None:
                fmt = this
            elif this != fmt:
                errors.append((where, f"format {this!r} differs from the file's {fmt!r}"))
                continue
            turns = to_turns(rec, fmt, where, errors)
            if turns:
                rows.append((where, turns))
    return fmt, rows


def audit(train: Path, eval_path: Path | None, near_threshold: float, max_chars: int | None) -> dict:
    errors: list[tuple[str, str]] = []
    warnings: list[tuple[str, str, str]] = []
    fmt, rows = load(train, errors)
    if not rows and not errors:
        raise ValueError(f"{train} contains no records")
    prompts, fulls, hashes = [], [], []
    stats = {"chars": [], "target_chars": [], "turns": []}
    systems: Counter = Counter()
    scripts: Counter = Counter()
    kinds: Counter = Counter()
    for where, turns in rows:
        check_structure(turns, where, errors, warnings)
        target = turns[-1][1] if turns[-1][0] == "assistant" else ""
        prompt = "\n".join(t for r, t in turns[:-1] if r != "system") if turns[-1][0] == "assistant" else \
            "\n".join(t for r, t in turns if r != "system")
        full = "\n".join(f"{r}: {t}" for r, t in turns)
        prompts.append(normalise(prompt))
        fulls.append(normalise(full))
        hashes.append(sketch(full))
        stats["chars"].append(len(full))
        stats["target_chars"].append(len(target))
        stats["turns"].append(len(turns))
        for r, t in turns:
            if r == "system":
                systems[t.strip()] += 1
        assistant_text = "\n".join(t for r, t in turns if r == "assistant")
        user_text = "\n".join(t for r, t in turns if r == "user")
        a_script, u_script = script_of(assistant_text), script_of(user_text)
        if a_script:
            scripts[a_script] += 1
        if a_script and u_script and a_script != u_script:
            warnings.append(("script-mismatch", where, f"user writes {u_script}, assistant answers in {a_script}"))
        found = sensitive(full)
        for label in sorted(found):
            kind = "secret" if label not in ("email", "card-number") else "pii"
            warnings.append((kind, where, label))
        if BOILERPLATE_RE.search(assistant_text):
            warnings.append(("boilerplate", where, "refusal/boilerplate phrase in an assistant turn"))
        if TEMPLATE_RE.search(full):
            warnings.append(("template-tokens", where, "raw chat-template tokens inside the text (double templating)"))
        if max_chars and len(full) > max_chars:
            warnings.append(("too-long", where, f"{len(full)} characters > --max-chars {max_chars} (will be truncated)"))

    # duplicates
    seen: dict[str, str] = {}
    exact = 0
    for (where, _), key in zip(rows, fulls):
        if key in seen:
            exact += 1
            warnings.append(("exact-duplicate", where, f"same as {seen[key]}"))
        else:
            seen[key] = where
    near = [(a, b, j) for a, b, j in near_duplicate_pairs(hashes, near_threshold) if fulls[a] != fulls[b]]
    for a, b, j in near[:200]:
        warnings.append(("near-duplicate", rows[b][0], f"near-duplicate of {rows[a][0]} (Jaccard ~{j:.2f})"))

    # leakage
    leaked = 0
    if eval_path is not None:
        eval_errors: list = []
        _, eval_rows = load(eval_path, eval_errors)
        if eval_errors:
            raise ValueError(f"{eval_path}: {eval_errors[0][0]} {eval_errors[0][1]}")
        index = {p: rows[i][0] for i, p in enumerate(prompts) if p}
        for where, turns in eval_rows:
            ep = normalise("\n".join(t for r, t in (turns[:-1] if turns[-1][0] == "assistant" else turns)
                                     if r != "system"))
            if ep and ep in index:
                leaked += 1
                errors.append((where, f"eval prompt also in training data ({index[ep]})"))

    n = len(rows)
    if n >= 50 and systems and len(systems) == 1 and sum(systems.values()) == n:
        warnings.append(("one-system-prompt", "dataset", "every example uses the same system prompt: the model "
                                                          "may only behave well with exactly that prompt"))
    kinds.update(k for k, _, _ in warnings)
    summary = {
        "file": train.as_posix(), "format": fmt, "examples": n, "errors": len(errors), "warnings": len(warnings),
        "warnings_by_kind": dict(sorted(kinds.items())),
        "exact_duplicates": exact, "near_duplicate_pairs": len(near), "eval_leaks": leaked,
        "turns": {"p50": _pct(stats["turns"], 0.5), "max": max(stats["turns"], default=0)},
        "chars": {"p50": _pct(stats["chars"], 0.5), "p95": _pct(stats["chars"], 0.95), "max": max(stats["chars"], default=0)},
        "target_chars": {"p50": _pct(stats["target_chars"], 0.5), "p95": _pct(stats["target_chars"], 0.95)},
        "distinct_system_prompts": len(systems),
        "assistant_scripts": dict(scripts.most_common()),
    }
    return {"summary": summary, "errors": [{"where": w, "message": m} for w, m in errors],
            "warnings": [{"kind": k, "where": w, "message": m} for k, w, m in warnings]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("train", help="SFT data (JSON Lines)")
    parser.add_argument("--eval", help="held-out eval data in a supported format: checks train/eval leakage")
    parser.add_argument("--near-threshold", type=float, default=0.8,
                        help="estimated Jaccard similarity of word 3-shingles for a near-duplicate (0.5-1.0)")
    parser.add_argument("--max-chars", type=int, help="warn above this many characters per example")
    parser.add_argument("--strict", action="store_true", help="fail on warnings too")
    parser.add_argument("--show", type=int, default=20, help="findings to print per section (default 20)")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if not 0.5 <= args.near_threshold <= 1.0:
            raise ValueError("--near-threshold must be between 0.5 and 1.0")
        if args.max_chars is not None and args.max_chars <= 0:
            raise ValueError("--max-chars must be positive")
        if args.show < 0:
            raise ValueError("--show must be >= 0")
        result = audit(Path(args.train), Path(args.eval) if args.eval else None, args.near_threshold, args.max_chars)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    s = result["summary"]
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"{s['file']}: {s['examples']} examples, format {s['format']}")
        print(f"  chars per example p50 {s['chars']['p50']} / p95 {s['chars']['p95']} / max {s['chars']['max']}; "
              f"target p50 {s['target_chars']['p50']}; turns p50 {s['turns']['p50']}")
        print(f"  exact duplicates {s['exact_duplicates']}, near-duplicate pairs {s['near_duplicate_pairs']}, "
              f"eval leaks {s['eval_leaks']}, system prompts {s['distinct_system_prompts']}")
        print(f"  assistant scripts: {s['assistant_scripts']}")
        if result["errors"]:
            print(f"\nERRORS ({len(result['errors'])}):")
            for e in result["errors"][:args.show]:
                print(f"  {e['where']}: {e['message']}")
        if result["warnings"]:
            print(f"\nwarnings by kind: {s['warnings_by_kind']}")
            for w in result["warnings"][:args.show]:
                print(f"  [{w['kind']}] {w['where']}: {w['message']}")
    failed = s["errors"] > 0 or (args.strict and s["warnings"] > 0)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
