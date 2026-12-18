#!/usr/bin/env python3
"""Regenerate the example train/test pairs in ../assets deterministically (seeded, standard library only).

  clean_train.csv / clean_test.csv   churn snapshots split by time at 2025-10-01, one row per customer
  leaky_train.csv / leaky_test.csv   the same kind of data with planted leakage:
      random (not time) split            -> time-overlap
      12 train rows copied into test     -> exact-duplicates and group-overlap (same customer_id)
      cancel_reason (filled only for churners)        -> near-perfect single feature + name hint
      refund_amount (mostly non-zero for churners)    -> strong single feature + name hint
      churn_flag ("yes"/"no" recoding of churned)     -> identical-to-target

Usage: python make_examples.py [--out DIR]   (default: the skill's assets folder). Exit 0, or 2 on usage error.
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from datetime import date, timedelta
from pathlib import Path

SEED = 20261219
N = 500
CUTOFF = date(2025, 10, 1)
BASE_COLS = ["row_id", "customer_id", "snapshot_date", "plan", "region", "tenure_months", "monthly_spend",
             "support_tickets"]
REASONS = ["price", "switched_competitor", "no_longer_needed", "missing_feature"]


def base_rows(rng: random.Random) -> list[dict]:
    rows = []
    for i in range(N):
        plan = rng.choices(["basic", "pro", "team"], weights=[5, 3, 2])[0]
        tenure = rng.randint(1, 60)
        tickets = min(12, int(rng.expovariate(0.6)))
        spend = round({"basic": 19, "pro": 49, "team": 129}[plan] * rng.uniform(0.8, 1.3), 2)
        logit = -0.6 - 0.04 * tenure + 0.35 * tickets + (0.4 if plan == "basic" else 0.0)
        churned = int(rng.random() < 1 / (1 + math.exp(-logit)))
        day = date(2025, 1, 1) + timedelta(days=rng.randint(0, 364))
        rows.append({"row_id": f"r{i + 1:04d}", "customer_id": f"c{rng.randint(10000, 99999)}{i:03d}",
                     "snapshot_date": day.isoformat(), "plan": plan,
                     "region": rng.choice(["north", "south", "east", "west"]), "tenure_months": tenure,
                     "monthly_spend": f"{spend:.2f}", "support_tickets": tickets, "churned": churned})
    return rows


def write(path: Path, cols: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r[c] for c in cols})


def make(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    clean = sorted(base_rows(rng), key=lambda r: (r["snapshot_date"], r["row_id"]))
    cols = BASE_COLS + ["churned"]
    tr = [r for r in clean if r["snapshot_date"] < CUTOFF.isoformat()]
    te = [r for r in clean if r["snapshot_date"] >= CUTOFF.isoformat()]
    write(out / "clean_train.csv", cols, tr)
    write(out / "clean_test.csv", cols, te)

    leaky = base_rows(rng)
    for r in leaky:
        if r["churned"]:
            r["cancel_reason"] = rng.choice(REASONS)
            r["refund_amount"] = f"{rng.uniform(5, 60):.2f}" if rng.random() < 0.85 else "0.00"
        else:
            r["cancel_reason"] = ""
            r["refund_amount"] = f"{rng.uniform(5, 60):.2f}" if rng.random() < 0.03 else "0.00"
        r["churn_flag"] = "yes" if r["churned"] else "no"
    rng.shuffle(leaky)
    cut = int(N * 0.8)
    tr, te = leaky[:cut], leaky[cut:]
    for k, r in enumerate(rng.sample(tr, 12)):
        copy = dict(r)
        copy["row_id"] = f"dup{k + 1:02d}"
        te.append(copy)
    cols = BASE_COLS + ["cancel_reason", "refund_amount", "churn_flag", "churned"]
    write(out / "leaky_train.csv", cols, tr)
    write(out / "leaky_test.csv", cols, te)
    return [out / n for n in ("clean_train.csv", "clean_test.csv", "leaky_train.csv", "leaky_test.csv")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Regenerate the leakage-audit example CSVs.")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "assets"))
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    for p in make(Path(a.out)):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
