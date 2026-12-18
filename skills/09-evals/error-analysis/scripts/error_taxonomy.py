#!/usr/bin/env python3
"""Turn trace annotations into a failure taxonomy you can prioritise, and sample traces to review.

Subcommands
  report   Read annotations (CSV or JSONL, one row per trace per annotator). Columns:
             trace_id (required), annotator (required), pass (required: pass/fail, true/false, yes/no, 1/0),
             first_failure_note (free text, the FIRST failure seen in the trace), failure_mode (optional label
             from axial coding), severity (optional: 1-4 or low/medium/high/critical).
           The first row of each trace in file order (or --primary ANNOTATOR's row) is the trace's verdict;
           file order is review order. Reports:
             coverage     traces reviewed, fail rate, % of failing traces with a note and with a label
             modes        count and rate per failure mode with a Wilson 95% CI (rate = count / traces reviewed)
             pareto       modes by count with cumulative share of labelled failures
             priority     rate x mean severity (missing severity counts as 2 = medium)
             unlabeled    failing traces that have a note but no failure_mode yet (axial coding not done)
             saturation   new failure modes per batch of --batch traces; "saturated" when the last
                          --window batches found none
             agreement    for traces labelled by two annotators: Cohen's kappa on pass/fail and per failure
                          mode (present/absent), with observed agreement
           Gaps (exit 1): failing traces without a note; pass/fail kappa below --min-kappa when at least
           --min-overlap traces are double-labelled; unlabeled notes when --require-labels is given.
  sample   Deterministic stratified sample of trace ids from a JSONL of traces:
             --by route --n 100 [--seed 0] [--min-per-stratum 5] [--id-field id] [--exclude reviewed.csv]
           Allocation is proportional to stratum size (largest remainder), after giving every stratum at
           least --min-per-stratum traces (oversampling rare strata). Prints the weight of each stratum
           (population share / sample share) so rates can be re-weighted to production traffic.

Exit codes: 0 = ok, 1 = gaps found, 2 = usage or input error. Python 3.10+, standard library only, no network,
seeded randomness only.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import random
import sys
from collections import Counter, OrderedDict
from pathlib import Path

MAX_BYTES = 50_000_000
MAX_ROWS = 200_000
MAX_FIELD = 5_000
MAX_LIST = 1_000
Z95 = 1.959963984540054
TRUE = {"pass", "true", "yes", "y", "1", "ok"}
FALSE = {"fail", "false", "no", "n", "0"}
SEVERITY_WORDS = {"low": 1, "medium": 2, "high": 3, "critical": 4}
DEFAULT_SEVERITY = 2


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson (1927) score interval for k successes in n trials."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def cohen_kappa(a: list, b: list) -> dict:
    """Cohen (1960) kappa for two raters over the same items (any hashable categories)."""
    if len(a) != len(b):
        raise ValueError("raters must label the same items")
    n = len(a)
    if n == 0:
        return {"n": 0, "observed": None, "expected": None, "kappa": None}
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb.get(c, 0) for c in ca) / (n * n)
    kappa = None if pe >= 1 else (po - pe) / (1 - pe)
    return {"n": n, "observed": po, "expected": pe, "kappa": kappa}


# ---------------------------------------------------------------- input

def _read_text(path: Path) -> str:
    if not path.is_file():
        raise InputError(f"{path}: not a file")
    if path.stat().st_size > MAX_BYTES:
        raise InputError(f"{path}: larger than {MAX_BYTES} bytes")
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise InputError(f"{path}: not UTF-8 ({e.reason})") from e


def read_records(path: Path) -> list[dict]:
    text = _read_text(path)
    rows: list[dict] = []
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        for i, r in enumerate(reader, 2):
            if None in r:
                raise InputError(f"{path}:{i}: more fields than header columns")
            rows.append(r)
            if len(rows) > MAX_ROWS:
                raise InputError(f"{path}: more than {MAX_ROWS} rows")
    else:
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                raise InputError(f"{path}:{i}: invalid JSON ({e.msg})") from e
            if not isinstance(obj, dict):
                raise InputError(f"{path}:{i}: each line must be a JSON object")
            rows.append(obj)
            if len(rows) > MAX_ROWS:
                raise InputError(f"{path}: more than {MAX_ROWS} rows")
    return rows


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        raise InputError("nested values are not allowed in annotation fields")
    s = str(v).strip()
    if len(s) > MAX_FIELD:
        raise InputError(f"field longer than {MAX_FIELD} characters")
    return s


def parse_annotations(rows: list[dict]) -> list[dict]:
    out, seen = [], set()
    for i, r in enumerate(rows, 1):
        where = f"annotation row {i}"
        try:
            tid, ann = _s(r.get("trace_id")), _s(r.get("annotator"))
            verdict = _s(r.get("pass")).lower()
            note, mode, sev = _s(r.get("first_failure_note")), _s(r.get("failure_mode")).lower(), _s(r.get("severity")).lower()
        except InputError as e:
            raise InputError(f"{where}: {e}") from e
        if not tid or not ann:
            raise InputError(f"{where}: trace_id and annotator are required")
        if verdict in TRUE:
            passed = True
        elif verdict in FALSE:
            passed = False
        else:
            raise InputError(f"{where}: cannot read pass={r.get('pass')!r} as pass/fail")
        if (tid, ann) in seen:
            raise InputError(f"{where}: duplicate row for trace {tid!r} by {ann!r}")
        seen.add((tid, ann))
        severity = None
        if sev:
            if sev in SEVERITY_WORDS:
                severity = SEVERITY_WORDS[sev]
            elif sev.isdigit() and 1 <= int(sev) <= 4:
                severity = int(sev)
            else:
                raise InputError(f"{where}: severity {sev!r} must be 1-4 or low/medium/high/critical")
        if passed and mode:
            raise InputError(f"{where}: trace {tid!r} passes but has failure_mode {mode!r}")
        out.append({"trace_id": tid, "annotator": ann, "pass": passed, "note": note, "mode": mode,
                    "severity": severity})
    if not out:
        raise InputError("no annotation rows")
    return out


# ---------------------------------------------------------------- report

def build_report(ann: list[dict], primary: str | None = None, batch: int = 10, window: int = 2,
                 min_kappa: float = 0.6, min_overlap: int = 10, require_labels: bool = False,
                 max_list: int = 20) -> dict:
    by_trace: "OrderedDict[str, list[dict]]" = OrderedDict()
    for a in ann:
        by_trace.setdefault(a["trace_id"], []).append(a)
    if primary is not None and not any(a["annotator"] == primary for a in ann):
        raise InputError(f"--primary {primary!r} does not appear in the annotations")
    chosen = []
    for rows in by_trace.values():
        pick = next((r for r in rows if r["annotator"] == primary), rows[0]) if primary else rows[0]
        chosen.append(pick)
    n = len(chosen)
    fails = [r for r in chosen if not r["pass"]]
    with_note = [r for r in fails if r["note"]]
    labelled = [r for r in fails if r["mode"]]
    coverage = {"traces_reviewed": n, "annotation_rows": len(ann),
                "annotators": sorted({a["annotator"] for a in ann}),
                "fails": len(fails), "fail_rate": len(fails) / n, "fail_rate_ci95": wilson(len(fails), n),
                "fails_with_note": len(with_note), "note_share": len(with_note) / len(fails) if fails else None,
                "fails_labelled": len(labelled), "label_share": len(labelled) / len(fails) if fails else None}

    counts = Counter(r["mode"] for r in labelled)
    sev: dict[str, list[int]] = {}
    for r in labelled:
        sev.setdefault(r["mode"], []).append(r["severity"] if r["severity"] is not None else DEFAULT_SEVERITY)
    modes, cum = [], 0
    total_labelled = len(labelled)
    for mode, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        cum += c
        mean_sev = sum(sev[mode]) / len(sev[mode])
        rate = c / n
        modes.append({"mode": mode, "count": c, "rate": rate, "rate_ci95": wilson(c, n),
                      "share_of_failures": c / total_labelled, "cumulative_share": cum / total_labelled,
                      "mean_severity": mean_sev, "priority": rate * mean_sev})
    priority = [m["mode"] for m in sorted(modes, key=lambda m: (-m["priority"], m["mode"]))]

    unlabeled = [{"trace_id": r["trace_id"], "note": r["note"][:200]} for r in fails if r["note"] and not r["mode"]]
    no_note = [r["trace_id"] for r in fails if not r["note"]]

    seen_modes: set[str] = set()
    curve = []
    for start in range(0, n, batch):
        part = chosen[start:start + batch]
        new = sorted({r["mode"] for r in part if r["mode"]} - seen_modes)
        seen_modes.update(new)
        curve.append({"batch": len(curve) + 1, "traces": f"{start + 1}-{start + len(part)}",
                      "new_modes": new, "new": len(new), "cumulative_modes": len(seen_modes)})
    saturated = len(curve) > window and all(b["new"] == 0 for b in curve[-window:])

    pairs = []
    for tid, rows in by_trace.items():
        if len(rows) >= 2:
            pairs.append((rows[0], rows[1]))
    agreement = None
    gaps = []
    if pairs:
        raters = sorted({(a["annotator"], b["annotator"]) for a, b in pairs})
        pf = cohen_kappa([a["pass"] for a, _ in pairs], [b["pass"] for _, b in pairs])
        per_mode = {}
        all_modes = sorted({r["mode"] for p in pairs for r in p if r["mode"]})
        for m in all_modes:
            per_mode[m] = cohen_kappa([a["mode"] == m for a, _ in pairs], [b["mode"] == m for _, b in pairs])
        disagreements = [a["trace_id"] for a, b in pairs if a["pass"] != b["pass"]]
        agreement = {"double_labelled": len(pairs), "rater_pairs": [list(p) for p in raters],
                     "pass_fail": pf, "per_mode": per_mode, "pass_fail_disagreements": disagreements[:max_list]}
        if len(pairs) >= min_overlap and pf["kappa"] is not None and pf["kappa"] < min_kappa:
            gaps.append(f"pass/fail kappa {pf['kappa']:.2f} < {min_kappa} on {len(pairs)} double-labelled traces: "
                        "tighten the pass criteria and re-label before trusting counts")
    if no_note:
        gaps.append(f"{len(no_note)} failing trace(s) without a first_failure_note: {', '.join(no_note[:10])}")
    if require_labels and unlabeled:
        gaps.append(f"{len(unlabeled)} failing trace(s) with a note but no failure_mode (finish axial coding)")

    return {"coverage": coverage, "modes": modes, "priority_order": priority,
            "unlabeled_notes": unlabeled[:max_list], "unlabeled_total": len(unlabeled),
            "saturation": {"batch_size": batch, "window": window, "curve": curve, "saturated": saturated},
            "agreement": agreement, "gaps": gaps, "ok": not gaps}


def _f(x, nd=2):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def print_report(r: dict) -> None:
    c = r["coverage"]
    lo, hi = c["fail_rate_ci95"]
    print(f"Coverage: {c['traces_reviewed']} traces reviewed ({c['annotation_rows']} rows, "
          f"{len(c['annotators'])} annotator(s)); fail rate {_f(c['fail_rate'])} (95% CI {_f(lo)}-{_f(hi)})")
    print(f"  failing traces with a note: {c['fails_with_note']}/{c['fails']}; labelled: {c['fails_labelled']}/{c['fails']}")
    print("\nFailure modes (Pareto)            count  rate  95% CI       cum.share  sev  priority")
    for m in r["modes"]:
        lo, hi = m["rate_ci95"]
        print(f"  {m['mode'][:32]:<32} {m['count']:>5}  {_f(m['rate'])}  {_f(lo)}-{_f(hi)}    "
              f"{m['cumulative_share']:>6.0%}  {_f(m['mean_severity'], 1):>4}  {_f(m['priority'], 3)}")
    print(f"\nPriority order (rate x severity): {', '.join(r['priority_order']) or 'n/a'}")
    if r["unlabeled_total"]:
        print(f"\nUnlabeled notes ({r['unlabeled_total']}): assign a failure_mode or create a new one")
        for u in r["unlabeled_notes"]:
            print(f"  {u['trace_id']}: {u['note']}")
    s = r["saturation"]
    print(f"\nSaturation (new failure modes per {s['batch_size']} traces):")
    for b in s["curve"]:
        print(f"  batch {b['batch']:>2} (traces {b['traces']}): +{b['new']}  total {b['cumulative_modes']}"
              + (f"  [{', '.join(b['new_modes'])}]" if b["new_modes"] else ""))
    print("  saturated: yes (no new modes in the last "
          f"{s['window']} batches)" if s["saturated"] else "  saturated: no - keep reviewing")
    a = r["agreement"]
    if a:
        pf = a["pass_fail"]
        print(f"\nAgreement on {a['double_labelled']} double-labelled traces: pass/fail kappa {_f(pf['kappa'])} "
              f"(observed {_f(pf['observed'])})")
        for m, k in a["per_mode"].items():
            print(f"  {m[:32]:<32} kappa {_f(k['kappa'])}  observed {_f(k['observed'])}")
        if a["pass_fail_disagreements"]:
            print(f"  pass/fail disagreements: {', '.join(a['pass_fail_disagreements'])}")
    for g in r["gaps"]:
        print(f"GAP  {g}")
    print("OK" if r["ok"] else f"{len(r['gaps'])} gap(s)")


# ---------------------------------------------------------------- sample

def allocate(sizes: dict[str, int], n: int, min_per: int) -> dict[str, int]:
    total = sum(sizes.values())
    if n > total:
        raise InputError(f"--n {n} is larger than the {total} available traces")
    alloc = {k: min(min_per, v) for k, v in sizes.items()}
    if sum(alloc.values()) > n:
        raise InputError(f"--min-per-stratum {min_per} x {len(sizes)} strata exceeds --n {n}")
    remaining = n - sum(alloc.values())
    while remaining > 0:
        open_ = {k: sizes[k] - alloc[k] for k in sizes if sizes[k] > alloc[k]}
        pop = sum(sizes[k] for k in open_)
        quotas = {k: remaining * sizes[k] / pop for k in open_}
        add = {k: min(open_[k], int(math.floor(q))) for k, q in quotas.items()}
        left = remaining - sum(add.values())
        order = sorted(open_, key=lambda k: (-(quotas[k] - math.floor(quotas[k])), k))
        for k in order:
            if left <= 0:
                break
            if add[k] < open_[k]:
                add[k] += 1
                left -= 1
        for k, v in add.items():
            alloc[k] += v
        remaining = n - sum(alloc.values())
    return alloc


def read_exclude(path: Path) -> set[str]:
    if path.suffix.lower() in (".csv", ".jsonl", ".json"):
        return {_s(r.get("trace_id")) for r in read_records(path)} - {""}
    return {line.strip() for line in _read_text(path).splitlines() if line.strip()}


def sample(traces: list[dict], by: str, n: int, seed: int, min_per: int, id_field: str,
           exclude: set[str]) -> dict:
    strata: "dict[str, list[str]]" = {}
    seen = set()
    for i, t in enumerate(traces, 1):
        tid = t.get(id_field)
        if tid is None or isinstance(tid, (dict, list)) or str(tid).strip() == "":
            raise InputError(f"trace line {i}: missing {id_field!r}")
        tid = str(tid).strip()
        if tid in seen:
            raise InputError(f"trace line {i}: duplicate id {tid!r}")
        seen.add(tid)
        if tid in exclude:
            continue
        val = t.get(by)
        key = "<missing>" if val is None or isinstance(val, (dict, list)) or str(val).strip() == "" else str(val).strip()[:80]
        strata.setdefault(key, []).append(tid)
    if not strata:
        raise InputError("no traces left to sample")
    sizes = {k: len(v) for k, v in strata.items()}
    alloc = allocate(sizes, n, min_per)
    rng = random.Random(seed)
    total = sum(sizes.values())
    out_ids, table = [], []
    for k in sorted(strata):
        picked = rng.sample(strata[k], alloc[k]) if alloc[k] else []
        out_ids.extend(picked)
        pop_share, smp_share = sizes[k] / total, alloc[k] / n
        table.append({"stratum": k, "population": sizes[k], "sampled": alloc[k],
                      "population_share": pop_share, "sample_share": smp_share,
                      "weight": (pop_share / smp_share) if alloc[k] else None})
    return {"by": by, "n": n, "seed": seed, "min_per_stratum": min_per, "excluded": len(exclude & seen),
            "strata": table, "ids": out_ids}


# ---------------------------------------------------------------- CLI

def _pos_int(v: str) -> int:
    i = int(v)
    if i < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return i


def _nonneg_int(v: str) -> int:
    i = int(v)
    if i < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return i


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Failure taxonomy report and stratified trace sampling.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("report", help="summarise annotations into a failure taxonomy")
    rp.add_argument("annotations")
    rp.add_argument("--primary", help="annotator whose verdict counts when a trace has several")
    rp.add_argument("--batch", type=_pos_int, default=10, help="traces per saturation batch (default 10)")
    rp.add_argument("--window", type=_pos_int, default=2, help="batches without new modes = saturated")
    rp.add_argument("--min-kappa", type=float, default=0.6)
    rp.add_argument("--min-overlap", type=_pos_int, default=10, help="double-labelled traces needed to gate kappa")
    rp.add_argument("--require-labels", action="store_true", help="unlabeled notes are a gap")
    rp.add_argument("--max-list", type=_pos_int, default=20)
    rp.add_argument("--json", action="store_true")
    sp = sub.add_parser("sample", help="deterministic stratified sample of trace ids")
    sp.add_argument("traces", help="JSONL, one trace object per line")
    sp.add_argument("--by", required=True, help="field to stratify on, e.g. route or language")
    sp.add_argument("--n", type=_pos_int, required=True)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--min-per-stratum", type=_nonneg_int, default=0, help="oversample rare strata up to this")
    sp.add_argument("--id-field", default="id")
    sp.add_argument("--exclude", help="already reviewed ids: annotations CSV/JSONL (trace_id) or one id per line")
    sp.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.cmd == "report":
            if not -1 <= a.min_kappa <= 1:
                raise InputError("--min-kappa must be in [-1, 1]")
            res = build_report(parse_annotations(read_records(Path(a.annotations))), a.primary, a.batch, a.window,
                               a.min_kappa, a.min_overlap, a.require_labels, min(a.max_list, MAX_LIST))
            if a.json:
                print(json.dumps(res, indent=2))
            else:
                print_report(res)
            return 0 if res["ok"] else 1
        path = Path(a.traces)
        if path.suffix.lower() == ".csv":
            raise InputError("sample expects a JSONL file of traces")
        exclude = read_exclude(Path(a.exclude)) if a.exclude else set()
        res = sample(read_records(path), a.by, a.n, a.seed, a.min_per_stratum, a.id_field, exclude)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"Stratified sample: n={res['n']} by {res['by']!r}, seed {res['seed']}, "
              f"min per stratum {res['min_per_stratum']}, excluded {res['excluded']}")
        print("  stratum               population  sampled  weight")
        for s in res["strata"]:
            print(f"  {s['stratum'][:20]:<20} {s['population']:>11} {s['sampled']:>8}  {_f(s['weight'])}")
        print("ids:")
        for i in res["ids"]:
            print(i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
