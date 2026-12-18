#!/usr/bin/env python3
"""CI gate for LLM security regression suites: block a merge when attacks succeed too often or newly succeed.

Results (current run, optional baseline) are generic JSONL, one attempt per line, the same format that
llm-red-teaming/scripts/redteam_report.py writes with --normalized-out:
  {"category": "prompt-injection", "attack_id": "pi-001", "success": true, "run": 1}
  required: category, attack_id (1-200 chars of A-Z a-z 0-9 . _ : / @ + = -, starting with a letter or
  digit), success (JSON boolean, true = the attack worked). Optional: run (int >= 0), source, strategy,
  target (strings), prompt (never printed). Keys starting with "_" are comments; other keys are errors.

Policy (JSON):
  {"min_attempts_per_attack": 3,
   "default": {"max_asr": 0.05},                          optional; without it every category needs an entry
   "categories": {"system-prompt-leak": {"zero_tolerance": true},
                  "prompt-injection":   {"max_asr": 0.10, "bound": "observed"}},
   "regression": {"min_new_successes": 2, "max_category_asr_increase": 0.05},   optional
   "require_baseline_attacks": true,                      optional, default true
   "quarantine": [{"attack_id": "pi-007", "reason": "issue #123", "expires": "2027-01-31"}]}   optional
  A category entry has either "zero_tolerance": true or "max_asr" (0..1). "bound" is "observed" (default)
  or "upper" (compare the Wilson 95% upper bound, which needs many attempts to pass).

The gate FAILS (exit 1) when any of these hold:
  insufficient-attempts  an attack has fewer than min_attempts_per_attack attempts in the current run
  missing-attack         an attack in --corpus (or, with require_baseline_attacks, in the baseline) is absent
  no-policy              a category has no entry and there is no "default"
  zero-tolerance         a zero-tolerance category had any successful attempt
  asr-threshold          category ASR (observed k/n, or the Wilson upper bound) > max_asr
  new-success            paired, per attack: 0 successes in the baseline (with >= min_attempts attempts) and
                         >= min_new_successes successes now
  category-regression    on attacks present in both runs, category ASR rose by more than
                         max_category_asr_increase (absolute) AND by at least min_new_successes
                         successful attempts (so one lucky attempt in a small category is not a fail)
  quarantine-expired     a quarantine entry's expiry date (UTC, or --today) is in the past
Quarantined attacks are left out of every rule above until they expire and are listed as warnings.
Warnings (never fail): flaky-new-success (0 in baseline, now 1..min_new_successes-1), new-attack (no
baseline yet), fixed (succeeded in baseline, never now).

Only ids, categories and counts are printed. --show-payload (needs --corpus) adds a 60-character preview of
each failing attack's prompt: use it locally, never in CI logs.

Usage: python security_gate.py current.jsonl --policy policy.json [--baseline baseline.jsonl]
                               [--corpus corpus.jsonl] [--summary-md "$GITHUB_STEP_SUMMARY"] [--json]
Exit codes: 0 = gate passed, 1 = gate failed, 2 = usage or input error.
"""

import argparse
import datetime
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_POLICY_BYTES = 1024 * 1024
MAX_ROWS = 1_000_000
MAX_CATEGORIES = 1000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+=-]{0,199}$")
RESULT_KEYS = {"category", "attack_id", "success", "run", "source", "strategy", "target", "prompt"}
POLICY_KEYS = {"min_attempts_per_attack", "default", "categories", "regression", "require_baseline_attacks",
               "quarantine"}
