#!/usr/bin/env python3
"""Score a RAG run against a golden set, keeping retrieval and generation apart, and gate on thresholds.

Inputs
  --golden   rag-golden-dataset JSONL: id, input, expected, reference_contexts, relevant_doc_ids,
             answerable (default true), tags.
  --results  one JSON object per question your pipeline answered:
               {"qid": "g01", "retrieved": ["doc-a", "doc-b"], "answer": "...", "citations": ["doc-a"],
                "abstained": false,                      # optional; else a refusal-phrase heuristic is used
                "judge": {"faithful": true, "correct": true},   # optional, from a calibrated judge or humans
                "contexts": ["chunk text", ...]}         # optional; enables text-level context recall
             "retrieved" is the ranked list the generator saw (document ids, best first).

Metrics
  retrieval   (answerable questions with relevant_doc_ids) recall@k, precision@k, hit@k, MRR@k, nDCG@k,
              context precision (rank-aware, average precision over the retrieved list), and text-level
              context recall (share of reference_contexts found verbatim in "contexts", when given).
  generation  faithfulness rate (answered questions with judge.faithful), correctness rate (answerable
              questions; an abstention counts as not correct), citation precision/recall against
              relevant_doc_ids, citations that were never retrieved.
  abstention  abstention rate on unanswerable questions (want high), false abstention rate on answerable
              questions (want low).
  Rates come with 95% Wilson score intervals. A per-question failure table lists what went wrong.

Gates (exit 1 when any fails): --min-recall --min-mrr --min-ndcg --min-faithfulness --min-correctness
  --min-abstention --max-false-abstention --min-citation-precision --min-citation-recall.
  --gate-on lower compares the Wilson bound (lower for minimums, upper for maximums) instead of the point
  estimate, so a small set cannot pass by luck.

Usage: python rag_eval.py --golden golden.jsonl --results results.jsonl [--k 5] [--json] [gates...]
Exit codes: 0 = all gates pass, 1 = a gate failed, 2 = usage/input error. Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist, fmean

MAX_BYTES = 100 * 1024 * 1024
MAX_ROWS = 200_000
MAX_LIST = 10_000
Z95 = NormalDist().inv_cdf(0.975)
ID_RE = re.compile(r"^[^\s]{1,256}$")
WORD = re.compile(r"[^\W_]+")
REFUSAL = re.compile(
    r"\b(?:i\s(?:do\s?n[o']t|cannot|can't)\s(?:know|find|answer|say)|"
    r"(?:not|isn't|is\snot)\s(?:covered|mentioned|stated|found|included|in\sthe\s(?:documents?|context|sources?))|"
    r"no\s(?:information|relevant\s(?:information|documents?))|"
    r"unable\sto\s(?:find|answer|determine)|"
    r"(?:the\s)?(?:documents?|context|sources?)\s(?:do(?:es)?\s?n[o']t|do(?:es)?\snot)\s(?:say|mention|cover|contain))",
    re.IGNORECASE,
)


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- input

def read_jsonl(path: str) -> list[tuple[int, dict]]:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise InputError(f"{path}: larger than {MAX_BYTES // (1024 * 1024)} MB")
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"{path}: {e}") from None
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
        if not isinstance(row, dict):
            raise InputError(f"{path}:{n}: each line must be a JSON object")
        rows.append((n, row))
        if len(rows) > MAX_ROWS:
            raise InputError(f"{path}: more than {MAX_ROWS} rows")
    if not rows:
        raise InputError(f"{path}: no rows")
    return rows


def _id(v, where: str) -> str:
    if isinstance(v, bool) or not isinstance(v, (str, int)) or not ID_RE.match(str(v)):
        raise InputError(f"{where}: ids must be 1-256 non-space characters")
    return str(v)


def _ids(v, where: str, field: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_LIST:
        raise InputError(f"{where}: '{field}' must be a list (at most {MAX_LIST} items)")
    out = [_id(x, f"{where} {field}") for x in v]
    return list(dict.fromkeys(out))


def _strs(v, where: str, field: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_LIST or not all(isinstance(x, str) for x in v):
        raise InputError(f"{where}: '{field}' must be a list of strings")
    return v


def load_golden(path: str) -> dict[str, dict]:
    gold: dict[str, dict] = {}
    for n, row in read_jsonl(path):
        where = f"{path}:{n}"
        gid = _id(row.get("id"), where)
        if gid in gold:
            raise InputError(f"{where}: duplicate id {gid!r}")
        answerable = row.get("answerable", True)
        if not isinstance(answerable, bool):
            raise InputError(f"{where}: 'answerable' must be true or false")
        tags = row.get("tags") or []
        if not isinstance(tags, list):
            raise InputError(f"{where}: 'tags' must be a list")
        gold[gid] = {"answerable": answerable, "docs": _ids(row.get("relevant_doc_ids"), where, "relevant_doc_ids"),
                     "contexts": _strs(row.get("reference_contexts"), where, "reference_contexts"),
                     "tags": [str(t) for t in tags]}
    return gold


def load_results(path: str, gold: dict) -> dict[str, dict]:
    res: dict[str, dict] = {}
    for n, row in read_jsonl(path):
        where = f"{path}:{n}"
        qid = _id(row.get("qid", row.get("id")), where)
        if qid not in gold:
            raise InputError(f"{where}: qid {qid!r} is not in the golden file (wrong file or stale golden set?)")
        if qid in res:
            raise InputError(f"{where}: duplicate qid {qid!r}")
        if "retrieved" not in row:
            raise InputError(f"{where}: 'retrieved' (ranked document ids) is required")
        answer = row.get("answer", "")
        if not isinstance(answer, str):
            raise InputError(f"{where}: 'answer' must be a string")
        judge = row.get("judge") or {}
        if not isinstance(judge, dict) or any(k in judge and not isinstance(judge[k], bool)
                                              for k in ("faithful", "correct")):
            raise InputError(f"{where}: 'judge' must be an object with boolean 'faithful'/'correct'")
        abst = row.get("abstained")
        if abst is not None and not isinstance(abst, bool):
            raise InputError(f"{where}: 'abstained' must be true or false")
        if "answerable" in row and row["answerable"] is not gold[qid]["answerable"]:
            raise InputError(f"{where}: 'answerable' disagrees with the golden file for {qid!r}")
        res[qid] = {
            "retrieved": _ids(row.get("retrieved"), where, "retrieved"),
            "citations": _ids(row.get("citations"), where, "citations"),
            "answer": answer,
            "abstained": abst if abst is not None else bool(REFUSAL.search(answer[:20_000])) or not answer.strip(),
            "abstention_heuristic": abst is None,
            "judge": judge,
            "contexts": _strs(row.get("contexts"), where, "contexts") if "contexts" in row else None,
        }
    return res


# ---------------------------------------------------------------- metrics

def wilson(successes: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def rate(successes: int, n: int) -> dict:
    lo, hi = wilson(successes, n)
    return {"rate": round(successes / n, 4) if n else None, "n": n, "successes": successes,
            "ci95": [round(lo, 4), round(hi, 4)]}


def ndcg(ranked: list[str], rel: set[str], k: int) -> float:
    dcg = sum(1 / math.log2(i + 1) for i, d in enumerate(ranked[:k], 1) if d in rel)
    idcg = sum(1 / math.log2(i + 1) for i in range(1, min(len(rel), k) + 1))
    return dcg / idcg if idcg else 0.0


def average_precision(ranked: list[str], rel: set[str]) -> float:
    hits, total = 0, 0.0
    for i, d in enumerate(ranked, 1):
        if d in rel:
            hits += 1
            total += hits / i
    return total / hits if hits else 0.0


def norm_text(s: str) -> str:
    return " ".join(WORD.findall(s.casefold()))


def evaluate(gold: dict, res: dict, k: int | None) -> dict:
    ret_rows, fails = [], []
    faith = [0, 0]
    corr = [0, 0]
    abst_unans = [0, 0]
    false_abst = [0, 0]
    cite = {"cited": 0, "cited_relevant": 0, "gold": 0, "gold_cited": 0, "not_retrieved": 0, "uncited_answers": 0}
    ctx_recall = []
    heuristic = 0
    for qid, g in gold.items():
        r = res.get(qid)
        issues: list[str] = []
        if r is None:
            fails.append({"qid": qid, "tags": g["tags"], "issues": ["no result for this question"]})
            if g["answerable"]:
                corr[1] += 1  # a missing answer is not a correct answer
            else:
                abst_unans[1] += 1
            continue
        heuristic += r["abstention_heuristic"]
        ranked = r["retrieved"][:k] if k else r["retrieved"]
        kk = k or max(len(ranked), 1)
        rel = set(g["docs"])
        judge = r["judge"]
        if not g["answerable"]:
            abst_unans[1] += 1
            if r["abstained"]:
                abst_unans[0] += 1
            else:
                issues.append("answered an unanswerable question (no abstention)")
            if r["citations"] and not r["abstained"]:
                issues.append("cited documents for an unanswerable question")
        else:
            false_abst[1] += 1
            false_abst[0] += r["abstained"]
            if r["abstained"]:
                issues.append("abstained on an answerable question")
            if rel:
                hit_docs = rel & set(ranked)
                m = {"qid": qid, "recall": len(hit_docs) / len(rel), "precision": len(hit_docs) / kk,
                     "hit": bool(hit_docs), "mrr": next((1 / i for i, d in enumerate(ranked, 1) if d in rel), 0.0),
                     "ndcg": ndcg(ranked, rel, kk), "ap": average_precision(ranked, rel)}
                ret_rows.append(m)
                if not hit_docs:
                    issues.append("no relevant document retrieved")
                elif m["recall"] < 1:
                    issues.append(f"partial recall: missing {sorted(rel - hit_docs)}")
            if r["contexts"] is not None and g["contexts"]:
                blob = norm_text(" ".join(r["contexts"]))
                found = sum(1 for c in g["contexts"] if norm_text(c) and norm_text(c) in blob)
                ctx_recall.append(found / len(g["contexts"]))
                if found < len(g["contexts"]):
                    issues.append(f"{len(g['contexts']) - found} reference context(s) not in the retrieved text")
            correct = False if r["abstained"] else judge.get("correct")
            if correct is not None:
                corr[1] += 1
                corr[0] += correct
                if not correct and not r["abstained"]:
                    issues.append("judged incorrect")
            if not r["abstained"] and rel:
                cs = set(r["citations"])
                cite["cited"] += len(cs)
                cite["cited_relevant"] += len(cs & rel)
                cite["gold"] += len(rel)
                cite["gold_cited"] += len(cs & rel)
                if not cs:
                    cite["uncited_answers"] += 1
                    issues.append("answer has no citations")
                elif not cs & rel:
                    issues.append("citations miss every relevant document")
        if not r["abstained"]:
            if "faithful" in judge:
                faith[1] += 1
                faith[0] += judge["faithful"]
                if not judge["faithful"]:
                    issues.append("judged unfaithful to the retrieved context")
            stray = sorted(set(r["citations"]) - set(r["retrieved"]))
            if stray:
                cite["not_retrieved"] += len(stray)
                issues.append(f"cites documents that were not retrieved: {stray}")
        if issues:
            fails.append({"qid": qid, "tags": g["tags"], "issues": issues})

    def mean(key):
        return round(fmean(m[key] for m in ret_rows), 4) if ret_rows else None

    label = f"@{k}" if k else ""
    retrieval = {"questions": len(ret_rows), "k": k or "as retrieved",
                 f"recall{label}": mean("recall"), f"precision{label}": mean("precision"),
                 f"mrr{label}": mean("mrr"), f"ndcg{label}": mean("ndcg"), "context_precision": mean("ap"),
                 f"hit{label}": rate(sum(m["hit"] for m in ret_rows), len(ret_rows)),
                 "context_recall_text": round(fmean(ctx_recall), 4) if ctx_recall else None}
    generation = {
        "faithfulness": rate(*faith), "correctness": rate(*corr),
        "citation_precision": round(cite["cited_relevant"] / cite["cited"], 4) if cite["cited"] else None,
        "citation_recall": round(cite["gold_cited"] / cite["gold"], 4) if cite["gold"] else None,
        "citations_not_retrieved": cite["not_retrieved"], "answers_without_citations": cite["uncited_answers"],
    }
    abstention = {"abstention_on_unanswerable": rate(*abst_unans), "false_abstention": rate(*false_abst),
                  "heuristic_abstention_rows": heuristic}
    return {"questions": len(gold), "results": len(res), "missing_results": sorted(set(gold) - set(res)),
            "retrieval": retrieval, "generation": generation, "abstention": abstention,
            "failures": fails, "_label": label}


def gates(r: dict, a) -> list[str]:
    out = []
    lab = r["_label"]
    ret = r["retrieval"]

    def check_mean(name, value, thr):
        if thr is None:
            return
        if value is None:
            out.append(f"{name}: no data to evaluate (threshold {thr})")
        elif value < thr:
            out.append(f"{name} {value:.3f} < {thr}")

    def check_rate(name, rt, thr, upper=False):
        if thr is None:
            return
        if not rt["n"]:
            out.append(f"{name}: no data to evaluate (threshold {thr})")
            return
        value = rt["rate"] if a.gate_on == "point" else rt["ci95"][1 if upper else 0]
        if (value > thr) if upper else (value < thr):
            out.append(f"{name} {value:.3f} {'>' if upper else '<'} {thr} ({a.gate_on}, n={rt['n']})")

    check_mean(f"recall{lab}", ret[f"recall{lab}"], a.min_recall)
    check_mean(f"mrr{lab}", ret[f"mrr{lab}"], a.min_mrr)
    check_mean(f"ndcg{lab}", ret[f"ndcg{lab}"], a.min_ndcg)
    check_rate("faithfulness", r["generation"]["faithfulness"], a.min_faithfulness)
    check_rate("correctness", r["generation"]["correctness"], a.min_correctness)
    check_rate("abstention_on_unanswerable", r["abstention"]["abstention_on_unanswerable"], a.min_abstention)
    check_rate("false_abstention", r["abstention"]["false_abstention"], a.max_false_abstention, upper=True)
    check_mean("citation_precision", r["generation"]["citation_precision"], a.min_citation_precision)
    check_mean("citation_recall", r["generation"]["citation_recall"], a.min_citation_recall)
    return out


def _fmt_rate(rt: dict) -> str:
    if not rt["n"]:
        return "n/a (n=0)"
    return f"{rt['rate']:.3f}  [{rt['ci95'][0]:.2f}, {rt['ci95'][1]:.2f}]  ({rt['successes']}/{rt['n']})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RAG evaluation: retrieval vs generation metrics with gates.")
    ap.add_argument("--golden", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--k", type=int, help="truncate 'retrieved' to the top k (default: the list as given)")
    for name in ("min-recall", "min-mrr", "min-ndcg", "min-faithfulness", "min-correctness", "min-abstention",
                 "max-false-abstention", "min-citation-precision", "min-citation-recall"):
        ap.add_argument(f"--{name}", type=float)
    ap.add_argument("--gate-on", choices=("point", "lower"), default="point",
                    help="compare rates by point estimate or by the conservative Wilson bound")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.k is not None and not 1 <= a.k <= MAX_LIST:
            raise InputError(f"--k must be between 1 and {MAX_LIST}")
        for key, v in vars(a).items():
            if key.startswith(("min_", "max_")) and v is not None and not 0 <= v <= 1:
                raise InputError(f"--{key.replace('_', '-')} must be between 0 and 1")
        gold = load_golden(a.golden)
        res = load_results(a.results, gold)
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    r = evaluate(gold, res, a.k)
    failed = gates(r, a)
    r.pop("_label")
    r["gate_failures"] = failed
    if a.json:
        print(json.dumps(r, indent=2))
        return 1 if failed else 0
    ret, gen, ab = r["retrieval"], r["generation"], r["abstention"]
    print(f"{r['questions']} golden questions, {r['results']} results"
          + (f", {len(r['missing_results'])} missing (counted as failures)" if r["missing_results"] else ""))
    print(f"\nRETRIEVAL ({ret['questions']} answerable questions with gold doc ids, k = {ret['k']})")
    for key, v in ret.items():
        if key in ("questions", "k"):
            continue
        print(f"  {key:<22}", _fmt_rate(v) if isinstance(v, dict) else ("n/a" if v is None else f"{v:.3f}"))
    print("\nGENERATION")
    print(f"  {'faithfulness':<22}", _fmt_rate(gen["faithfulness"]))
    print(f"  {'correctness':<22}", _fmt_rate(gen["correctness"]))
    for key in ("citation_precision", "citation_recall"):
        print(f"  {key:<22}", "n/a" if gen[key] is None else f"{gen[key]:.3f}")
    print(f"  {'cited, not retrieved':<22} {gen['citations_not_retrieved']}")
    print("\nABSTENTION")
    print(f"  {'on unanswerable':<22}", _fmt_rate(ab["abstention_on_unanswerable"]))
    print(f"  {'false (answerable)':<22}", _fmt_rate(ab["false_abstention"]))
    if ab["heuristic_abstention_rows"]:
        print(f"  note: {ab['heuristic_abstention_rows']} row(s) had no 'abstained' field; a refusal-phrase "
              "heuristic was used. Log the pipeline's own abstain decision instead.")
    if r["failures"]:
        print(f"\nFAILURES ({len(r['failures'])})")
        for f in r["failures"]:
            print(f"  {f['qid']:<12} {', '.join(f['tags'][:3]) or '-':<24} {'; '.join(f['issues'])}")
    for msg in failed:
        print("GATE FAIL", msg)
    if not failed:
        print("\nall gates passed" if any(v is not None for k, v in vars(a).items() if k.startswith(("min_", "max_")))
              else "\nno gates set")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
