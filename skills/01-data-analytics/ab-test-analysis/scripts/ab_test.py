#!/usr/bin/env python3
"""A/B test planning and analysis with the checks people skip: power, SRM, CUPED, multiple variants, peeking.

Subcommands
  power    sample size per arm before the test starts.
             proportions: --baseline 0.10 --mde 0.01            (absolute lift; --relative for 10% = 0.10)
             means:       --sd 25.0 --mde 1.5
  analyze  per-unit results in a CSV (one row per randomised unit, e.g. user):
             python ab_test.py analyze results.csv --metric converted [--covariate pre_spend]
                    [--variant-col variant] [--control control] [--split 50,50] [--planned-n 8000]
           1. SRM check: chi-square goodness of fit of the arm counts against the planned split. p < 0.001 means
              the randomisation or logging is broken and the effect estimates must not be trusted.
           2. Each treatment against control: difference in means (a 0/1 metric gives a conversion-rate
              difference), relative lift, Welch t-test, 95% confidence interval. Holm correction across
              treatments when there are more than one.
           3. CUPED (Deng et al. 2013) when --covariate names a pre-experiment column: Y - theta*(X - mean X)
              with theta = cov(X, Y) / var(X) pooled over all arms; same tests on the adjusted metric.
           4. A warning when fewer units than --planned-n have been analysed (stopping early on a significant
              result inflates false positives: "peeking").

Exit codes: 0 = analysis done (or plan printed), 1 = SRM detected (do not ship on these numbers),
2 = usage/input error. Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

N = NormalDist()
SRM_ALPHA = 0.001
MAX_ROWS = 10_000_000


class InputError(ValueError):
    pass


# ---------- special functions (Numerical Recipes style continued fractions) ----------

def _betacf(a: float, b: float, x: float) -> float:
    tiny, qab, qap, qam = 1e-300, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_two_sided_p(t: float, df: float) -> float:
    if not math.isfinite(t):
        return 0.0
    return betainc(df / 2, 0.5, df / (df + t * t))


def t_quantile(q: float, df: float) -> float:
    """Inverse Student-t CDF by bisection on the exact CDF (fine for CI half-widths)."""
    lo, hi = 0.0, 1e3
    target = 2 * (1 - q)  # two-sided tail mass
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_two_sided_p(mid, df) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def gammaincc(s: float, x: float) -> float:
    """Regularised upper incomplete gamma Q(s, x)."""
    if x <= 0:
        return 1.0
    if x < s + 1:
        term = total = 1.0 / s
        a = s
        for _ in range(1000):
            a += 1
            term *= x / a
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return max(0.0, 1.0 - total * math.exp(-x + s * math.log(x) - math.lgamma(s)))
    tiny = 1e-300
    b = x + 1 - s
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - s)
        b += 2
        d = an * d + b
        d = 1 / (d if abs(d) > tiny else tiny)
        c = b + an / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(-x + s * math.log(x) - math.lgamma(s)) * h


def chi2_sf(stat: float, df: int) -> float:
    return gammaincc(df / 2, stat / 2)


# ---------- power ----------

def n_proportions(p1: float, p2: float, alpha: float, power: float) -> int:
    za, zb = N.inv_cdf(1 - alpha / 2), N.inv_cdf(power)
    pbar = (p1 + p2) / 2
    num = (za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return math.ceil(num / (p2 - p1) ** 2)


def n_means(sd: float, mde: float, alpha: float, power: float) -> int:
    za, zb = N.inv_cdf(1 - alpha / 2), N.inv_cdf(power)
    return math.ceil(2 * (za + zb) ** 2 * sd ** 2 / mde ** 2)


# ---------- analysis ----------

def _mean_var(xs: list[float]) -> tuple[float, float]:
    n = len(xs)
    m = sum(xs) / n
    return m, (sum((x - m) ** 2 for x in xs) / (n - 1) if n > 1 else 0.0)


def welch(control: list[float], treat: list[float]) -> dict:
    if len(control) < 2 or len(treat) < 2:
        raise InputError("each arm needs at least 2 units")
    mc, vc = _mean_var(control)
    mt, vt = _mean_var(treat)
    se2c, se2t = vc / len(control), vt / len(treat)
    se = math.sqrt(se2c + se2t)
    diff = mt - mc
    if se == 0:
        return {"control_mean": mc, "treatment_mean": mt, "diff": diff, "ci95": [diff, diff],
                "relative_lift": (diff / mc if mc else None), "p_value": 1.0 if diff == 0 else 0.0, "df": None}
    df = (se2c + se2t) ** 2 / ((se2c ** 2 / (len(control) - 1) if se2c else 0)
                               + (se2t ** 2 / (len(treat) - 1) if se2t else 0))
    t = diff / se
    half = t_quantile(0.975, df) * se
    return {"control_mean": mc, "treatment_mean": mt, "diff": diff, "ci95": [diff - half, diff + half],
            "relative_lift": (diff / mc if mc else None), "p_value": t_two_sided_p(t, df), "df": df}


def holm(pvals: list[float]) -> list[float]:
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    adj = [0.0] * len(pvals)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(pvals) - rank) * pvals[i]))
        adj[i] = running
    return adj


def _num(v: str, path: str, line: int, col: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise InputError(f"{path}:{line}: column {col!r} is not a number: {v!r}") from None
    if not math.isfinite(x):
        raise InputError(f"{path}:{line}: column {col!r} is not finite")
    return x


def load_csv(path: str, variant_col: str, metric: str, covariate: str | None):
    try:
        f = open(path, encoding="utf-8-sig", newline="")
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    arms: dict[str, dict[str, list[float]]] = {}
    with f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        for need in [variant_col, metric] + ([covariate] if covariate else []):
            if need not in cols:
                raise InputError(f"{path}: missing column {need!r} (have: {', '.join(cols)})")
        for line, row in enumerate(reader, 2):
            if line > MAX_ROWS:
                raise InputError(f"{path}: more than {MAX_ROWS} rows")
            v = (row[variant_col] or "").strip()
            if not v:
                raise InputError(f"{path}:{line}: empty variant")
            arm = arms.setdefault(v, {"y": [], "x": []})
            arm["y"].append(_num(row[metric], path, line, metric))
            if covariate:
                arm["x"].append(_num(row[covariate], path, line, covariate))
    if len(arms) < 2:
        raise InputError(f"{path}: need at least two variants, found {sorted(arms)}")
    return arms


def srm_check(counts: dict[str, int], split: dict[str, float]) -> dict:
    total = sum(counts.values())
    expected = {k: total * split[k] for k in counts}
    stat = sum((counts[k] - expected[k]) ** 2 / expected[k] for k in counts)
    p = chi2_sf(stat, len(counts) - 1)
    return {"counts": counts, "expected": {k: round(v, 1) for k, v in expected.items()}, "chi2": stat,
            "p_value": p, "srm": p < SRM_ALPHA}


def analyze(arms: dict, control: str, split: dict[str, float], use_cuped: bool, alpha: float = 0.05,
            planned_n: int | None = None) -> dict:
    if control not in arms:
        raise InputError(f"control variant {control!r} not found (variants: {', '.join(sorted(arms))})")
    counts = {k: len(v["y"]) for k, v in sorted(arms.items())}
    srm = srm_check(counts, split)
    treatments = [k for k in sorted(arms) if k != control]

    theta = None
    var_reduction = None
    if use_cuped:
        xs = [x for a in arms.values() for x in a["x"]]
        ys = [y for a in arms.values() for y in a["y"]]
        mx, vx = _mean_var(xs)
        my, vy = _mean_var(ys)
        if vx == 0:
            raise InputError("covariate has zero variance: CUPED needs a pre-experiment metric that varies")
        cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (len(xs) - 1)
        theta = cov / vx
        adj = {k: [y - theta * (x - mx) for x, y in zip(a["x"], a["y"])] for k, a in arms.items()}
        vadj = _mean_var([y for v in adj.values() for y in v])[1]
        var_reduction = 1 - vadj / vy if vy else 0.0

    results = []
    for t in treatments:
        r = {"treatment": t, "raw": welch(arms[control]["y"], arms[t]["y"])}
        if use_cuped:
            r["cuped"] = welch(adj[control], adj[t])
        results.append(r)
    key = "cuped" if use_cuped else "raw"
    adjusted = holm([r[key]["p_value"] for r in results])
    for r, p in zip(results, adjusted):
        r["p_adjusted"] = p
        r["significant"] = p < alpha

    warnings = []
    if srm["srm"]:
        warnings.append(f"sample ratio mismatch (p={srm['p_value']:.2g}): check randomisation, bot filtering, "
                        "redirects and logging before reading any result")
    n_total = sum(counts.values())
    if planned_n is not None and n_total < planned_n:
        warnings.append(f"only {n_total} of the planned {planned_n} units analysed: stopping now because the "
                        "result looks significant inflates false positives (peeking); wait for the planned "
                        "sample or use a sequential test")
    small = [k for k, n in counts.items() if n < 100]
    if small:
        warnings.append(f"arms with fewer than 100 units: {small}; estimates are very noisy")
    return {"control": control, "metric_basis": key, "srm": srm, "cuped_theta": theta,
            "cuped_variance_reduction": var_reduction, "comparisons": results, "alpha": alpha,
            "warnings": warnings}


def parse_split(text: str | None, variants: list[str]) -> dict[str, float]:
    if text is None:
        return {v: 1 / len(variants) for v in variants}
    try:
        parts = [float(x) for x in text.split(",")]
    except ValueError:
        raise InputError(f"--split must be comma-separated numbers: {text!r}") from None
    if len(parts) != len(variants) or any(p <= 0 or not math.isfinite(p) for p in parts):
        raise InputError(f"--split needs {len(variants)} positive weights, in sorted variant order "
                         f"({', '.join(variants)})")
    s = sum(parts)
    return {v: p / s for v, p in zip(variants, parts)}


def render(r: dict) -> str:
    s = r["srm"]
    lines = [f"SRM check: {'FAIL' if s['srm'] else 'ok'} (chi2={s['chi2']:.2f}, p={s['p_value']:.3g}); counts "
             + ", ".join(f"{k}={v} (expected {s['expected'][k]})" for k, v in s["counts"].items())]
    if r["cuped_theta"] is not None:
        lines.append(f"CUPED: theta={r['cuped_theta']:.4g}, variance reduced by {r['cuped_variance_reduction']:.1%}")
    for c in r["comparisons"]:
        for basis in ("raw", "cuped"):
            if basis not in c:
                continue
            m = c[basis]
            lift = f"{m['relative_lift']:+.2%}" if m["relative_lift"] is not None else "n/a"
            lines.append(f"{c['treatment']} vs {r['control']} [{basis}]: {m['control_mean']:.4g} -> "
                         f"{m['treatment_mean']:.4g}, diff {m['diff']:+.4g} (95% CI {m['ci95'][0]:+.4g} to "
                         f"{m['ci95'][1]:+.4g}), lift {lift}, p={m['p_value']:.4g}")
        lines.append(f"  decision basis {r['metric_basis']}: adjusted p={c['p_adjusted']:.4g} -> "
                     f"{'significant' if c['significant'] else 'not significant'} at alpha={r['alpha']}")
    lines += [f"WARNING: {w}" for w in r["warnings"]]
    return "\n".join(lines)


def _prob(v: float, flag: str) -> float:
    if not 0 < v < 1:
        raise InputError(f"{flag} must be between 0 and 1 (exclusive)")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="A/B test power and analysis (SRM, Welch, Holm, CUPED).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pw = sub.add_parser("power", help="sample size per arm")
    pw.add_argument("--baseline", type=float, help="baseline conversion rate (proportions)")
    pw.add_argument("--sd", type=float, help="standard deviation of the metric (means)")
    pw.add_argument("--mde", type=float, required=True, help="minimum detectable effect (absolute)")
    pw.add_argument("--relative", action="store_true", help="--mde is relative to --baseline")
    pw.add_argument("--alpha", type=float, default=0.05)
    pw.add_argument("--power", type=float, default=0.8)
    pw.add_argument("--arms", type=int, default=2, help="number of arms incl. control (Bonferroni on alpha)")
    pw.add_argument("--json", action="store_true")
    an = sub.add_parser("analyze", help="analyse per-unit results")
    an.add_argument("csv")
    an.add_argument("--metric", required=True)
    an.add_argument("--variant-col", default="variant")
    an.add_argument("--control", default="control")
    an.add_argument("--covariate", help="pre-experiment column for CUPED")
    an.add_argument("--split", help="planned traffic weights in sorted variant order, e.g. 50,50")
    an.add_argument("--alpha", type=float, default=0.05)
    an.add_argument("--planned-n", type=int, help="planned total units (warns when analysing early)")
    an.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        _prob(a.alpha, "--alpha")
        if a.cmd == "power":
            _prob(a.power, "--power")
            if a.arms < 2:
                raise InputError("--arms must be at least 2")
            if (a.baseline is None) == (a.sd is None):
                raise InputError("give exactly one of --baseline (proportions) or --sd (means)")
            alpha = a.alpha / (a.arms - 1)
            if a.baseline is not None:
                p1 = _prob(a.baseline, "--baseline")
                mde = a.mde * p1 if a.relative else a.mde
                p2 = p1 + mde
                if mde == 0 or not 0 < p2 < 1:
                    raise InputError("baseline + mde must stay strictly between 0 and 1 and mde must not be 0")
                n = n_proportions(p1, p2, alpha, a.power)
                out = {"kind": "proportions", "baseline": p1, "target": p2, "mde_abs": mde}
            else:
                if a.sd <= 0 or a.mde == 0 or a.relative:
                    raise InputError("--sd must be > 0, --mde non-zero, and --relative only applies to --baseline")
                n = n_means(a.sd, abs(a.mde), alpha, a.power)
                out = {"kind": "means", "sd": a.sd, "mde_abs": a.mde}
            out.update({"alpha_per_comparison": alpha, "power": a.power, "n_per_arm": n, "arms": a.arms,
                        "n_total": n * a.arms})
            print(json.dumps(out, indent=2) if a.json else
                  f"{n} units per arm, {n * a.arms} in total ({out['kind']}, alpha {alpha:.4g} per comparison, "
                  f"power {a.power:.0%}). Fix this number before starting and do not stop early.")
            return 0
        if a.planned_n is not None and a.planned_n <= 0:
            raise InputError("--planned-n must be positive")
        arms = load_csv(a.csv, a.variant_col, a.metric, a.covariate)
        split = parse_split(a.split, sorted(arms))
        r = analyze(arms, a.control, split, bool(a.covariate), a.alpha, a.planned_n)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2) if a.json else render(r))
    return 1 if r["srm"]["srm"] else 0


if __name__ == "__main__":
    sys.exit(main())