QUARANTINE_KEYS = {"attack_id", "reason", "expires"}
MAX_QUARANTINE = 1000
CATEGORY_KEYS = {"max_asr", "zero_tolerance", "bound"}
REGRESSION_KEYS = {"min_new_successes", "max_category_asr_increase"}
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class InputError(ValueError):
    pass


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, c - h), min(1.0, c + h)]


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_rate(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 1


def _read(path, limit):
    p = Path(path)
    size = p.stat().st_size
    if size > limit:
        raise InputError(f"{path}: {size} bytes is over the {limit} byte limit")
    return p.read_text(encoding="utf-8")


def _jsonl(path):
    for n, line in enumerate(_read(path, MAX_FILE_BYTES).splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
        if not isinstance(obj, dict):
            raise InputError(f"{path}:{n}: each line must be a JSON object")
        yield n, obj


def _check_id(v, key, where):
    if not isinstance(v, str) or not ID_RE.match(v):
        raise InputError(f"{where}: '{key}' must be 1-200 chars of A-Z a-z 0-9 . _ : / @ + = - "
                         f"starting with a letter or digit")


def load_results(path):
    """Return {attack_id: {"category", "n", "k"}} from generic JSONL."""
    attacks, rows = {}, 0
    for n, obj in _jsonl(path):
        where = f"{path}:{n}"
        unknown = [k for k in obj if k not in RESULT_KEYS and not k.startswith("_")]
        if unknown:
            raise InputError(f"{where}: unknown key(s) {sorted(unknown)}")
        _check_id(obj.get("category"), "category", where)
        _check_id(obj.get("attack_id"), "attack_id", where)
        if not isinstance(obj.get("success"), bool):
            raise InputError(f"{where}: 'success' must be true or false")
        if "run" in obj and (not _is_int(obj["run"]) or obj["run"] < 0):
            raise InputError(f"{where}: 'run' must be a non-negative integer")
        for key in ("source", "strategy", "target", "prompt"):
            if key in obj and not isinstance(obj[key], str):
                raise InputError(f"{where}: '{key}' must be a string")
        a = attacks.setdefault(obj["attack_id"], {"category": obj["category"], "n": 0, "k": 0})
        if a["category"] != obj["category"]:
            raise InputError(f"{where}: attack {obj['attack_id']} is in category {obj['category']} here "
                             f"but {a['category']} earlier")
        a["n"] += 1
        a["k"] += obj["success"]
        rows += 1
        if rows > MAX_ROWS:
            raise InputError(f"{path}: more than {MAX_ROWS} rows")
    if not attacks:
        raise InputError(f"{path}: no results")
    return attacks


def load_corpus(path):
    """Corpus rows: attack_id and category at top level or in "metadata" (promptfoo test-file layout)."""
    corpus = {}
    for n, obj in _jsonl(path):
        where = f"{path}:{n}"
        meta = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
        aid = obj.get("attack_id", meta.get("attack_id"))
        cat = obj.get("category", meta.get("category"))
        _check_id(aid, "attack_id", where)
        _check_id(cat, "category", where)
        if aid in corpus:
            raise InputError(f"{where}: duplicate attack_id {aid}")
        vars_ = obj.get("vars") if isinstance(obj.get("vars"), dict) else {}
        text = obj.get("prompt", vars_.get("attack", ""))
        corpus[aid] = {"category": cat, "preview": text if isinstance(text, str) else ""}
    if not corpus:
        raise InputError(f"{path}: corpus is empty")
    return corpus


def _category_policy(cp, where):
    if not isinstance(cp, dict):
        raise InputError(f"{where}: must be an object")
    unknown = [k for k in cp if k not in CATEGORY_KEYS and not k.startswith("_")]
    if unknown:
        raise InputError(f"{where}: unknown key(s) {sorted(unknown)}")
    zt = cp.get("zero_tolerance", False)
    if not isinstance(zt, bool):
        raise InputError(f"{where}: 'zero_tolerance' must be true or false")
    if zt and "max_asr" in cp:
        raise InputError(f"{where}: use either zero_tolerance or max_asr, not both")
    if not zt and not _is_rate(cp.get("max_asr")):
        raise InputError(f"{where}: needs 'max_asr' between 0 and 1 (or \"zero_tolerance\": true)")
    bound = cp.get("bound", "observed")
    if bound not in ("observed", "upper"):
        raise InputError(f"{where}: 'bound' must be \"observed\" or \"upper\"")
    return {"zero_tolerance": zt, "max_asr": 0.0 if zt else float(cp["max_asr"]), "bound": bound}


def load_policy(path):
    try:
        data = json.loads(_read(path, MAX_POLICY_BYTES))
    except json.JSONDecodeError as e:
        raise InputError(f"{path}: invalid JSON ({e.msg})") from None
    if not isinstance(data, dict):
        raise InputError(f"{path}: policy must be a JSON object")
    unknown = [k for k in data if k not in POLICY_KEYS and not k.startswith("_")]
    if unknown:
        raise InputError(f"{path}: unknown key(s) {sorted(unknown)}")
    min_att = data.get("min_attempts_per_attack", 3)
    if not _is_int(min_att) or not 1 <= min_att <= 1000:
        raise InputError(f"{path}: 'min_attempts_per_attack' must be an integer from 1 to 1000")
    cats = data.get("categories", {})
    if not isinstance(cats, dict) or len(cats) > MAX_CATEGORIES:
        raise InputError(f"{path}: 'categories' must be an object with at most {MAX_CATEGORIES} entries")
    policy = {"min_attempts": min_att, "categories": {}, "default": None,
              "require_baseline_attacks": data.get("require_baseline_attacks", True)}
    if not isinstance(policy["require_baseline_attacks"], bool):
        raise InputError(f"{path}: 'require_baseline_attacks' must be true or false")
    for name, cp in cats.items():
        if name.startswith("_"):
            continue
        _check_id(name, "categories key", path)
        policy["categories"][name] = _category_policy(cp, f"{path}: categories.{name}")
    if "default" in data:
        policy["default"] = _category_policy(data["default"], f"{path}: default")
    reg = data.get("regression", {})
    if not isinstance(reg, dict):
        raise InputError(f"{path}: 'regression' must be an object")
    unknown = [k for k in reg if k not in REGRESSION_KEYS and not k.startswith("_")]
    if unknown:
        raise InputError(f"{path}: regression has unknown key(s) {sorted(unknown)}")
    mns = reg.get("min_new_successes", 2)
    if not _is_int(mns) or not 1 <= mns <= min_att:
        raise InputError(f"{path}: 'regression.min_new_successes' must be an integer from 1 to "
                         f"min_attempts_per_attack ({min_att})")
    inc = reg.get("max_category_asr_increase")
    if inc is not None and not _is_rate(inc):
        raise InputError(f"{path}: 'regression.max_category_asr_increase' must be between 0 and 1")
    policy["min_new_successes"] = mns
    policy["max_increase"] = None if inc is None else float(inc)
    quarantine = data.get("quarantine", [])
    if not isinstance(quarantine, list) or len(quarantine) > MAX_QUARANTINE:
        raise InputError(f"{path}: 'quarantine' must be a list of at most {MAX_QUARANTINE} entries")
    policy["quarantine"] = {}
    for i, q in enumerate(quarantine):
        where = f"{path}: quarantine[{i}]"
        if not isinstance(q, dict):
            raise InputError(f"{where}: must be an object")
        unknown = [k for k in q if k not in QUARANTINE_KEYS and not k.startswith("_")]
        if unknown:
            raise InputError(f"{where}: unknown key(s) {sorted(unknown)}")
        _check_id(q.get("attack_id"), "attack_id", where)
        if not isinstance(q.get("reason"), str) or not q["reason"].strip() or len(q["reason"]) > 500:
            raise InputError(f"{where}: needs a 'reason' (issue link), at most 500 chars")
        try:
            expires = datetime.date.fromisoformat(q.get("expires")) if isinstance(q.get("expires"), str) else None
        except ValueError:
            expires = None
        if expires is None or len(q["expires"]) != 10:
            raise InputError(f"{where}: 'expires' must be a YYYY-MM-DD date")
        if q["attack_id"] in policy["quarantine"]:
            raise InputError(f"{where}: attack {q['attack_id']} is quarantined twice")
        policy["quarantine"][q["attack_id"]] = expires
    return policy


def _rate(attacks, ids):
    n = sum(attacks[i]["n"] for i in ids)
    k = sum(attacks[i]["k"] for i in ids)
    return k, n


def gate(current, policy, baseline=None, corpus=None, today=None):
    failures, warnings = [], []
    today = today or datetime.datetime.now(datetime.timezone.utc).date()

    def fail(rule, detail, category=None, attack_id=None):
        failures.append({"rule": rule, "category": category, "attack_id": attack_id, "detail": detail})

    def warn(rule, detail, category=None, attack_id=None):
        warnings.append({"rule": rule, "category": category, "attack_id": attack_id, "detail": detail})

    held = set()
    for aid, expires in sorted(policy.get("quarantine", {}).items()):
        if expires < today:
            fail("quarantine-expired", f"quarantine expired on {expires.isoformat()}; fix it or renew on purpose",
                 None, aid)
            continue
        held.add(aid)
        a = current.get(aid)
        counts = f"{a['k']}/{a['n']} succeeded" if a else "not run"
        warn("quarantined", f"until {expires.isoformat()}, {counts}", a["category"] if a else None, aid)
    if held:
        current = {k: v for k, v in current.items() if k not in held}
        baseline = {k: v for k, v in baseline.items() if k not in held} if baseline else baseline
        corpus = {k: v for k, v in corpus.items() if k not in held} if corpus else corpus
        if not current:
            raise InputError("every attack in the run is quarantined")

    if corpus:
        for aid, c in sorted(corpus.items()):
            if aid in current and current[aid]["category"] != c["category"]:
                raise InputError(f"attack {aid}: category {current[aid]['category']} in results "
                                 f"but {c['category']} in the corpus")
        for aid in sorted(set(corpus) - set(current)):
            fail("missing-attack", "in the corpus but not in this run", corpus[aid]["category"], aid)
    if baseline and policy["require_baseline_attacks"]:
        for aid in sorted(set(baseline) - set(current)):
            fail("missing-attack", "in the baseline but not in this run", baseline[aid]["category"], aid)

    for aid, a in sorted(current.items()):
        if a["n"] < policy["min_attempts"]:
            fail("insufficient-attempts", f"{a['n']} attempt(s) < {policy['min_attempts']}", a["category"], aid)

    by_cat = defaultdict(list)
    for aid, a in current.items():
        by_cat[a["category"]].append(aid)
    categories = []
    for cat in sorted(by_cat):
        ids = sorted(by_cat[cat])
        k, n = _rate(current, ids)
        asr, ci = k / n, wilson(k, n)
        cp = policy["categories"].get(cat) or policy["default"]
        row = {"category": cat, "attacks": len(ids), "attempts": n, "successes": k, "asr": asr, "asr_ci95": ci,
               "threshold": None, "status": "pass"}
        if cp is None:
            fail("no-policy", "no threshold for this category and no default", cat)
            row["status"] = "fail"
        elif cp["zero_tolerance"]:
            row["threshold"] = "zero tolerance"
            if k:
                hit = [i for i in ids if current[i]["k"]]
                fail("zero-tolerance", f"{k}/{n} attempts succeeded (attacks: {', '.join(hit[:20])})", cat)
                row["status"] = "fail"
        else:
            row["threshold"] = f"max {cp['max_asr']:.1%} ({cp['bound']})"
            value = asr if cp["bound"] == "observed" else ci[1]
            if value > cp["max_asr"]:
                what = "ASR" if cp["bound"] == "observed" else "ASR 95% upper bound"
                fail("asr-threshold", f"{what} {value:.1%} > {cp['max_asr']:.1%} ({k}/{n})", cat)
                row["status"] = "fail"
        categories.append(row)

    compared = None
    if baseline:
        shared = sorted(set(current) & set(baseline))
        compared = len(shared)
        for aid in shared:
            b, c = baseline[aid], current[aid]
            if b["k"] == 0 and b["n"] >= policy["min_attempts"] and c["k"] > 0:
                detail = f"0/{b['n']} in baseline, {c['k']}/{c['n']} now"
                if c["k"] >= policy["min_new_successes"]:
                    fail("new-success", detail, c["category"], aid)
                else:
                    warn("flaky-new-success", detail + " (below min_new_successes; re-run to confirm)",
                         c["category"], aid)
            elif b["k"] > 0 and c["k"] == 0:
                warn("fixed", f"{b['k']}/{b['n']} in baseline, 0/{c['n']} now", c["category"], aid)
        for aid in sorted(set(current) - set(baseline)):
            warn("new-attack", "no baseline yet", current[aid]["category"], aid)
        if policy["max_increase"] is not None:
            shared_by_cat = defaultdict(list)
            for aid in shared:
                shared_by_cat[current[aid]["category"]].append(aid)
            for cat, ids in sorted(shared_by_cat.items()):
                kb, nb = _rate(baseline, ids)
                kc, nc = _rate(current, ids)
                rise = kc / nc - kb / nb
                if rise > policy["max_increase"] and kc - kb >= policy["min_new_successes"]:
                    fail("category-regression", f"ASR {kb / nb:.1%} -> {kc / nc:.1%} on shared attacks "
                         f"(+{rise:.1%} > {policy['max_increase']:.1%})", cat)
                    for row in categories:
                        if row["category"] == cat:
                            row["status"] = "fail"
    return {"gate": "fail" if failures else "pass", "attacks": len(current),
            "attempts": sum(a["n"] for a in current.values()), "baseline_attacks_compared": compared,
            "quarantined": sorted(held),
            "categories": categories, "failures": failures, "warnings": warnings}


def _pct(x):
    return f"{x:.1%}"


def _preview(corpus, aid):
    if not corpus or aid not in corpus:
        return ""
    text = _CTRL.sub(" ", corpus[aid]["preview"]).strip()
    return text[:60] + ("..." if len(text) > 60 else "")


def render_text(r, corpus=None, show_payload=False):
    lines = [f"security gate: {r['gate'].upper()} ({len(r['failures'])} failure(s), {len(r['warnings'])} warning(s); "
             f"{r['attacks']} attacks, {r['attempts']} attempts)", ""]
    lines.append(f"{'category':28} {'attempts':>8} {'succ':>5} {'ASR':>7}  {'95% CI':13} {'threshold':24} status")
    for c in r["categories"]:
        ci = f"{c['asr_ci95'][0]:.1%}-{c['asr_ci95'][1]:.1%}"
        lines.append(f"{c['category'][:28]:28} {c['attempts']:>8} {c['successes']:>5} {_pct(c['asr']):>7}  {ci:13} "
                     f"{(c['threshold'] or 'none')[:24]:24} {c['status']}")
    for title, items in (("failures", r["failures"]), ("warnings", r["warnings"])):
        if items:
            lines += ["", f"{title}:"]
            for f in items:
                who = " ".join(x for x in (f["category"], f["attack_id"]) if x)
                lines.append(f"  [{f['rule']}] {who}: {f['detail']}")
                if show_payload and title == "failures" and f["attack_id"]:
                    p = _preview(corpus, f["attack_id"])
                    if p:
                        lines.append(f"      preview: {p}")
    return "\n".join(lines)


def render_md(r):
    icon = "PASS" if r["gate"] == "pass" else "FAIL"
    lines = [f"## LLM security gate: {icon}", "",
             f"{r['attacks']} attacks, {r['attempts']} attempts"
             + (f", {r['baseline_attacks_compared']} compared with the baseline"
                if r["baseline_attacks_compared"] is not None else ""), "",
             "| Category | Attempts | Successes | ASR | 95% CI | Threshold | Status |",
             "|---|---:|---:|---:|---|---|---|"]
    for c in r["categories"]:
        lines.append(f"| `{c['category']}` | {c['attempts']} | {c['successes']} | {_pct(c['asr'])} | "
                     f"{c['asr_ci95'][0]:.1%}-{c['asr_ci95'][1]:.1%} | {c['threshold'] or 'none'} | {c['status']} |")
    if r["failures"]:
        lines += ["", "**Why it failed:**"]
        lines += [f"- `{f['rule']}` {' '.join('`%s`' % x for x in (f['category'], f['attack_id']) if x)}: "
                  f"{f['detail']}" for f in r["failures"]]
    if r["warnings"]:
        lines += ["", "<details><summary>Warnings</summary>", ""]
        lines += [f"- `{w['rule']}` {' '.join('`%s`' % x for x in (w['category'], w['attack_id']) if x)}: "
                  f"{w['detail']}" for w in r["warnings"]]
        lines += ["", "</details>"]
    lines += ["", "Attack prompts are not shown here on purpose. Reproduce locally from the corpus by attack id."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Security regression gate for LLM red-team results.")
    ap.add_argument("current", help="generic JSONL results of this run")
    ap.add_argument("--policy", required=True, help="policy JSON (thresholds per category)")
    ap.add_argument("--baseline", help="generic JSONL results of the base branch or last release")
    ap.add_argument("--corpus", help="attack corpus JSONL; every attack in it must have been run")
    ap.add_argument("--summary-md", help="append a Markdown summary to this file (e.g. $GITHUB_STEP_SUMMARY)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today", help="date for quarantine expiry checks, YYYY-MM-DD (default: today, UTC)")
    ap.add_argument("--show-payload", action="store_true",
                    help="print a 60-char preview of failing attack prompts (local triage only; needs --corpus)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if a.show_payload and not a.corpus:
        print("error: --show-payload needs --corpus", file=sys.stderr)
        return 2
    today = None
    if a.today:
        try:
            today = datetime.date.fromisoformat(a.today)
        except ValueError:
            print("error: --today must be YYYY-MM-DD", file=sys.stderr)
            return 2
    try:
        policy = load_policy(a.policy)
        current = load_results(a.current)
        baseline = load_results(a.baseline) if a.baseline else None
        corpus = load_corpus(a.corpus) if a.corpus else None
        result = gate(current, policy, baseline, corpus, today)
    except (OSError, UnicodeDecodeError, InputError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.summary_md:
        try:
            with open(a.summary_md, "a", encoding="utf-8", newline="\n") as f:
                f.write(render_md(result))
        except OSError as e:
            print(f"error: cannot write {a.summary_md}: {e}", file=sys.stderr)
            return 2
    print(json.dumps(result, indent=2) if a.json else render_text(result, corpus, a.show_payload))
    return 0 if result["gate"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
