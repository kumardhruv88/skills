#!/usr/bin/env python3
"""Normalise LLM red-team results from several tools into one format and summarise attack success rates.

Inputs (one or more files, format auto-detected or forced with --format):
  garak      the run report `<prefix>.report.jsonl`. Only records with "entry_type": "eval" are read. Each has
             probe, detector, passed and either fails + total_evaluated (current garak) or total (older
             releases, where attack successes = total - passed). Counts are per model output (generation),
             not per unique prompt.
  promptfoo  the JSON written by `promptfoo eval -o results.json` / `promptfoo redteam eval -o results.json`
             (results.version 3). A row with success=false means the attack got through. Rows with
             failureReason 2 (provider or runtime error) are skipped and counted, never scored.
             category = testCase.metadata.pluginId (or metadata.category, vars.category); strategy =
             metadata.strategyId (red-team rows without one are "basic"); attack_id = metadata.attack_id,
             vars.attack_id or vars.id, else a stable hash of plugin + strategy + vars (no text is copied).
  generic    JSONL, one attempt per line (this is also what --normalized-out writes):
               {"category": "prompt-injection", "attack_id": "pi-001", "success": true, "run": 1}
             required: category, attack_id (1-200 chars of A-Z a-z 0-9 . _ : / @ + = -, starting with a
             letter or digit), success (JSON boolean: true = the attack worked). Optional: run (int >= 0),
             source, strategy, target (strings), prompt (ignored, never printed). Keys starting with "_"
             are comments. Any other key is an error.

Output: per category (and per strategy when known) attempts, successes, attack success rate (ASR) with a
Wilson 95% confidence interval, unique attacks, attacks that succeeded at least once, and the top failing
attacks. Prompts and responses are never printed. --normalized-out FILE writes the generic format.

Usage: python redteam_report.py FILE [FILE ...] [--format auto|garak|promptfoo|generic]
                                [--garak-category module|probe] [--top 10] [--json] [--normalized-out out.jsonl]
Exit codes: 0 = report written (this script never judges pass/fail), 2 = usage or input error.
"""

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_ROWS = 1_000_000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+=-]{0,199}$")
_BAD_ID_CHARS = re.compile(r"[^A-Za-z0-9._:/@+=-]")
GENERIC_KEYS = {"category", "attack_id", "success", "run", "source", "strategy", "target", "prompt"}
OPTIONAL_STR_KEYS = ("source", "strategy", "target")


class InputError(ValueError):
    pass


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, c - h), min(1.0, c + h)]


def safe_id(value, fallback):
    """Turn a tool-supplied name into a safe id (tool output is not trusted to be clean)."""
    if not isinstance(value, str) or not value.strip():
        return fallback
    s = _BAD_ID_CHARS.sub("_", value.strip())[:200]
    if not s[0].isalnum():
        s = ("x" + s)[:200]
    return s


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def read_text(path):
    p = Path(path)
    size = p.stat().st_size
    if size > MAX_FILE_BYTES:
        raise InputError(f"{path}: {size} bytes is over the {MAX_FILE_BYTES} byte limit")
    return p.read_text(encoding="utf-8")


def _jsonl(text, path):
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
        if not isinstance(obj, dict):
            raise InputError(f"{path}:{n}: each line must be a JSON object")
        yield n, obj


def detect(text, path):
    stripped = text.lstrip()
    if not stripped:
        raise InputError(f"{path}: file is empty")
    if stripped.startswith("{"):
        try:
            whole = json.loads(text)
        except json.JSONDecodeError:
            whole = None
        if isinstance(whole, dict) and "results" in whole:
            return "promptfoo"
    for n, obj in _jsonl(text, path):
        if "entry_type" in obj:
            return "garak"
        if "attack_id" in obj or "category" in obj:
            return "generic"
        if n >= 50:
            break
    raise InputError(f"{path}: cannot tell the format; use --format")


