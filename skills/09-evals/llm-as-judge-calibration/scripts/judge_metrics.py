#!/usr/bin/env python3
"""Calibrate a binary LLM judge against human labels and correct the pass rate it reports.

Inputs (JSONL or CSV, auto-detected by extension):
  --labels    calibration set: rows with `human` and `judge` (pass/fail, true/false, yes/no, 1/0)
  --judged    optional: the run you want a pass rate for, rows with `judge` only (no humans)

Reports
  agreement   confusion matrix, TPR (judge passes what humans pass), TNR (judge fails what humans fail),
              accuracy, Cohen's kappa
  rate        raw judge pass rate on --judged (or on --labels), Wilson 95% CI, and the bias-corrected
              estimate theta = (p_obs + TNR - 1) / (TPR + TNR - 1)  (Rogan-Gladen), clipped to [0, 1],
              with a bootstrap 95% CI that resamples BOTH the calibration set and the judged set
Standard library only; deterministic with --seed.

Usage: python judge_metrics.py --labels calib.jsonl [--judged run.jsonl] [--bootstrap 2000] [--seed 0] [--json]
Exit codes: 0 = ok, 1 = judge unusable (TPR + TNR - 1 <= --min-youden), 2 = usage/input error.
"""

import argparse
import csv
import json
import math
import random
import sys
from pathlib import Path

TRUE = {"pass", "true", "yes", "y", "1", "good", "correct", "ok"}
FALSE = {"fail", "false", "no", "n", "0", "bad", "incorrect"}


def to_bool(v, field, n):
    s = str(v).strip().lower()
    if s in TRUE:
        return True
    if s in FALSE:
        return False
    raise ValueError(f"row {n}: cannot read {field}={v!r} as pass/fail")


def read_rows(path):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".csv":
        return list(csv.DictReader(text.splitlines()))
    return [json.loads(l) for l in text.splitlines() if l.strip()]


def confusion(pairs):
    tp = sum(h and j for h, j in pairs)
    tn = sum((not h) and (not j) for h, j in pairs)
    fp = sum((not h) and j for h, j in pairs)
    fn = sum(h and (not j) for h, j in pairs)
    return tp, tn, fp, fn


def rates(pairs):
    tp, tn, fp, fn = confusion(pairs)
    tpr = tp / (tp + fn) if tp + fn else float("nan")
    tnr = tn / (tn + fp) if tn + fp else float("nan")
    n = len(pairs)
    acc = (tp + tn) / n if n else float("nan")
    po = acc
    pe = (((tp + fp) / n) * ((tp + fn) / n) + ((tn + fn) / n) * ((tn + fp) / n)) if n else float("nan")
    kappa = (po - pe) / (1 - pe) if n and pe != 1 else float("nan")
    return {"tp": tp, "tn": tn, "fp": fp, "fn": fn, "tpr": tpr, "tnr": tnr, "accuracy": acc, "kappa": kappa}


def corrected(p_obs, tpr, tnr):
    denom = tpr + tnr - 1
    if not denom > 0:
        return float("nan")
    return min(1.0, max(0.0, (p_obs + tnr - 1) / denom))


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def bootstrap(pairs, judged, b, seed):
    rng = random.Random(seed)
    vals = []
    for _ in range(b):
        cal = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        run = [judged[rng.randrange(len(judged))] for _ in judged]
        r = rates(cal)
        t = corrected(sum(run) / len(run), r["tpr"], r["tnr"])
        if not math.isnan(t):
            vals.append(t)
    if len(vals) < b * 0.5:
        return (float("nan"), float("nan")), len(vals)
    vals.sort()
    return (vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))]), len(vals)


def analyse(label_rows, judged_rows=None, b=2000, seed=0):
    pairs = [(to_bool(r["human"], "human", i), to_bool(r["judge"], "judge", i)) for i, r in enumerate(label_rows, 1)]
    if not pairs:
        raise ValueError("no calibration rows")
    judged = ([to_bool(r["judge"], "judge", i) for i, r in enumerate(judged_rows, 1)] if judged_rows
              else [j for _h, j in pairs])
    if not judged:
        raise ValueError("no judged rows")
    agr = rates(pairs)
    k = sum(judged)
    p_obs = k / len(judged)
    theta = corrected(p_obs, agr["tpr"], agr["tnr"])
    ci, used = bootstrap(pairs, judged, b, seed) if b > 0 else ((float("nan"),) * 2, 0)
    human_rate = sum(h for h, _ in pairs) / len(pairs)
    return {"n_labels": len(pairs), "n_judged": len(judged), "agreement": agr,
            "youden_j": agr["tpr"] + agr["tnr"] - 1,
            "human_pass_rate_on_labels": human_rate,
            "raw_pass_rate": p_obs, "raw_ci95_wilson": wilson(k, len(judged)),
            "corrected_pass_rate": theta, "corrected_ci95_bootstrap": ci, "bootstrap_samples_used": used}


def fmt(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.3f}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Calibrate an LLM judge and bias-correct its pass rate.")
    ap.add_argument("--labels", required=True)
    ap.add_argument("--judged")
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-youden", type=float, default=0.2, help="fail if TPR + TNR - 1 is at or below this")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        res = analyse(read_rows(a.labels), read_rows(a.judged) if a.judged else None, a.bootstrap, a.seed)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    usable = res["youden_j"] > a.min_youden
    if a.json:
        print(json.dumps({**res, "usable": usable}, indent=2))
    else:
        g = res["agreement"]
        print(f"Calibration set: {res['n_labels']} human-labelled rows")
        print(f"  confusion  TP={g['tp']} FN={g['fn']} FP={g['fp']} TN={g['tn']}")
        print(f"  TPR={fmt(g['tpr'])}  TNR={fmt(g['tnr'])}  accuracy={fmt(g['accuracy'])}  kappa={fmt(g['kappa'])}  "
              f"Youden J={fmt(res['youden_j'])}")
        print(f"Judged run: {res['n_judged']} rows")
        lo, hi = res["raw_ci95_wilson"]
        print(f"  raw judge pass rate      {fmt(res['raw_pass_rate'])}  (95% CI {fmt(lo)}-{fmt(hi)}, sampling only)")
        lo, hi = res["corrected_ci95_bootstrap"]
        print(f"  corrected pass rate      {fmt(res['corrected_pass_rate'])}  (95% CI {fmt(lo)}-{fmt(hi)}, bootstrap)")
        if not usable:
            print(f"\nJudge is not usable: TPR + TNR - 1 = {fmt(res['youden_j'])} (<= {a.min_youden}). "
                  "Improve the judge prompt/rubric or label more data.")
        elif g["tnr"] < 0.8:
            print("\nNote: TNR < 0.8 - the judge passes many failures; raw scores will be inflated.")
    return 0 if usable else 1


if __name__ == "__main__":
    sys.exit(main())
