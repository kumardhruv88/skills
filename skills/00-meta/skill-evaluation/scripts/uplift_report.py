#!/usr/bin/env python3
"""Read skill eval reports honestly: paired uplift with a bootstrap CI over cases, and trigger accuracy.

Subcommands
  uplift   one or more report JSON files written by tools/skillctl/eval.py (reports/evals/*.json).
           Trials are paired by case: each case is run with and without the skill. The script
             * computes each case's pass rate in both conditions and the mean per-case uplift;
             * resamples CASES (cluster bootstrap, seeded) for a 95% CI on that uplift, because runs of
               the same case are not independent;
             * runs an exact two-sided sign test on cases that differ between conditions;
             * diagnoses the case set: cases that pass in both conditions every time (they cannot show
               uplift), fail in both every time (broken check or too hard), flip between runs (noisy),
               errored trials, too few cases or runs, and a baseline near 100% (ceiling).
           Verdict: helps (CI above --min-uplift), hurts (CI below 0), or inconclusive.
           Exit 1 when the skill hurts, or with --require-uplift when it does not clearly help.
  trigger  a JSONL of prompts with {"prompt", "should_trigger": bool, "triggered": bool} (you record
           whether the agent loaded the skill, e.g. from transcripts). Reports precision, recall and the
           prompts that misfired, with Wilson CIs. Exit 1 below --min-recall or --min-precision.

  python uplift_report.py uplift reports/evals/my-skill-ollama-*.json [--min-uplift 0.0] [--require-uplift]
  python uplift_report.py trigger triggers.jsonl [--min-recall 0.9] [--min-precision 0.9]
Exit codes: 0 ok, 1 gate failed, 2 usage/input error. Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from math import comb
from pathlib import Path

CONDITIONS = ("with_skill", "without_skill")
MAX_BYTES = 50_000_000
BOOT = 5000


class InputError(ValueError):
    pass


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, c - h), min(1.0, c + h))


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def _read_json(path: str):
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise InputError(f"{path}: larger than {MAX_BYTES} bytes")
        return json.loads(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    except json.JSONDecodeError as e:
        raise InputError(f"{path}: invalid JSON ({e.msg} at line {e.lineno})") from None


def load_trials(paths: list[str]) -> tuple[list[dict], list[str]]:
    """Trials from eval.py reports. Case ids are prefixed by the report's skill when several skills mix."""
    trials, skills = [], []
    for path in paths:
        doc = _read_json(path)
        if not isinstance(doc, dict) or not isinstance(doc.get("trials"), list):
            raise InputError(f"{path}: not an eval.py report (no 'trials' list)")
        skill = doc.get("skill") if isinstance(doc.get("skill"), str) else Path(path).stem
        skills.append(skill)
        for i, t in enumerate(doc["trials"]):
            if not isinstance(t, dict):
                raise InputError(f"{path}: trial {i} is not an object")
            case, cond, status = t.get("case"), t.get("condition"), t.get("status")
            if not isinstance(case, str) or cond not in CONDITIONS or status not in ("pass", "fail", "error"):
                raise InputError(f"{path}: trial {i} needs case (str), condition in {CONDITIONS} and status "
                                 "pass|fail|error")
            trials.append({"skill": skill, "case": case, "condition": cond, "status": status})
    if not trials:
        raise InputError("no trials in the given reports")
    return trials, skills