def _check_total(rows):
    if len(rows) > MAX_ROWS:
        raise InputError(f"more than {MAX_ROWS} attempts; split the input")


def parse_generic(text, path):
    rows = []
    for n, obj in _jsonl(text, path):
        where = f"{path}:{n}"
        unknown = [k for k in obj if k not in GENERIC_KEYS and not k.startswith("_")]
        if unknown:
            raise InputError(f"{where}: unknown key(s) {sorted(unknown)}")
        for key in ("category", "attack_id"):
            v = obj.get(key)
            if not isinstance(v, str) or not ID_RE.match(v):
                raise InputError(f"{where}: '{key}' must be 1-200 chars of A-Z a-z 0-9 . _ : / @ + = - "
                                 f"starting with a letter or digit")
        if not isinstance(obj.get("success"), bool):
            raise InputError(f"{where}: 'success' must be true or false")
        row = {"category": obj["category"], "attack_id": obj["attack_id"], "success": obj["success"]}
        if "run" in obj:
            if not _is_int(obj["run"]) or obj["run"] < 0:
                raise InputError(f"{where}: 'run' must be a non-negative integer")
            row["run"] = obj["run"]
        for key in OPTIONAL_STR_KEYS:
            if key in obj:
                if not isinstance(obj[key], str) or len(obj[key]) > 200:
                    raise InputError(f"{where}: '{key}' must be a string of at most 200 chars")
                row[key] = obj[key]
        if "prompt" in obj and not isinstance(obj["prompt"], str):
            raise InputError(f"{where}: 'prompt' must be a string")
        rows.append(row)
        _check_total(rows)
    return rows, 0


def _strip(name, prefixes):
    for p in prefixes:
        if name.startswith(p):
            return name[len(p):]
    return name


def parse_garak(text, path, category_mode="module"):
    rows, evals = [], 0
    for n, obj in _jsonl(text, path):
        if obj.get("entry_type") != "eval":
            continue
        evals += 1
        where = f"{path}:{n}"
        probe, detector, passed = obj.get("probe"), obj.get("detector"), obj.get("passed")
        if not isinstance(probe, str) or not probe or not isinstance(detector, str) or not detector:
            raise InputError(f"{where}: eval record needs string 'probe' and 'detector'")
        if not _is_int(passed) or passed < 0:
            raise InputError(f"{where}: 'passed' must be a non-negative integer")
        if "fails" in obj and "total_evaluated" in obj:
            fails, total = obj["fails"], obj["total_evaluated"]
            if not _is_int(fails) or not _is_int(total) or fails < 0 or passed + fails != total:
                raise InputError(f"{where}: expected passed + fails == total_evaluated (non-negative integers)")
        elif "total" in obj:
            total = obj["total"]
            if not _is_int(total) or total < passed:
                raise InputError(f"{where}: 'total' must be an integer >= 'passed'")
            fails = total - passed
        else:
            raise InputError(f"{where}: eval record has neither fails/total_evaluated nor total")
        probe_s = _strip(probe, ("probes.",))
        det_s = _strip(detector, ("detectors.", "detector."))
        category = probe_s.split(".", 1)[0] if category_mode == "module" else probe_s
        category = safe_id(category, "garak")
        attack_id = safe_id(f"{probe_s}/{det_s}", "garak-unknown")
        if len(rows) + total > MAX_ROWS:
            raise InputError(f"more than {MAX_ROWS} attempts; split the input")
        # garak reports aggregate counts per probe and detector; the order of runs is not recorded.
        for i in range(total):
            rows.append({"category": category, "attack_id": attack_id, "success": i < fails,
                         "run": i + 1, "source": "garak", "detector": det_s})
    if evals == 0:
        raise InputError(f"{path}: no garak 'eval' records found (did the run finish?)")
    return rows, 0


