#!/usr/bin/env python3
"""Audit a train/test split for data leakage before trusting a model's score.

Usage
  python leakage_audit.py train.csv test.csv --target churned [--id row_id] [--group customer_id]
         [--time snapshot_date] [--high 0.98] [--medium 0.90] [--json]

Checks (severity in brackets)
  exact-duplicates      [high if >= 1% of test rows, else medium] test rows whose values (all shared columns
                        except --id columns and the target) also occur in train
  near-duplicates       [medium if >= 1%, else low] extra matches after normalising case/whitespace, rounding
                        numbers to 4 significant digits and ignoring the --time column
  group-overlap         [high] --group values (customer, patient, device...) present in both splits
  time-overlap          [high] test rows earlier than the latest train timestamp (--time; ISO dates or numbers)
  identical-to-target   [high] a column that equals the target, or a one-to-one recoding of it (<= 50 values)
  single-feature        [high >= --high, medium >= --medium] one feature alone predicts the target:
                          binary target: rank AUC (Mann-Whitney U, ties averaged; missing values ranked
                          lowest so missingness counts) for numeric columns on train; for categorical
                          columns, per-category positive rates fitted on train and scored on test when the
                          test file has the target (otherwise on train, skipping columns with more distinct
                          values than half the rows). Score = max(AUC, 1 - AUC).
                          multiclass target: categorical columns, accuracy of the per-category majority class
                          (fitted on train, scored on test when possible); flagged only above the
                          majority-class baseline.
                          numeric target (> 10 distinct values): |Spearman rho| for numeric columns.
  name-hint             [low] column names that suggest post-outcome information (_after, outcome, refund,
                        cancel, churn, chargeback, resolved, closed, future, next_ ...). A hint, not proof.
  column-mismatch       [info] columns present in only one split

Exit codes: 0 = no high findings, 1 = at least one high finding, 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from datetime import datetime, timezone

MAX_ROWS = 1_000_000
MAX_COLS = 2_000
MAX_FIELD = 1_000_000
MAX_CLASSES = 50
NAME_HINT = re.compile(
    r"(?:^|_)(after|post|outcome|outcomes|result|results|refund|refunded|chargeback|cancel|cancelled|"
    r"canceled|cancellation|churn|churned|label|target|future|next|resolved|resolution|closed|settled|"
    r"discharge|discharged|diagnosis|final|actual|returned|paid|leak)(?:_|$)"
)
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
_NUM_RE = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d{1,4})?")


class InputError(ValueError):
    pass


def load_csv(path: str) -> tuple[list[str], list[list[str]]]:
    csv.field_size_limit(MAX_FIELD)
    try:
        f = open(path, encoding="utf-8-sig", newline="")
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    with f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            raise InputError(f"{path}: empty file") from None
        except csv.Error as e:
            raise InputError(f"{path}: {e}") from None
        header = [h.strip() for h in header]
        if len(header) > MAX_COLS:
            raise InputError(f"{path}: more than {MAX_COLS} columns")
        if any(not h for h in header) or len(set(header)) != len(header):
            raise InputError(f"{path}: header has empty or duplicate column names")
        rows = []
        try:
            for line, row in enumerate(reader, 2):
                if not row:
                    continue
                if len(row) != len(header):
                    raise InputError(f"{path}:{line}: {len(row)} fields, header has {len(header)}")
                rows.append([v.strip() for v in row])
                if len(rows) > MAX_ROWS:
                    raise InputError(f"{path}: more than {MAX_ROWS} rows")
        except csv.Error as e:
            raise InputError(f"{path}: {e}") from None
    if not rows:
        raise InputError(f"{path}: no data rows")
    return header, rows


def to_float(v: str) -> float | None:
    if not v or len(v) > 64 or not _NUM_RE.fullmatch(v):
        return None
    x = float(v)
    return x if math.isfinite(x) else None


def parse_time(v: str) -> tuple[str, float] | None:
    x = to_float(v)
    if x is not None:
        return ("number", x)
    if len(v) > 64:
        return None
    try:
        dt = datetime.fromisoformat(v[:-1] + "+00:00" if v.endswith(("Z", "z")) else v)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return ("datetime", (dt - datetime(1970, 1, 1)).total_seconds())


def average_ranks(keys: list) -> list[float]:
    order = sorted(range(len(keys)), key=lambda i: keys[i])
    ranks = [0.0] * len(keys)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and keys[order[j + 1]] == keys[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def rank_auc(keys: list, labels: list[bool]) -> float | None:
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    ranks = average_ranks(keys)
    r_pos = sum(r for r, y in zip(ranks, labels) if y)
    return (r_pos - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def spearman(xs: list, ys: list) -> float:
    rx, ry = average_ranks(xs), average_ranks(ys)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else 0.0


def num_key(v: str):
    x = to_float(v)
    return (0, 0.0) if x is None else (1, x)  # missing ranks lowest


def normalise(v: str) -> str:
    x = to_float(v)
    if x is not None:
        return f"{x:.4g}"
    return " ".join(v.lower().split())


def positive_label(labels: set[str]) -> str:
    low = {v.lower(): v for v in labels}
    for pos in ("1", "true", "yes", "y", "positive", "pos"):
        if pos in low:
            return low[pos]
    return sorted(labels)[1]


def audit(train: tuple, test: tuple, target: str, ids: list[str], groups: list[str], time_col: str | None,
          high: float = 0.98, medium: float = 0.90) -> dict:
    (h_tr, r_tr), (h_te, r_te) = train, test
    if target not in h_tr:
        raise InputError(f"target {target!r} not in train columns")
    for c in ids + groups + ([time_col] if time_col else []):
        if c not in h_tr or c not in h_te:
            raise InputError(f"column {c!r} must exist in both train and test")
    findings: list[dict] = []

    def add(sev, check, msg, column=None, **details):
        findings.append({"severity": sev, "check": check, "column": column, "message": msg, "details": details})

    itr = {c: i for i, c in enumerate(h_tr)}
    ite = {c: i for i, c in enumerate(h_te)}
    only_tr = [c for c in h_tr if c not in ite and c != target]
    only_te = [c for c in h_te if c not in itr]
    if only_tr or only_te:
        add("info", "column-mismatch", "columns present in only one split",
            train_only=only_tr, test_only=only_te)
    shared = [c for c in h_tr if c in ite and c != target]
    test_has_target = target in ite
    n_te = len(r_te)

    # duplicates
    key_cols = [c for c in shared if c not in ids]
    if key_cols:
        exact_tr = {tuple(r[itr[c]] for c in key_cols) for r in r_tr}
        exact = sum(tuple(r[ite[c]] for c in key_cols) in exact_tr for r in r_te)
        if exact:
            frac = exact / n_te
            add("high" if frac >= 0.01 else "medium", "exact-duplicates",
                f"{exact} test rows ({frac:.1%}) also appear in train (ignoring id columns and the target)",
                count=exact, fraction=round(frac, 4))
        near_cols = [c for c in key_cols if c != time_col]
        if near_cols:
            near_tr = {tuple(normalise(r[itr[c]]) for c in near_cols) for r in r_tr}
            near = sum(tuple(normalise(r[ite[c]]) for c in near_cols) in near_tr for r in r_te) - exact
            if near > 0:
                frac = near / n_te
                add("medium" if frac >= 0.01 else "low", "near-duplicates",
                    f"{near} more test rows match train after normalising case, whitespace, numeric rounding"
                    + (f" and ignoring {time_col!r}" if time_col in key_cols else ""),
                    count=near, fraction=round(frac, 4))

    # group overlap
    for g in groups:
        g_tr = {r[itr[g]] for r in r_tr if r[itr[g]]}
        overlap = {r[ite[g]] for r in r_te if r[ite[g]]} & g_tr
        if overlap:
            rows = sum(r[ite[g]] in overlap for r in r_te)
            add("high", "group-overlap",
                f"{len(overlap)} {g!r} values appear in both splits ({rows} test rows): split by group "
                "(GroupKFold / GroupShuffleSplit)", column=g, groups=len(overlap), test_rows=rows,
                examples=sorted(overlap)[:5])

    # time overlap
    if time_col:
        def times(rows, idx, name):
            out, kinds = [], set()
            for line, r in enumerate(rows, 2):
                v = r[idx]
                if not v:
                    continue
                p = parse_time(v)
                if p is None:
                    raise InputError(f"{name}:{line}: cannot parse {time_col!r} value {v[:40]!r} as ISO date or number")
                kinds.add(p[0])
                out.append(p[1])
            if len(kinds) > 1:
                raise InputError(f"{name}: {time_col!r} mixes numbers and dates")
            return out, kinds
        t_tr, k_tr = times(r_tr, itr[time_col], "train")
        t_te, k_te = times(r_te, ite[time_col], "test")
        if k_tr and k_te and k_tr != k_te:
            raise InputError(f"{time_col!r} is a date in one split and a number in the other")
        if t_tr and t_te:
            t_max = max(t_tr)
            early = sum(t < t_max for t in t_te)
            if early:
                add("high", "time-overlap",
                    f"{early} test rows ({early / len(t_te):.1%}) are earlier than the latest train row: the model "
                    "trains on the future; split by time (TimeSeriesSplit / a cutoff date)",
                    column=time_col, test_rows=early)

    # target analysis
    y_idx = itr[target]
    lab_rows = [r for r in r_tr if r[y_idx]]
    labels = {r[y_idx] for r in lab_rows}
    y_te_idx = ite.get(target)
    lab_te = [r for r in r_te if r[y_te_idx]] if test_has_target else []
    if len(labels) < 2:
        raise InputError(f"target {target!r} has fewer than two distinct values in train")
    numeric_target = all(to_float(v) is not None for v in labels)
    if len(labels) == 2:
        kind = "binary"
    elif numeric_target and len(labels) > 10:
        kind = "numeric"
    elif len(labels) <= MAX_CLASSES:
        kind = "multiclass"
    else:
        kind = "unsupported"
    features = [c for c in shared if c not in ids and c not in groups and c != time_col]
    identical: set[str] = set()
    for c in features:
        fwd: dict[str, str] = {}
        back: dict[str, str] = {}
        ok = True
        for r in lab_rows:
            v, y = r[itr[c]], r[y_idx]
            if fwd.setdefault(v, y) != y or back.setdefault(y, v) != v:
                ok = False
                break
        same = ok and all(r[itr[c]] == r[y_idx] for r in lab_rows)
        # with many distinct values any unique-valued column is trivially one-to-one: require equality
        if ok and len(fwd) >= 2 and (same or len(fwd) <= MAX_CLASSES):
            identical.add(c)
            add("high", "identical-to-target",
                f"{c!r} {'equals' if same else 'is a one-to-one recoding of'} the target {target!r}: drop it",
                column=c)

    scores: list[dict] = []
    pos = positive_label(labels) if kind == "binary" else None
    for c in features:
        if c in identical:
            continue
        ci = itr[c]
        vals = [r[ci] for r in lab_rows]
        nonempty = [v for v in vals if v]
        is_num = bool(nonempty) and all(to_float(v) is not None for v in nonempty)
        score = metric = None
        if kind == "binary":
            if is_num:
                auc = rank_auc([num_key(v) for v in vals], [r[y_idx] == pos for r in lab_rows])
                metric = "rank AUC (train)"
            else:
                cnt: dict[str, list[int]] = {}
                for r in lab_rows:
                    s = cnt.setdefault(r[ci], [0, 0])
                    s[0] += r[y_idx] == pos
                    s[1] += 1
                base = sum(v[0] for v in cnt.values()) / len(lab_rows)
                if lab_te and c in ite:
                    eval_rows, idx, yi, metric = lab_te, ite[c], y_te_idx, "category-rate AUC (train->test)"
                elif len(cnt) <= len(lab_rows) / 2:
                    eval_rows, idx, yi, metric = lab_rows, ci, y_idx, "category-rate AUC (train, in-sample)"
                else:
                    continue
                rate = {k: v[0] / v[1] for k, v in cnt.items()}
                auc = rank_auc([rate.get(r[idx], base) for r in eval_rows], [r[yi] == pos for r in eval_rows])
            if auc is not None:
                score = max(auc, 1 - auc)
        elif kind == "numeric" and is_num:
            pairs = [(num_key(r[ci]), to_float(r[y_idx])) for r in lab_rows]
            score = abs(spearman([p[0] for p in pairs], [p[1] for p in pairs]))
            metric = "|Spearman rho| (train)"
        elif kind == "multiclass" and not is_num:
            cnt2: dict[str, dict[str, int]] = {}
            for r in lab_rows:
                d = cnt2.setdefault(r[ci], {})
                d[r[y_idx]] = d.get(r[y_idx], 0) + 1
            overall: dict[str, int] = {}
            for r in lab_rows:
                overall[r[y_idx]] = overall.get(r[y_idx], 0) + 1
            fallback = max(overall, key=overall.get)
            maj = {k: max(d, key=d.get) for k, d in cnt2.items()}
            if lab_te and c in ite:
                eval_rows, idx, yi, metric = lab_te, ite[c], y_te_idx, "category-majority accuracy (train->test)"
            elif len(cnt2) <= len(lab_rows) / 2:
                eval_rows, idx, yi, metric = lab_rows, ci, y_idx, "category-majority accuracy (train)"
            else:
                continue
            acc = sum(maj.get(r[idx], fallback) == r[yi] for r in eval_rows) / len(eval_rows)
            baseline = sum(r[yi] == fallback for r in eval_rows) / len(eval_rows)
            score = acc if acc - baseline >= 0.1 else None
        if score is None:
            continue
        scores.append({"column": c, "score": round(score, 4), "metric": metric})
        if score >= high:
            add("high", "single-feature",
                f"{c!r} alone predicts {target!r} almost perfectly ({metric} = {score:.3f}): check it is known "
                "at prediction time", column=c, score=round(score, 4))
        elif score >= medium:
            add("medium", "single-feature",
                f"{c!r} alone is a very strong predictor ({metric} = {score:.3f}): confirm it is not a label proxy",
                column=c, score=round(score, 4))
    for c in h_tr:
        if c != target and NAME_HINT.search(c[:200].lower()):
            add("low", "name-hint", f"{c!r}: name suggests information recorded after the outcome", column=c)
    findings.sort(key=lambda f: SEVERITY_ORDER[f["severity"]])
    scores.sort(key=lambda s: -s["score"])
    counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITY_ORDER}
    return {"train_rows": len(r_tr), "test_rows": n_te, "target": target, "target_kind": kind,
            "test_has_target": test_has_target, "counts": counts, "findings": findings,
            "top_features": scores[:10]}


def render(res: dict) -> str:
    lines = [f"train {res['train_rows']} rows, test {res['test_rows']} rows; target {res['target']!r} "
             f"({res['target_kind']}{'' if res['test_has_target'] else ', not in test'})"]
    for f in res["findings"]:
        lines.append(f"  {f['severity'].upper():6} {f['check']:20} {f['message']}")
    if res["top_features"]:
        lines.append("Strongest single features:")
        lines += [f"  {s['column']}: {s['score']:.3f} ({s['metric']})" for s in res["top_features"][:5]]
    c = res["counts"]
    lines.append(f"{c['high']} high, {c['medium']} medium, {c['low']} low"
                 + (" - LEAKAGE LIKELY: do not trust the test score" if c["high"] else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit a train/test split for data leakage.")
    ap.add_argument("train")
    ap.add_argument("test")
    ap.add_argument("--target", required=True)
    ap.add_argument("--id", action="append", default=[], help="row identifier column (repeatable)")
    ap.add_argument("--group", action="append", default=[], help="entity column that must not span splits")
    ap.add_argument("--time", help="timestamp column (ISO 8601 or number)")
    ap.add_argument("--high", type=float, default=0.98, help="single-feature score for a high finding")
    ap.add_argument("--medium", type=float, default=0.90, help="single-feature score for a medium finding")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        for name, v in (("--high", a.high), ("--medium", a.medium)):
            if not (math.isfinite(v) and 0.5 <= v <= 1.0):
                raise InputError(f"{name} must be between 0.5 and 1")
        if a.medium > a.high:
            raise InputError("--medium must not exceed --high")
        if a.target in a.id + a.group + ([a.time] if a.time else []):
            raise InputError("the target cannot also be an id, group or time column")
        res = audit(load_csv(a.train), load_csv(a.test), a.target, a.id, a.group, a.time, a.high, a.medium)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2) if a.json else render(res))
    return 1 if res["counts"]["high"] else 0


if __name__ == "__main__":
    sys.exit(main())
