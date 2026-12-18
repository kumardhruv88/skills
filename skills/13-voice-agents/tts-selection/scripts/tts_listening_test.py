#!/usr/bin/env python3
"""Run a blinded listening test (MOS) to choose between text-to-speech systems.

plan   Make the clip list for every (system x sentence), with opaque random clip ids, and a shuffled rating
       sheet that hides which system made which clip.
           python tts_listening_test.py plan --systems kokoro,piper --sentences sentences.txt --out test/ [--seed 7]
       Writes test/key.csv (KEEP PRIVATE: clip_id,system,sentence_id,text) and test/sheet.csv
       (clip_id,rating: give this to raters together with the audio files named <clip_id>.wav).
       Generate each clip with the listed system and text, and save it as <clip_id>.wav.

score  Combine the filled-in ratings (CSV with columns rater,clip_id,rating; rating 1-5) with the key.
           python tts_listening_test.py score --key test/key.csv --ratings ratings.csv [--json] [--seed 7]
       Reports MOS per system with a 95% bootstrap confidence interval (resampling sentences), and pairwise
       differences paired by sentence. A difference whose interval includes 0 is NOT a real difference.

Exit codes: 0 ok, 2 bad input. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import secrets
import statistics
import sys
from collections import defaultdict
from pathlib import Path

BOOTSTRAP = 2000


def plan(systems: list[str], sentences: list[str], seed: int | None = None) -> tuple[list[dict], list[dict]]:
    systems = [s.strip() for s in systems if s.strip()]
    if len(systems) < 2 or len(set(systems)) != len(systems):
        raise ValueError("need at least two distinct systems")
    sentences = [s.strip() for s in sentences if s.strip()]
    if len(sentences) < 5:
        raise ValueError("need at least 5 sentences (20+ recommended)")
    rng = random.Random(seed)
    key = []
    used = set()
    for sid, text in enumerate(sentences, 1):
        for system in systems:
            while True:  # opaque ids: no system name, no order information
                cid = secrets.token_hex(4) if seed is None else f"{rng.getrandbits(32):08x}"
                if cid not in used:
                    used.add(cid)
                    break
            key.append({"clip_id": cid, "system": system, "sentence_id": str(sid), "text": text})
    sheet = [{"clip_id": k["clip_id"], "rating": ""} for k in key]
    rng.shuffle(sheet)
    return key, sheet


def _ci(values: list[float], rng: random.Random) -> tuple[float, float]:
    if len(values) < 2:
        return (float("nan"), float("nan"))
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(BOOTSTRAP))
    return (round(means[int(0.025 * BOOTSTRAP)], 3), round(means[int(0.975 * BOOTSTRAP) - 1], 3))


def score(key_rows: list[dict], rating_rows: list[dict], seed: int = 7) -> dict:
    clip = {}
    for r in key_rows:
        if not {"clip_id", "system", "sentence_id"} <= r.keys():
            raise ValueError("key.csv needs clip_id, system, sentence_id columns")
        clip[r["clip_id"]] = (r["system"], r["sentence_id"])
    # per (system, sentence): list of ratings
    cell: dict = defaultdict(list)
    raters = set()
    unknown = 0
    for i, r in enumerate(rating_rows, 2):
        cid = (r.get("clip_id") or "").strip()
        raw = (r.get("rating") or "").strip()
        if not raw:
            continue  # unrated clip
        if cid not in clip:
            unknown += 1
            continue
        try:
            val = float(raw)
        except ValueError:
            raise ValueError(f"ratings line {i}: rating {raw!r} is not a number") from None
        if not 1 <= val <= 5:
            raise ValueError(f"ratings line {i}: rating {val} outside 1-5")
        raters.add((r.get("rater") or "").strip() or "?")
        cell[clip[cid]].append(val)
    if not cell:
        raise ValueError("no usable ratings")
    systems = sorted({s for s, _ in clip.values()})
    rng = random.Random(seed)
    per_system = {}
    sent_means: dict = {}
    for s in systems:
        means = {sid: statistics.fmean(v) for (sys_, sid), v in cell.items() if sys_ == s}
        sent_means[s] = means
        all_r = [x for (sys_, _), v in cell.items() if sys_ == s for x in v]
        per_system[s] = {"mos": round(statistics.fmean(all_r), 3) if all_r else None, "ratings": len(all_r),
                         "sentences": len(means), "ci95": _ci(list(means.values()), rng) if means else None}
    pairs = []
    for i, a in enumerate(systems):
        for b in systems[i + 1:]:
            shared = sorted(set(sent_means[a]) & set(sent_means[b]))
            diffs = [sent_means[a][sid] - sent_means[b][sid] for sid in shared]
            if not diffs:
                continue
            lo, hi = _ci(diffs, rng)
            pairs.append({"a": a, "b": b, "sentences": len(diffs), "mean_diff": round(statistics.fmean(diffs), 3),
                          "ci95": (lo, hi), "significant": bool(len(diffs) >= 2 and (lo > 0 or hi < 0))})
    return {"raters": len(raters), "unknown_clip_ids": unknown, "systems": per_system, "pairs": pairs}


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--systems", required=True, help="comma-separated system names")
    p.add_argument("--sentences", type=Path, required=True, help="text file, one sentence per line")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, help="reproducible ids and order (default: random)")
    s = sub.add_parser("score")
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("--ratings", type=Path, required=True)
    s.add_argument("--seed", type=int, default=7, help="bootstrap seed")
    s.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "plan":
            key, sheet = plan(args.systems.split(","), args.sentences.read_text(encoding="utf-8").splitlines(), args.seed)
            args.out.mkdir(parents=True, exist_ok=True)
            _write_csv(args.out / "key.csv", key)
            _write_csv(args.out / "sheet.csv", sheet)
            print(f"{len(key)} clips: generate each as {args.out}/<clip_id>.wav from key.csv; give raters sheet.csv + audio only")
            return 0
        rep = score(_read_csv(args.key), _read_csv(args.ratings), args.seed)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, indent=2))
        return 0
    print(f"raters: {rep['raters']}" + (f"  (ignored {rep['unknown_clip_ids']} unknown clip ids)" if rep["unknown_clip_ids"] else ""))
    for name, r in sorted(rep["systems"].items(), key=lambda kv: -(kv[1]["mos"] or 0)):
        lo, hi = r["ci95"]
        print(f"  {name:<24} MOS {r['mos']:.2f}  95% CI [{lo:.2f}, {hi:.2f}]  ({r['ratings']} ratings, {r['sentences']} sentences)")
    for pr in rep["pairs"]:
        verdict = "real difference" if pr["significant"] else "no clear difference"
        print(f"  {pr['a']} - {pr['b']}: {pr['mean_diff']:+.2f} [{pr['ci95'][0]:+.2f}, {pr['ci95'][1]:+.2f}] -> {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