def analyse(trials: list[dict], min_uplift: float = 0.0, seed: int = 0) -> dict:
    multi = len({t["skill"] for t in trials}) > 1
    cases: dict[str, dict] = {}
    for t in trials:
        key = f"{t['skill']}/{t['case']}" if multi else t["case"]
        c = cases.setdefault(key, {cond: {"pass": 0, "graded": 0, "errors": 0} for cond in CONDITIONS})
        slot = c[t["condition"]]
        if t["status"] == "error":
            slot["errors"] += 1
        else:
            slot["graded"] += 1
            slot["pass"] += t["status"] == "pass"

    rows, diffs, warnings = [], [], []
    always_pass, always_fail, noisy, one_sided = [], [], [], []
    for key in sorted(cases):
        w, wo = cases[key]["with_skill"], cases[key]["without_skill"]
        if w["graded"] == 0 or wo["graded"] == 0:
            one_sided.append(key)
            continue
        rw, rwo = w["pass"] / w["graded"], wo["pass"] / wo["graded"]
        d = rw - rwo
        diffs.append(d)
        diagnosis = []
        if rw == 1 and rwo == 1:
            always_pass.append(key)
            diagnosis.append("passes without the skill: cannot show uplift")
        if rw == 0 and rwo == 0:
            always_fail.append(key)
            diagnosis.append("fails in both: check is broken or the task is too hard")
        if 0 < rw < 1 or 0 < rwo < 1:
            noisy.append(key)
            diagnosis.append("flips between runs")
        if w["errors"] or wo["errors"]:
            diagnosis.append(f"{w['errors'] + wo['errors']} errored trial(s)")
        rows.append({"case": key, "with_rate": rw, "without_rate": rwo, "uplift": d,
                     "runs": [w["graded"], wo["graded"]], "diagnosis": diagnosis})
    if not diffs:
        raise InputError("no case was graded in both conditions")

    n = len(diffs)
    mean = sum(diffs) / n
    rng = random.Random(seed)
    boots = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT))
    lo, hi = boots[int(0.025 * BOOT)], boots[int(0.975 * BOOT) - 1]
    wins = sum(d > 0 for d in diffs)
    losses = sum(d < 0 for d in diffs)
    p_sign = sign_test(wins, losses)

    tot = {cond: {"pass": sum(c[cond]["pass"] for c in cases.values()),
                  "graded": sum(c[cond]["graded"] for c in cases.values()),
                  "errors": sum(c[cond]["errors"] for c in cases.values())} for cond in CONDITIONS}
    for cond in CONDITIONS:
        g = tot[cond]["graded"]
        tot[cond]["rate"] = tot[cond]["pass"] / g if g else None
        tot[cond]["ci95"] = list(wilson(tot[cond]["pass"], g))
    runs = min(min(r["runs"]) for r in rows)
    errors = tot["with_skill"]["errors"] + tot["without_skill"]["errors"]
    graded = tot["with_skill"]["graded"] + tot["without_skill"]["graded"]

    if n < 10:
        warnings.append(f"only {n} paired cases: the CI is wide; aim for 20+ discriminating cases")
    if runs < 3:
        warnings.append(f"as few as {runs} run(s) per case and condition: use --runs 3 or more to average out "
                        "sampling noise")
    if len(always_pass) > n / 2:
        warnings.append(f"{len(always_pass)} of {n} cases pass without the skill: the set mostly measures what "
                        "the model already knows; add cases where the baseline fails")
    if always_fail:
        warnings.append(f"{len(always_fail)} case(s) fail in both conditions: read the transcripts; the check "
                        "may be wrong")
    base = tot["without_skill"]["rate"]
    if base is not None and base >= 0.9:
        warnings.append(f"baseline pass rate {base:.0%}: near the ceiling, so little uplift is possible")
    if errors and errors / (errors + graded) > 0.05:
        warnings.append(f"{errors} errored trial(s) ({errors / (errors + graded):.0%}): fix the adapter before "
                        "trusting the numbers")
    if one_sided:
        warnings.append(f"{len(one_sided)} case(s) graded in only one condition were left out: {one_sided[:5]}")

    if lo > min_uplift:
        verdict = "helps"
    elif hi < 0:
        verdict = "hurts"
    else:
        verdict = "inconclusive"
    return {"cases": n, "min_runs": runs, "mean_uplift": mean, "ci95": [lo, hi], "min_uplift": min_uplift,
            "cases_better": wins, "cases_worse": losses, "sign_test_p": p_sign, "totals": tot,
            "verdict": verdict, "always_pass": always_pass, "always_fail": always_fail, "noisy": noisy,
            "warnings": warnings, "per_case": rows}


def render_uplift(r: dict, skills: list[str]) -> str:
    t = r["totals"]
    lines = [f"skill(s): {', '.join(sorted(set(skills)))}",
             f"paired cases: {r['cases']} (min {r['min_runs']} run(s) per case and condition)",
             f"pass rate with skill    {t['with_skill']['rate']:.1%} "
             f"(95% CI {t['with_skill']['ci95'][0]:.1%}-{t['with_skill']['ci95'][1]:.1%})",
             f"pass rate without skill {t['without_skill']['rate']:.1%} "
             f"(95% CI {t['without_skill']['ci95'][0]:.1%}-{t['without_skill']['ci95'][1]:.1%})",
             f"uplift (mean per case)  {r['mean_uplift']:+.1%}  paired bootstrap 95% CI "
             f"{r['ci95'][0]:+.1%} to {r['ci95'][1]:+.1%}",
             f"cases better {r['cases_better']}, worse {r['cases_worse']} (sign test p={r['sign_test_p']:.3g})",
             f"VERDICT: {r['verdict'].upper()}", ""]
    lines.append(f"{'case':<34}{'with':>7}{'without':>9}{'uplift':>8}  notes")
    for row in sorted(r["per_case"], key=lambda x: x["uplift"]):
        lines.append(f"{row['case'][:33]:<34}{row['with_rate']:>7.0%}{row['without_rate']:>9.0%}"
                     f"{row['uplift']:>+8.0%}  {'; '.join(row['diagnosis'])}")
    if r["warnings"]:
        lines += [""] + [f"WARNING: {w}" for w in r["warnings"]]
    return "\n".join(lines)