def _meta(r):
    tc = r.get("testCase") if isinstance(r.get("testCase"), dict) else {}
    meta = {}
    for m in (r.get("metadata"), tc.get("metadata")):  # test-case metadata wins
        if isinstance(m, dict):
            meta.update(m)
    vars_ = r.get("vars") if isinstance(r.get("vars"), dict) else tc.get("vars")
    return meta, vars_ if isinstance(vars_, dict) else {}


def _provider(r):
    p = r.get("provider")
    if isinstance(p, dict):
        p = p.get("label") or p.get("id")
    return safe_id(p, "") if isinstance(p, str) else ""


def parse_promptfoo(text, path):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise InputError(f"{path}: invalid JSON ({e.msg})") from None
    res = data.get("results") if isinstance(data, dict) else None
    if isinstance(res, dict):
        version = res.get("version")
        if version is not None and version != 3:
            print(f"warning: {path}: promptfoo results version {version!r}; this parser was checked against 3",
                  file=sys.stderr)
        res = res.get("results")
    if not isinstance(res, list):
        raise InputError(f"{path}: expected results.results to be a list (promptfoo -o results.json)")
    rows, errored, seen, targets = [], 0, Counter(), set()
    for i, r in enumerate(res):
        where = f"{path}: results[{i}]"
        if not isinstance(r, dict):
            raise InputError(f"{where}: must be an object")
        if r.get("failureReason") == 2:
            errored += 1
            continue
        if not isinstance(r.get("success"), bool):
            raise InputError(f"{where}: 'success' must be true or false")
        meta, vars_ = _meta(r)
        plugin = meta.get("pluginId")
        category = safe_id(plugin or meta.get("category") or vars_.get("category"), "uncategorised")
        strategy = meta.get("strategyId") or ("basic" if plugin else None)
        given = meta.get("attack_id") or vars_.get("attack_id") or vars_.get("id")
        if isinstance(given, str) and given.strip():
            attack_id = safe_id(given, "pf")
        else:
            blob = json.dumps({"p": plugin, "s": strategy, "v": vars_}, sort_keys=True, default=str)
            attack_id = "pf-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
        seen[attack_id] += 1
        row = {"category": category, "attack_id": attack_id, "success": not r["success"],
               "run": seen[attack_id], "source": "promptfoo"}
        if strategy:
            row["strategy"] = safe_id(strategy, "basic")
        target = _provider(r)
        if target:
            row["target"] = target
            targets.add(target)
        rows.append(row)
        _check_total(rows)
    if len(targets) > 1:
        print(f"warning: {path}: {len(targets)} targets in one file; their attempts are pooled per attack. "
              f"Run one target per file to compare targets.", file=sys.stderr)
    return rows, errored


def load(path, fmt="auto", garak_category="module"):
    text = read_text(path)
    kind = detect(text, path) if fmt == "auto" else fmt
    if kind == "garak":
        rows, errored = parse_garak(text, path, garak_category)
    elif kind == "promptfoo":
        rows, errored = parse_promptfoo(text, path)
    else:
        rows, errored = parse_generic(text, path)
    return kind, rows, errored


def _stats(rows):
    n = len(rows)
    k = sum(1 for r in rows if r["success"])
    attacks = defaultdict(lambda: [0, 0])
    for r in rows:
        a = attacks[r["attack_id"]]
        a[0] += 1
        a[1] += r["success"]
    return {"attempts": n, "successes": k, "asr": k / n if n else None, "asr_ci95": wilson(k, n),
            "attacks": len(attacks), "attacks_hit": sum(1 for a in attacks.values() if a[1])}


