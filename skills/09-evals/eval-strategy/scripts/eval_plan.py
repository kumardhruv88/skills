#!/usr/bin/env python3
"""Size eval sets and check an eval plan for gaps before anyone writes an eval.

Subcommands
  size   How many cases an eval needs.
           precision:  --pass-rate 0.8 --half-width 0.05
               smallest n whose Wilson score interval (Wilson 1927) at the expected pass rate has a
               half-width <= the target. The Wilson half-width is
               z*sqrt(p(1-p)/n + z^2/(4n^2)) / (1 + z^2/n).
           paired difference (two prompt/model versions on the SAME cases, McNemar test):
               --discordance 0.15 --difference 0.05 [--power 0.8] [--alpha 0.05]
               discordance = expected share of cases whose verdict flips between versions (both directions),
               difference  = expected net change in pass rate (fail->pass minus pass->fail share).
               Normal approximation of Connor (1987), Biometrics 43(1):207-211:
               n = [z_{1-a/2} sqrt(psi) + z_{1-b} sqrt(psi - delta^2)]^2 / delta^2
               with psi = discordance and delta = difference (delta < psi). Approximate: add a few cases
               and confirm with the exact McNemar test (regression-evals-in-ci) on real runs.
           --table prints both tables at the chosen confidence.
  plan   Validate an eval-plan JSON (see assets/eval-plan.example.json) and report gaps:
           - every failure mode has at least one check of type code | judge | human,
           - judge checks are binary and reference a calibration file that exists (path relative to the plan),
           - every P0 failure mode has a CI gate (a code or judge check with "ci_gate": true),
           - generic metrics (helpfulness, bleu, rouge, ...) are not used without validation,
           - dataset cases (excluding the dev split) meet the Wilson sample-size requirement of the mode,
           - no dataset overlaps few-shot/prompt examples (leakage),
           - judge cost per CI run stays inside the budget.
         Warnings (do not fail): no error-analysis evidence, synthetic-only data, no human review anywhere.

Exit codes: 0 = ok / no gaps, 1 = gaps found, 2 = usage or input error. Python 3.10+, standard library only,
no network, reads only the files given.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

MAX_PLAN_BYTES = 2_000_000
MAX_FAILURE_MODES = 500
MAX_ITEMS = 200
MAX_N = 100_000_000
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
PRIORITIES = ("P0", "P1", "P2")
CHECK_TYPES = ("code", "judge", "human")
BINARY_SCALES = ("binary", "pass_fail")
SPLITS = ("dev", "test", "online")
DEFAULT_HALF_WIDTH = {"P0": 0.05, "P1": 0.10, "P2": 0.15}
GENERIC_METRICS = {"helpfulness", "quality", "overall_quality", "coherence", "fluency", "relevance",
                   "bleu", "rouge", "rouge-l", "meteor", "bertscore", "perplexity", "g-eval", "geval"}

TOP_KEYS = {"product", "version", "confidence", "default_half_width", "budget", "human_review", "failure_modes",
            "notes"}
FM_KEYS = {"id", "description", "priority", "evidence", "expected_pass_rate", "max_half_width", "checks",
           "datasets", "notes"}
CHECK_KEYS = {"id", "type", "description", "ci_gate", "calibration", "scale", "metric", "validated", "cadence",
              "notes"}
DATASET_KEYS = {"source", "size", "split", "synthetic", "few_shot_overlap", "notes"}
BUDGET_KEYS = {"usd_per_judge_call", "max_usd_per_ci_run", "repeats"}
HUMAN_KEYS = {"cadence", "traces_per_review", "reviewer"}


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- statistics

def z_for(confidence: float) -> float:
    return NormalDist().inv_cdf(1 - (1 - confidence) / 2)


def wilson_half_width(p: float, n: int, z: float) -> float:
    return z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)


def wilson_interval(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = wilson_half_width(p, n, z)
    return (max(0.0, centre - half), min(1.0, centre + half))


def n_for_half_width(p: float, half_width: float, confidence: float = 0.95) -> int:
    """Smallest n with Wilson half-width <= half_width at pass rate p (half-width decreases with n)."""
    if not 0 <= p <= 1:
        raise InputError("pass rate must be in [0, 1]")
    if not 0 < half_width < 0.5:
        raise InputError("half-width must be in (0, 0.5)")
    z = z_for(confidence)
    lo, hi = 1, 1
    while wilson_half_width(p, hi, z) > half_width:
        hi *= 2
        if hi > MAX_N:
            raise InputError("required n is unreasonably large; relax the half-width")
    while lo < hi:
        mid = (lo + hi) // 2
        if wilson_half_width(p, mid, z) <= half_width:
            hi = mid
        else:
            lo = mid + 1
    return lo


def n_mcnemar(discordance: float, difference: float, power: float = 0.8, alpha: float = 0.05) -> int:
    """Connor (1987) normal approximation for the number of paired cases (two-sided alpha)."""
    psi, delta = discordance, abs(difference)
    if not 0 < psi <= 1:
        raise InputError("discordance must be in (0, 1]")
    if not 0 < delta < psi:
        raise InputError("difference must be non-zero and smaller than the discordance (|delta| < psi)")
    if not 0 < power < 1 or not 0 < alpha < 1:
        raise InputError("power and alpha must be in (0, 1)")
    za = NormalDist().inv_cdf(1 - alpha / 2)
    zb = NormalDist().inv_cdf(power)
    n = (za * math.sqrt(psi) + zb * math.sqrt(psi - delta * delta)) ** 2 / (delta * delta)
    return math.ceil(n - 1e-9)


PASS_RATES = (0.5, 0.7, 0.8, 0.9, 0.95)
HALF_WIDTHS = (0.10, 0.05, 0.03)
DISCORDANCES = (0.10, 0.20, 0.30)
DIFFERENCES = (0.03, 0.05, 0.10)


def size_tables(confidence: float, power: float, alpha: float) -> dict:
    wil = {f"{p:.2f}": {f"{h:.2f}": n_for_half_width(p, h, confidence) for h in HALF_WIDTHS} for p in PASS_RATES}
    mcn = {}
    for d in DISCORDANCES:
        mcn[f"{d:.2f}"] = {f"{x:.2f}": (n_mcnemar(d, x, power, alpha) if x < d else None) for x in DIFFERENCES}
    return {"confidence": confidence, "power": power, "alpha": alpha, "wilson_n": wil, "mcnemar_n": mcn}


# ---------------------------------------------------------------- plan validation

def _type(value, kind, where):
    ok = {"str": isinstance(value, str) and value.strip() != "",
          "num": isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
          "int": isinstance(value, int) and not isinstance(value, bool),
          "bool": isinstance(value, bool),
          "list": isinstance(value, list),
          "dict": isinstance(value, dict)}[kind]
    if not ok:
        raise InputError(f"{where}: expected {kind}, got {type(value).__name__}")
    return value


def _keys(obj, allowed, where):
    extra = sorted(set(obj) - allowed)
    if extra:
        raise InputError(f"{where}: unknown key(s) {extra} (allowed: {sorted(allowed)})")


def _prob(value, where, lo_open=False):
    _type(value, "num", where)
    if not (0 < value < 1 if lo_open else 0 <= value <= 1):
        raise InputError(f"{where}: must be in {'(0, 1)' if lo_open else '[0, 1]'}")
    return float(value)


def load_plan(path: Path) -> dict:
    if not path.is_file():
        raise InputError(f"{path}: not a file")
    if path.stat().st_size > MAX_PLAN_BYTES:
        raise InputError(f"{path}: larger than {MAX_PLAN_BYTES} bytes")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InputError(f"{path}: not valid UTF-8 JSON ({e})") from e
    _type(plan, "dict", "plan")
    _keys(plan, TOP_KEYS, "plan")
    return plan


def check_plan(plan: dict, base_dir: Path, check_files: bool = True) -> dict:
    gaps: list[dict] = []
    warnings: list[dict] = []

    def gap(fm, msg):
        gaps.append({"failure_mode": fm, "gap": msg})

    def warn(fm, msg):
        warnings.append({"failure_mode": fm, "warning": msg})

    _type(plan.get("product"), "str", "plan.product")
    confidence = plan.get("confidence", 0.95)
    if _prob(confidence, "plan.confidence", lo_open=True) < 0.5:
        raise InputError("plan.confidence: must be at least 0.5")
    hw_default = dict(DEFAULT_HALF_WIDTH)
    if "default_half_width" in plan:
        _type(plan["default_half_width"], "dict", "plan.default_half_width")
        _keys(plan["default_half_width"], set(PRIORITIES), "plan.default_half_width")
        for k, v in plan["default_half_width"].items():
            hw_default[k] = _prob(v, f"plan.default_half_width.{k}", lo_open=True)
    budget = plan.get("budget")
    if budget is not None:
        _type(budget, "dict", "plan.budget")
        _keys(budget, BUDGET_KEYS, "plan.budget")
        for k in ("usd_per_judge_call", "max_usd_per_ci_run"):
            if k in budget and (_type(budget[k], "num", f"plan.budget.{k}") < 0):
                raise InputError(f"plan.budget.{k}: must be >= 0")
        if "repeats" in budget and not 1 <= _type(budget["repeats"], "int", "plan.budget.repeats") <= 20:
            raise InputError("plan.budget.repeats: must be 1..20")
    human_review = plan.get("human_review")
    if human_review is not None:
        _type(human_review, "dict", "plan.human_review")
        _keys(human_review, HUMAN_KEYS, "plan.human_review")

    fms = _type(plan.get("failure_modes"), "list", "plan.failure_modes")
    if not fms:
        raise InputError("plan.failure_modes: must not be empty (start from error analysis)")
    if len(fms) > MAX_FAILURE_MODES:
        raise InputError(f"plan.failure_modes: more than {MAX_FAILURE_MODES}")

    seen: set[str] = set()
    report_modes = []
    any_human = human_review is not None
    ci_judge_calls = 0
    for i, fm in enumerate(fms):
        where = f"failure_modes[{i}]"
        _type(fm, "dict", where)
        _keys(fm, FM_KEYS, where)
        fid = _type(fm.get("id"), "str", f"{where}.id")
        if not ID_RE.match(fid):
            raise InputError(f"{where}.id: {fid!r} must match {ID_RE.pattern}")
        if fid in seen:
            raise InputError(f"{where}.id: duplicate {fid!r}")
        seen.add(fid)
        where = f"failure_modes[{fid}]"
        prio = fm.get("priority")
        if prio not in PRIORITIES:
            raise InputError(f"{where}.priority: must be one of {PRIORITIES}")
        _type(fm.get("description"), "str", f"{where}.description")
        if "evidence" in fm:
            _type(fm["evidence"], "str", f"{where}.evidence")
        else:
            warn(fid, "no 'evidence': is this failure mode grounded in error analysis of real traces?")
        p = _prob(fm.get("expected_pass_rate", 0.5), f"{where}.expected_pass_rate")
        hw = _prob(fm["max_half_width"], f"{where}.max_half_width", lo_open=True) if "max_half_width" in fm \
            else hw_default[prio]
        if hw >= 0.5:
            raise InputError(f"{where}.max_half_width: must be below 0.5")
        required = n_for_half_width(p, hw, confidence)

        checks = _type(fm.get("checks", []), "list", f"{where}.checks")
        if len(checks) > MAX_ITEMS:
            raise InputError(f"{where}.checks: more than {MAX_ITEMS}")
        if not checks:
            gap(fid, "no checks: map it to at least one code, judge or human check")
        gated = False
        for j, c in enumerate(checks):
            cw = f"{where}.checks[{j}]"
            _type(c, "dict", cw)
            _keys(c, CHECK_KEYS, cw)
            ctype = c.get("type")
            if ctype not in CHECK_TYPES:
                raise InputError(f"{cw}.type: must be one of {CHECK_TYPES}")
            cid = c.get("id", f"#{j}")
            _type(cid, "str", f"{cw}.id")
            ci_gate = _type(c.get("ci_gate", False), "bool", f"{cw}.ci_gate")
            validated = _type(c.get("validated", False), "bool", f"{cw}.validated")
            if ctype == "human":
                any_human = True
                if ci_gate:
                    gap(fid, f"check {cid}: a human check cannot gate CI on every PR; gate with code or a calibrated judge")
            elif ci_gate:
                gated = True
            if ctype == "judge":
                scale = c.get("scale", "binary")
                _type(scale, "str", f"{cw}.scale")
                if scale not in BINARY_SCALES:
                    gap(fid, f"check {cid}: judge scale {scale!r}; use one binary pass/fail criterion per judge")
                cal = c.get("calibration")
                if cal is None:
                    gap(fid, f"check {cid}: uncalibrated judge; add a human-labelled calibration file "
                             "(llm-as-judge-calibration) before trusting or gating on it")
                else:
                    _type(cal, "str", f"{cw}.calibration")
                    if check_files and not (base_dir / cal).is_file():
                        gap(fid, f"check {cid}: calibration file not found: {cal}")
                if ci_gate:
                    ci_judge_calls += 1
            metric = c.get("metric")
            if metric is not None:
                _type(metric, "str", f"{cw}.metric")
                if metric.strip().lower() in GENERIC_METRICS and not validated and c.get("calibration") is None:
                    gap(fid, f"check {cid}: generic/off-the-shelf metric {metric!r} without validation against "
                             "human labels; replace it with a failure-specific check or validate it")
        if prio == "P0" and not gated:
            gap(fid, "P0 failure mode has no CI gate (a code or judge check with \"ci_gate\": true)")

        datasets = _type(fm.get("datasets", []), "list", f"{where}.datasets")
        if len(datasets) > MAX_ITEMS:
            raise InputError(f"{where}.datasets: more than {MAX_ITEMS}")
        decision_n = 0
        all_synthetic = bool(datasets)
        for j, d in enumerate(datasets):
            dw = f"{where}.datasets[{j}]"
            _type(d, "dict", dw)
            _keys(d, DATASET_KEYS, dw)
            src = _type(d.get("source"), "str", f"{dw}.source")
            size = _type(d.get("size"), "int", f"{dw}.size")
            if size < 0:
                raise InputError(f"{dw}.size: must be >= 0")
            split = d.get("split", "test")
            if split not in SPLITS:
                raise InputError(f"{dw}.split: must be one of {SPLITS}")
            synthetic = _type(d.get("synthetic", False), "bool", f"{dw}.synthetic")
            all_synthetic = all_synthetic and synthetic
            if _type(d.get("few_shot_overlap", False), "bool", f"{dw}.few_shot_overlap"):
                gap(fid, f"dataset {src!r} overlaps the prompt's few-shot examples: eval-set leakage")
            if split != "dev":
                decision_n += size
        if not datasets:
            gap(fid, "no dataset: name where the cases come from and how many")
        elif decision_n < required:
            gap(fid, f"{decision_n} non-dev cases but {required} needed for +/-{hw:.2f} at pass rate {p:.2f} "
                     f"({confidence:.0%} Wilson)")
        if all_synthetic:
            warn(fid, "all cases are synthetic: add real traces, or confirm synthetic cases match real failures")
        report_modes.append({"id": fid, "priority": prio, "checks": len(checks), "ci_gated": gated,
                             "cases_non_dev": decision_n, "cases_required": required,
                             "expected_pass_rate": p, "max_half_width": hw})

    if not any_human:
        warnings.append({"failure_mode": None,
                         "warning": "no human review anywhere: schedule regular trace review to find new failure modes"})

    cost = None
    if budget and "usd_per_judge_call" in budget:
        repeats = budget.get("repeats", 1)
        calls = 0
        for fm in fms:
            gated_judges = sum(1 for c in fm.get("checks", []) if c.get("type") == "judge" and c.get("ci_gate"))
            calls += gated_judges * sum(d["size"] for d in fm.get("datasets", []) if d.get("split", "test") != "dev")
        cost = round(calls * repeats * float(budget["usd_per_judge_call"]), 6)
        if "max_usd_per_ci_run" in budget and cost > budget["max_usd_per_ci_run"]:
            gaps.append({"failure_mode": None,
                         "gap": f"judge cost per CI run ${cost:.2f} exceeds budget ${budget['max_usd_per_ci_run']:.2f}: "
                                "move checks to code, gate on a smaller PR subset, or run the full set nightly"})

    return {"product": plan["product"], "confidence": confidence, "failure_modes": report_modes,
            "ci_judge_cost_usd": cost, "gaps": gaps, "warnings": warnings, "ok": not gaps}


# ---------------------------------------------------------------- CLI

def _print_tables(t: dict) -> None:
    print(f"Cases for a Wilson {t['confidence']:.0%} CI half-width (rows: expected pass rate)")
    print("  pass rate  " + "  ".join(f"+/-{h:>5.2f}" for h in HALF_WIDTHS))
    for p, row in t["wilson_n"].items():
        print(f"  {p:>9}  " + "  ".join(f"{row[f'{h:.2f}']:>8}" for h in HALF_WIDTHS))
    print(f"\nPaired cases to detect a net difference with McNemar (power {t['power']:.0%}, two-sided alpha "
          f"{t['alpha']}; Connor 1987 approximation; rows: discordance)")
    print("  discord.   " + "  ".join(f"diff {x:>4.2f}" for x in DIFFERENCES))
    for d, row in t["mcnemar_n"].items():
        print(f"  {d:>8}   " + "  ".join(f"{(row[f'{x:.2f}'] if row[f'{x:.2f}'] is not None else '-'):>9}"
                                         for x in DIFFERENCES))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Eval-set sizing (Wilson, McNemar) and eval-plan gap check.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sz = sub.add_parser("size", help="cases needed for a CI width or a paired difference")
    sz.add_argument("--pass-rate", type=float, help="expected pass rate (Wilson precision)")
    sz.add_argument("--half-width", type=float, help="target 95%% CI half-width, e.g. 0.05")
    sz.add_argument("--discordance", type=float, help="expected share of cases that flip between versions")
    sz.add_argument("--difference", type=float, help="net pass-rate difference to detect")
    sz.add_argument("--confidence", type=float, default=0.95)
    sz.add_argument("--power", type=float, default=0.8)
    sz.add_argument("--alpha", type=float, default=0.05)
    sz.add_argument("--table", action="store_true", help="print the standard tables")
    sz.add_argument("--json", action="store_true")
    pl = sub.add_parser("plan", help="validate an eval-plan JSON and report gaps")
    pl.add_argument("plan")
    pl.add_argument("--no-file-check", action="store_true", help="do not check that calibration files exist")
    pl.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.cmd == "size":
            if not 0.5 <= a.confidence < 1:
                raise InputError("--confidence must be in [0.5, 1)")
            out: dict = {}
            want_wilson = a.pass_rate is not None or a.half_width is not None
            want_mcn = a.discordance is not None or a.difference is not None
            if not (want_wilson or want_mcn or a.table):
                raise InputError("give --pass-rate/--half-width, --discordance/--difference, or --table")
            if want_wilson:
                if a.pass_rate is None or a.half_width is None:
                    raise InputError("give both --pass-rate and --half-width")
                out["wilson"] = {"pass_rate": a.pass_rate, "half_width": a.half_width, "confidence": a.confidence,
                                 "n": n_for_half_width(a.pass_rate, a.half_width, a.confidence)}
            if want_mcn:
                if a.discordance is None or a.difference is None:
                    raise InputError("give both --discordance and --difference")
                out["mcnemar"] = {"discordance": a.discordance, "difference": a.difference, "power": a.power,
                                  "alpha": a.alpha, "method": "Connor (1987) normal approximation",
                                  "n": n_mcnemar(a.discordance, a.difference, a.power, a.alpha)}
            if a.table:
                if not 0 < a.power < 1 or not 0 < a.alpha < 1:
                    raise InputError("power and alpha must be in (0, 1)")
                out["tables"] = size_tables(a.confidence, a.power, a.alpha)
            if a.json:
                print(json.dumps(out, indent=2))
            else:
                if "wilson" in out:
                    w = out["wilson"]
                    print(f"{w['n']} cases for +/-{w['half_width']:.3f} at pass rate {w['pass_rate']:.2f} "
                          f"({w['confidence']:.0%} Wilson interval)")
                if "mcnemar" in out:
                    m = out["mcnemar"]
                    print(f"{m['n']} paired cases to detect a {m['difference']:+.3f} net change with "
                          f"{m['discordance']:.2f} discordance (power {m['power']:.0%}, alpha {m['alpha']}; "
                          "Connor 1987 approximation, confirm with the exact McNemar test)")
                if "tables" in out:
                    _print_tables(out["tables"])
            return 0
        path = Path(a.plan)
        res = check_plan(load_plan(path), path.parent, check_files=not a.no_file_check)
    except (InputError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"Eval plan: {res['product']}  ({len(res['failure_modes'])} failure modes)")
        for m in res["failure_modes"]:
            print(f"  {m['priority']} {m['id']:<28} checks={m['checks']} ci_gate={'yes' if m['ci_gated'] else 'no'} "
                  f"cases={m['cases_non_dev']}/{m['cases_required']}")
        if res["ci_judge_cost_usd"] is not None:
            print(f"  judge cost per CI run: ${res['ci_judge_cost_usd']:.2f}")
        for g in res["gaps"]:
            print(f"GAP  [{g['failure_mode'] or 'plan'}] {g['gap']}")
        for w in res["warnings"]:
            print(f"WARN [{w['failure_mode'] or 'plan'}] {w['warning']}")
        print("OK: no gaps" if res["ok"] else f"{len(res['gaps'])} gap(s): fix before relying on this plan")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
