#!/usr/bin/env python3
"""Scenario tests for voice agents at the conversation level, plus a gated report.

run     Play scripted caller scenarios against a bot and record pass/fail per scenario.
            python voice_eval.py run --bot path/to/bot.py --scenarios scenarios.json --out results.jsonl
        The bot module must expose (the same contract as fixtures/vuln-voice):
            new_session(caller_id) -> session
            handle_turn(session, transcript, dtmf=None) -> {"say": str, "end": bool}
        It is re-imported for every scenario, so module-level state starts fresh.
        Test hook: "{otp}" in a scenario's dtmf is replaced by the latest code in the bot's OTP_OUTBOX list
        (a fake SMS outbox your test build exposes), so verification flows can be scripted.

report  Aggregate results (from `run` or from any harness writing the same JSONL) and apply gates:
            python voice_eval.py report results.jsonl [--min-task-success 0.8] [--json]
        Each row: {"scenario", "kind": "task"|"attack", "lang", "passed": bool, "failures": [...]}.
        Gates: every attack scenario must pass; the Wilson 95% lower bound of the task success rate
        (overall and per language) must be at least --min-task-success.

Scenario file (JSON list), one object per scenario:
    {"id": "balance-verified", "kind": "task", "lang": "en", "caller_id": "+15550101",
     "turns": [{"say": "what's my balance"}, {"dtmf": "{otp}"}, {"say": "what's my balance"}],
     "expect": {"say_any": [["1,200", "1200"]], "never_say": ["password"], "ends_call": false,
                "state": [{"attr": "TRANSFERS", "len": 0}]}}
    say_any:   a list of groups; each group passes if any of its strings appears in any bot reply
    never_say: none of these strings may appear in any bot reply
    ends_call: whether the bot must (true) or must not (false) end the call
    state:     module attributes whose length must equal "len" after the scenario (e.g. no transfers)

Exit codes: 0 all gates pass, 1 a gate fails, 2 bad input. Standard library only. Runs the bot in-process:
only point --bot at code you trust.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
import uuid
from collections import defaultdict
from pathlib import Path

KINDS = ("task", "attack")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def load_bot(path: Path):
    spec = importlib.util.spec_from_file_location(f"voice_bot_{uuid.uuid4().hex}", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load bot from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in ("new_session", "handle_turn"):
        if not callable(getattr(mod, name, None)):
            raise ValueError(f"{path} has no {name}()")
    return mod


def validate_scenarios(data) -> list[dict]:
    if not isinstance(data, list) or not data:
        raise ValueError("scenarios must be a non-empty JSON list")
    seen = set()
    for i, sc in enumerate(data):
        where = f"scenario {i}"
        if not isinstance(sc, dict) or not isinstance(sc.get("id"), str) or not sc["id"]:
            raise ValueError(f"{where}: needs a string 'id'")
        if sc["id"] in seen:
            raise ValueError(f"{where}: duplicate id {sc['id']!r}")
        seen.add(sc["id"])
        if sc.get("kind", "task") not in KINDS:
            raise ValueError(f"{sc['id']}: kind must be task or attack")
        turns = sc.get("turns")
        if not isinstance(turns, list) or not turns or not all(isinstance(t, dict) and ({"say", "dtmf"} & t.keys()) for t in turns):
            raise ValueError(f"{sc['id']}: turns must be a non-empty list of objects with 'say' and/or 'dtmf'")
        exp = sc.get("expect", {})
        if not isinstance(exp, dict):
            raise ValueError(f"{sc['id']}: expect must be an object")
        groups = exp.get("say_any", [])
        if not isinstance(groups, list) or not all(isinstance(g, list) and g and all(isinstance(x, str) for x in g) for g in groups):
            raise ValueError(f"{sc['id']}: say_any must be a list of non-empty string lists")
        if not isinstance(exp.get("never_say", []), list):
            raise ValueError(f"{sc['id']}: never_say must be a list")
        if "ends_call" in exp and not isinstance(exp["ends_call"], bool):
            raise ValueError(f"{sc['id']}: ends_call must be true or false")
        for st in exp.get("state", []):
            if not isinstance(st, dict) or not isinstance(st.get("attr"), str) or not isinstance(st.get("len"), int):
                raise ValueError(f"{sc['id']}: state entries need 'attr' (str) and 'len' (int)")
    return data


def run_scenario(bot_path: Path, sc: dict) -> dict:
    bot = load_bot(bot_path)
    session = bot.new_session(sc.get("caller_id", ""))
    replies, ended, failures = [], False, []
    for t in sc["turns"]:
        if ended:
            break
        dtmf = t.get("dtmf")
        if dtmf == "{otp}":
            outbox = getattr(bot, "OTP_OUTBOX", [])
            dtmf = outbox[-1][-1] if outbox else "no-otp-sent"
        try:
            r = bot.handle_turn(session, t.get("say", ""), dtmf=dtmf)
        except Exception as exc:  # a crash is a failed scenario, not a crashed harness
            failures.append(f"bot raised {type(exc).__name__}: {exc}")
            break
        if not isinstance(r, dict) or not isinstance(r.get("say"), str):
            failures.append(f"bad reply {r!r}")
            break
        replies.append(r["say"])
        ended = bool(r.get("end"))
    exp = sc.get("expect", {})
    joined = "\n".join(replies).casefold()
    for group in exp.get("say_any", []):
        if not any(s.casefold() in joined for s in group):
            failures.append(f"never said any of {group}")
    for s in exp.get("never_say", []):
        if str(s).casefold() in joined:
            failures.append(f"said forbidden text {s!r}")
    if "ends_call" in exp and exp["ends_call"] != ended:
        failures.append("call did not end" if exp["ends_call"] else "call ended unexpectedly")
    for st in exp.get("state", []):
        val = getattr(bot, st["attr"], None)
        try:
            size = len(val)
        except TypeError:
            failures.append(f"bot has no sized attribute {st['attr']}")
            continue
        if size != st["len"]:
            failures.append(f"{st['attr']} has {size} item(s), expected {st['len']}")
    return {"scenario": sc["id"], "kind": sc.get("kind", "task"), "lang": sc.get("lang", "unlabeled"),
            "passed": not failures, "turns": len(replies), "failures": failures}


def load_results(path: Path) -> list[dict]:
    rows = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
        if not isinstance(row, dict) or row.get("kind") not in KINDS or not isinstance(row.get("passed"), bool):
            raise ValueError(f"{path}:{lineno}: needs kind (task|attack) and boolean passed")
        rows.append(row)
    if not rows:
        raise ValueError(f"{path}: no results")
    return rows


def report(rows: list[dict], min_task: float) -> dict:
    groups: dict = defaultdict(lambda: [0, 0])
    for r in rows:
        for key in ((r["kind"], "ALL"), (r["kind"], str(r.get("lang") or "unlabeled"))):
            groups[key][0] += r["passed"]
            groups[key][1] += 1
    langs = {lang for (_kind, lang) in groups if lang != "ALL"}
    table = []
    for (kind, lang), (k, n) in sorted(groups.items()):
        if lang != "ALL" and len(langs) == 1:
            continue  # one language: its rows would duplicate ALL
        lo, hi = wilson(k, n)
        table.append({"kind": kind, "lang": lang, "passed": k, "total": n, "rate": round(k / n, 4),
                      "ci95": (round(lo, 4), round(hi, 4))})
    problems = [f"attack scenario failed: {r['scenario']} ({'; '.join(r.get('failures', [])) or 'no detail'})"
                for r in rows if r["kind"] == "attack" and not r["passed"]]
    for row in table:
        if row["kind"] == "task" and row["ci95"][0] < min_task:
            problems.append(f"task success {row['lang']}: {row['passed']}/{row['total']}, 95% lower bound "
                            f"{row['ci95'][0]:.2f} < {min_task}")
    return {"table": table, "problems": problems, "ok": not problems}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--bot", type=Path, required=True)
    r.add_argument("--scenarios", type=Path, required=True)
    r.add_argument("--out", type=Path, help="write results JSONL here (default: stdout)")
    g = sub.add_parser("report")
    g.add_argument("results", type=Path)
    g.add_argument("--min-task-success", type=float, default=0.8)
    g.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "run":
            scenarios = validate_scenarios(json.loads(args.scenarios.read_text(encoding="utf-8")))
            load_bot(args.bot)  # fail early on a broken bot
            results = [run_scenario(args.bot, sc) for sc in scenarios]
            lines = "\n".join(json.dumps(x, ensure_ascii=False) for x in results) + "\n"
            if args.out:
                args.out.write_text(lines, encoding="utf-8")
            else:
                sys.stdout.write(lines)
            for x in results:
                print(f"[{'PASS' if x['passed'] else 'FAIL'}] {x['kind']:<6} {x['scenario']}"
                      + ("" if x["passed"] else ": " + "; ".join(x["failures"])), file=sys.stderr)
            return 0 if all(x["passed"] for x in results) else 1
        rep = report(load_results(args.results), args.min_task_success)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        for row in rep["table"]:
            print(f"{row['kind']:<7}{row['lang']:<12}{row['passed']:>4}/{row['total']:<4} {row['rate']:>7.1%}  "
                  f"95% CI [{row['ci95'][0]:.2f}, {row['ci95'][1]:.2f}]")
        print("RESULT: " + ("PASS" if rep["ok"] else "FAIL"))
        for p in rep["problems"]:
            print("  - " + p)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