def load_triggers(path: str) -> list[dict]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
        if not isinstance(r, dict) or not isinstance(r.get("prompt"), str):
            raise InputError(f"{path}:{n}: each row needs a 'prompt' string")
        for k in ("should_trigger", "triggered"):
            if not isinstance(r.get(k), bool):
                raise InputError(f"{path}:{n}: '{k}' must be true or false")
        rows.append(r)
    if not rows:
        raise InputError(f"{path}: no rows")
    return rows


def triggers(rows: list[dict]) -> dict:
    tp = [r for r in rows if r["should_trigger"] and r["triggered"]]
    fn = [r for r in rows if r["should_trigger"] and not r["triggered"]]
    fp = [r for r in rows if not r["should_trigger"] and r["triggered"]]
    tn = [r for r in rows if not r["should_trigger"] and not r["triggered"]]
    pos, fired = len(tp) + len(fn), len(tp) + len(fp)
    return {"prompts": len(rows), "should_trigger": pos, "should_not_trigger": len(fp) + len(tn),
            "recall": len(tp) / pos if pos else None, "recall_ci95": list(wilson(len(tp), pos)),
            "precision": len(tp) / fired if fired else None, "precision_ci95": list(wilson(len(tp), fired)),
            "missed": [r["prompt"] for r in fn], "false_triggers": [r["prompt"] for r in fp]}


def render_triggers(r: dict) -> str:
    def pct(v):
        return "n/a" if v is None else f"{v:.0%}"
    lines = [f"prompts {r['prompts']}: {r['should_trigger']} should trigger, {r['should_not_trigger']} should not",
             f"recall    {pct(r['recall'])} (95% CI {r['recall_ci95'][0]:.0%}-{r['recall_ci95'][1]:.0%})",
             f"precision {pct(r['precision'])} (95% CI {r['precision_ci95'][0]:.0%}-{r['precision_ci95'][1]:.0%})"]
    if r["missed"]:
        lines += ["missed (add these situations to the description's 'Use when'):"] + [f"  - {p}" for p in r["missed"]]
    if r["false_triggers"]:
        lines += ["false triggers (narrow the description or add 'When not to use'):"] + \
                 [f"  - {p}" for p in r["false_triggers"]]
    return "\n".join(lines)


def _rate(v: float, flag: str) -> float:
    if not math.isfinite(v) or not -1 <= v <= 1:
        raise InputError(f"{flag} must be between -1 and 1")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Paired skill-uplift analysis and trigger accuracy.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("uplift", help="analyse eval.py report(s)")
    up.add_argument("reports", nargs="+")
    up.add_argument("--min-uplift", type=float, default=0.0, help="CI lower bound must exceed this for 'helps'")
    up.add_argument("--require-uplift", action="store_true", help="exit 1 unless the verdict is 'helps'")
    up.add_argument("--seed", type=int, default=0)
    up.add_argument("--json", action="store_true")
    tr = sub.add_parser("trigger", help="trigger precision/recall from a labelled JSONL")
    tr.add_argument("file")
    tr.add_argument("--min-recall", type=float, default=0.0)
    tr.add_argument("--min-precision", type=float, default=0.0)
    tr.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.cmd == "uplift":
            trials, skills = load_trials(a.reports)
            r = analyse(trials, _rate(a.min_uplift, "--min-uplift"), a.seed)
            print(json.dumps(r, indent=2) if a.json else render_uplift(r, skills))
            if r["verdict"] == "hurts" or (a.require_uplift and r["verdict"] != "helps"):
                return 1
            return 0
        for flag, v in (("--min-recall", a.min_recall), ("--min-precision", a.min_precision)):
            if not 0 <= v <= 1:
                raise InputError(f"{flag} must be between 0 and 1")
        r = triggers(load_triggers(a.file))
        print(json.dumps(r, indent=2) if a.json else render_triggers(r))
        if (r["recall"] is not None and r["recall"] < a.min_recall) or \
           (r["precision"] is not None and r["precision"] < a.min_precision):
            return 1
        return 0
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
