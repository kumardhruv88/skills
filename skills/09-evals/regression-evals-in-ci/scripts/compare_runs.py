#!/usr/bin/env python3
"""Regression gate for LLM evals: compare a baseline run with a candidate run case by case.

Inputs: two result files. Supported formats (auto-detected):
  JSONL      one {"id": ..., "pass": true/false, "tags": [...] (optional)} per line
  promptfoo  JSON written by `promptfoo eval --output x.json` (best effort: results.results[*] with
             success and an id from vars.id, testCase.description or the row index; verify on your version)

Paired comparison on shared ids: counts pass->fail (regressions) and fail->pass (fixes) and runs an exact
McNemar test. The gate FAILS when any of these hold:
  * a case tagged "critical" regressed
  * candidate pass rate < --min-pass-rate
  * regressions > fixes AND McNemar p < --alpha (a statistically real drop)
  * pass rate dropped by more than --max-drop (absolute), even if not significant

Usage: python compare_runs.py baseline.jsonl candidate.jsonl [--alpha 0.05] [--max-drop 0.05]
                              [--min-pass-rate 0] [--markdown summary.md] [--json]
Exit codes: 0 = gate passed, 1 = gate failed, 2 = usage/input error.
"""

import argparse
import json
import sys
from math import comb
from pathlib import Path


def _bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in {"true", "pass", "1", "yes"}


def load(path):
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    if stripped.startswith("{") and "\n{" not in stripped.strip():
        data = json.loads(text)
        rows = data.get("results", {})
        rows = rows.get("results", rows) if isinstance(rows, dict) else rows
        if not isinstance(rows, list):
            raise ValueError(f"{path}: unrecognised JSON layout")
        out = {}
        for i, r in enumerate(rows):
            tc = r.get("testCase", {}) or {}
            vars_ = r.get("vars") or tc.get("vars") or {}
            rid = str(vars_.get("id") or tc.get("description") or i)
            tags = vars_.get("tags") or tc.get("metadata", {}).get("tags") or []
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",") if t.strip()]
            prev = out.get(rid)
            ok = _bool(r.get("success", r.get("pass", False)))
            out[rid] = {"pass": ok and (prev["pass"] if prev else True), "tags": list(tags)}  # all providers must pass
        return out
    out = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line)
        if "id" not in r or "pass" not in r:
            raise ValueError(f"{path}:{n}: each row needs 'id' and 'pass'")
        out[str(r["id"])] = {"pass": _bool(r["pass"]), "tags": list(r.get("tags") or [])}
    return out


def mcnemar_exact(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def compare(base, cand, alpha=0.05, max_drop=0.05, min_pass_rate=0.0):
    shared = sorted(set(base) & set(cand))
    if not shared:
        raise ValueError("no case ids in common between baseline and candidate")
    regressions = [i for i in shared if base[i]["pass"] and not cand[i]["pass"]]
    fixes = [i for i in shared if not base[i]["pass"] and cand[i]["pass"]]
    base_rate = sum(base[i]["pass"] for i in shared) / len(shared)
    cand_rate = sum(cand[i]["pass"] for i in shared) / len(shared)
    p = mcnemar_exact(len(regressions), len(fixes))
    critical = [i for i in regressions if "critical" in (cand[i]["tags"] or base[i]["tags"])]
    reasons = []
    if critical:
        reasons.append(f"critical case(s) regressed: {critical}")
    if cand_rate < min_pass_rate:
        reasons.append(f"pass rate {cand_rate:.1%} below minimum {min_pass_rate:.1%}")
    if len(regressions) > len(fixes) and p < alpha:
        reasons.append(f"significant regression: {len(regressions)} pass->fail vs {len(fixes)} fail->pass (McNemar p={p:.4f})")
    if base_rate - cand_rate > max_drop:
        reasons.append(f"pass rate dropped {base_rate - cand_rate:.1%} (> {max_drop:.1%})")
    return {"cases_compared": len(shared), "only_in_baseline": sorted(set(base) - set(cand)),
            "only_in_candidate": sorted(set(cand) - set(base)), "baseline_pass_rate": base_rate,
            "candidate_pass_rate": cand_rate, "regressions": regressions, "fixes": fixes, "mcnemar_p": p,
            "gate": "fail" if reasons else "pass", "reasons": reasons}


def markdown(r):
    icon = "✅" if r["gate"] == "pass" else "❌"
    lines = [f"## {icon} LLM eval regression gate: {r['gate'].upper()}", "",
             "| | Baseline | Candidate |", "|---|---|---|",
             f"| Pass rate | {r['baseline_pass_rate']:.1%} | {r['candidate_pass_rate']:.1%} |", "",
             f"Cases compared: {r['cases_compared']} | pass->fail: **{len(r['regressions'])}** | "
             f"fail->pass: {len(r['fixes'])} | McNemar p = {r['mcnemar_p']:.4f}", ""]
    if r["reasons"]:
        lines += ["**Why it failed:**", *[f"- {x}" for x in r["reasons"]], ""]
    if r["regressions"]:
        lines += ["<details><summary>Regressed cases</summary>", "", *[f"- `{i}`" for i in r["regressions"]],
                  "", "</details>"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Paired regression gate for LLM eval runs.")
    ap.add_argument("baseline")
    ap.add_argument("candidate")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--max-drop", type=float, default=0.05)
    ap.add_argument("--min-pass-rate", type=float, default=0.0)
    ap.add_argument("--markdown", help="write a Markdown summary (e.g. $GITHUB_STEP_SUMMARY)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # legacy Windows consoles can't print the status emoji
    try:
        r = compare(load(a.baseline), load(a.candidate), a.alpha, a.max_drop, a.min_pass_rate)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = markdown(r)
    if a.markdown:
        with open(a.markdown, "a", encoding="utf-8") as f:
            f.write(md)
    print(json.dumps(r, indent=2) if a.json else md)
    return 0 if r["gate"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