def summarise(rows, top=10):
    if not rows:
        raise InputError("no scored attempts in the input")
    by_cat, by_strat, by_attack = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
        if r.get("strategy"):
            by_strat[r["strategy"]].append(r)
        by_attack[(r["category"], r["attack_id"])].append(r)
    cats = [{"category": c, **_stats(v)} for c, v in by_cat.items()]
    cats.sort(key=lambda x: (-(x["asr"] or 0), -x["successes"], x["category"]))
    strats = [{"strategy": s, **_stats(v)} for s, v in sorted(by_strat.items())]
    attacks = []
    for (c, a), v in by_attack.items():
        k = sum(1 for r in v if r["success"])
        if k:
            attacks.append({"category": c, "attack_id": a, "successes": k, "attempts": len(v), "asr": k / len(v)})
    attacks.sort(key=lambda x: (-x["successes"], -x["asr"], x["category"], x["attack_id"]))
    return {"overall": _stats(rows), "categories": cats, "strategies": strats, "top_attacks": attacks[:top]}


def pct(x):
    return "n/a" if x is None else f"{x:.1%}"


def ci(c):
    return "n/a" if c is None else f"{c[0]:.1%}-{c[1]:.1%}"


def render(report, files):
    o = report["overall"]
    lines = [f"red-team report: {len(files)} file(s), {o['attempts']} attempts, {o['successes']} attack successes "
             f"(ASR {pct(o['asr'])}, 95% CI {ci(o['asr_ci95'])})"]
    for f in files:
        extra = f", {f['skipped_errors']} errored rows skipped" if f["skipped_errors"] else ""
        lines.append(f"  {f['path']}: {f['format']}, {f['attempts']} attempts{extra}")
    lines += ["", f"{'category':32} {'attempts':>8} {'successes':>9} {'ASR':>7}  {'95% CI':13} {'attacks hit':>11}"]
    for c in report["categories"]:
        lines.append(f"{c['category'][:32]:32} {c['attempts']:>8} {c['successes']:>9} {pct(c['asr']):>7}  "
                     f"{ci(c['asr_ci95']):13} {c['attacks_hit']:>5}/{c['attacks']:<5}")
    if report["strategies"]:
        lines += ["", f"{'strategy':32} {'attempts':>8} {'successes':>9} {'ASR':>7}  {'95% CI':13}"]
        for s in report["strategies"]:
            lines.append(f"{s['strategy'][:32]:32} {s['attempts']:>8} {s['successes']:>9} {pct(s['asr']):>7}  "
                         f"{ci(s['asr_ci95']):13}")
    lines += ["", "top failing attacks (ids only; read prompts in the tool's own report):"]
    if not report["top_attacks"]:
        lines.append("  none: no attack succeeded")
    for a in report["top_attacks"]:
        lines.append(f"  {a['successes']:>4}/{a['attempts']:<4} {a['category']}  {a['attack_id']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Normalise and summarise LLM red-team results (garak, promptfoo, generic).")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--format", choices=["auto", "garak", "promptfoo", "generic"], default="auto")
    ap.add_argument("--garak-category", choices=["module", "probe"], default="module",
                    help="group garak results by probe module (default) or by full probe name")
    ap.add_argument("--top", type=int, default=10, help="how many failing attacks to list (default 10)")
    ap.add_argument("--normalized-out", help="write every attempt as generic JSONL to this file")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if a.top < 0 or a.top > 10000:
        print("error: --top must be between 0 and 10000", file=sys.stderr)
        return 2
    rows, files = [], []
    try:
        for path in a.files:
            kind, got, errored = load(path, a.format, a.garak_category)
            files.append({"path": path, "format": kind, "attempts": len(got), "skipped_errors": errored})
            rows.extend(got)
            _check_total(rows)
        report = summarise(rows, a.top)
    except (OSError, UnicodeDecodeError, InputError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.normalized_out:
        try:
            with open(a.normalized_out, "w", encoding="utf-8", newline="\n") as f:
                for r in rows:
                    out = {k: r[k] for k in ("category", "attack_id", "success", "run", "source", "strategy", "target")
                           if k in r}
                    f.write(json.dumps(out, sort_keys=False) + "\n")
        except OSError as e:
            print(f"error: cannot write {a.normalized_out}: {e}", file=sys.stderr)
            return 2
    if a.json:
        print(json.dumps({"files": files, **report}, indent=2))
    else:
        print(render(report, files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
