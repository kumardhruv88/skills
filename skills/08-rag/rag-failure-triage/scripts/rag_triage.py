#!/usr/bin/env python3
"""Assign each failing RAG question a primary failure stage, with evidence, so you fix the biggest bucket first.

Inputs (same formats as rag-evaluation's rag_eval.py, plus optional diagnostics)
  --golden    rag-golden-dataset JSONL (id, relevant_doc_ids, reference_contexts, answerable, tags)
  --results   JSONL per question: qid, retrieved (ranked ids the generator saw), answer, citations,
              abstained, judge {faithful, correct}; optional:
                contexts         [str]  text actually given to the model
                context_doc_ids  [id]   documents actually placed in the prompt, in prompt order
                truncated        bool   the context builder cut content to fit the budget
                ranked           [id]   the full first-stage ranking (top-100), if --ranked is not given
                user_principals  [str]  the asking user's id and groups (alias: user_groups)
  --ranked    TREC run (qid Q0 docid rank score tag) with the full top-100 per question
  --corpus    what the index really contains: JSONL with "id" (and "text" to check parsing), or a text
              file with one document id per line
  --acl       JSONL {"id": doc, "acl_principals": [...]} (alias "groups"): who may read each document

Stages, in pipeline order (the primary stage is the first that applies; an ACL leak always wins)
  acl_leak          a retrieved, in-context or cited document the user may not read (or has no ACL entry)
  ingestion         a gold document is not in the index/corpus
  parsing           the reference text is not in the indexed text of the gold documents
  retrieval         a gold document is not in the first-stage top-100 (or, without --ranked, not retrieved)
  ranking           a gold document is in the top-100 but below the cut-off k
  chunking          the gold document was retrieved but the logged context text lacks the evidence
  context_assembly  retrieved but dropped from the prompt, truncated, or only in the middle of a long context
  generation        unfaithful, incorrect despite evidence, refused despite evidence, or answered an
                    unanswerable question
  citation          cites unretrieved or irrelevant documents, or gives no citation

Usage: python rag_triage.py --golden g.jsonl --results r.jsonl [--ranked run.txt] [--corpus index.jsonl]
                            [--acl acl.jsonl] [--k 5] [--json]
Exit codes: 0 = triaged, no ACL leak; 1 = at least one ACL leak; 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

MAX_BYTES = 200 * 1024 * 1024
MAX_ROWS = 1_000_000
MAX_LIST = 10_000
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
STAGES = ("acl_leak", "ingestion", "parsing", "retrieval", "ranking", "chunking", "context_assembly",
          "generation", "citation")
ADVICE = {
    "acl_leak": "Fix now: apply the permission filter inside every retrieval path (see rag-access-control).",
    "ingestion": "Check connectors, sync jobs and failed-ingest logs; re-index the missing documents.",
    "parsing": "Inspect extracted text of these documents (tables, PDFs, scans); change the parser or add OCR.",
    "retrieval": "Improve first-stage recall: hybrid BM25 + dense, better embeddings, query rewriting.",
    "ranking": "Evidence is in the top-100 but below k: add or tune a re-ranker, or raise k.",
    "chunking": "Evidence was split or dropped by chunking: revisit chunk size, overlap and structure-aware splits.",
    "context_assembly": "Raise the context budget, dedupe, put the best evidence first or last, avoid truncation.",
    "generation": "Tighten the prompt (answer only from context, abstain when missing), or change the model.",
    "citation": "Constrain citations to retrieved ids and verify each cited id post-generation.",
}


class InputError(ValueError):
    pass


def _read(path: str) -> str:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise InputError(f"{path}: larger than {MAX_BYTES // (1024 * 1024)} MB")
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"{path}: {e}") from None


def read_jsonl(path: str) -> list[tuple[int, dict]]:
    rows = []
    for n, line in enumerate(_read(path).splitlines(), 1):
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
    return list(dict.fromkeys(_id(x, f"{where} {field}") for x in v))


def _strs(v, where: str, field: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_LIST or not all(isinstance(x, str) for x in v):
        raise InputError(f"{where}: '{field}' must be a list of strings")
    return v


def norm(s: str) -> str:
    return " ".join(WORD.findall(s.casefold()))


def load_golden(path: str) -> dict[str, dict]:
    gold = {}
    for n, row in read_jsonl(path):
        where = f"{path}:{n}"
        gid = _id(row.get("id"), where)
        if gid in gold:
            raise InputError(f"{where}: duplicate id {gid!r}")
        ans = row.get("answerable", True)
        if not isinstance(ans, bool):
            raise InputError(f"{where}: 'answerable' must be true or false")
        gold[gid] = {"answerable": ans, "docs": _ids(row.get("relevant_doc_ids"), where, "relevant_doc_ids"),
                     "contexts": _strs(row.get("reference_contexts"), where, "reference_contexts"),
                     "tags": [str(t) for t in (row.get("tags") or []) if isinstance(t, str)]}
    return gold


def load_results(path: str, gold: dict) -> dict[str, dict]:
    res = {}
    for n, row in read_jsonl(path):
        where = f"{path}:{n}"
        qid = _id(row.get("qid", row.get("id")), where)
        if qid not in gold:
            raise InputError(f"{where}: qid {qid!r} is not in the golden file")
        if qid in res:
            raise InputError(f"{where}: duplicate qid {qid!r}")
        if "retrieved" not in row:
            raise InputError(f"{where}: 'retrieved' is required")
        answer = row.get("answer", "")
        if not isinstance(answer, str):
            raise InputError(f"{where}: 'answer' must be a string")
        judge = row.get("judge") or {}
        if not isinstance(judge, dict) or any(k in judge and not isinstance(judge[k], bool)
                                              for k in ("faithful", "correct")):
            raise InputError(f"{where}: 'judge' must be an object with boolean 'faithful'/'correct'")
        for key in ("abstained", "truncated"):
            if row.get(key) is not None and not isinstance(row[key], bool):
                raise InputError(f"{where}: '{key}' must be true or false")
        abst = row.get("abstained")
        principals = row.get("user_principals", row.get("user_groups"))
        res[qid] = {
            "retrieved": _ids(row.get("retrieved"), where, "retrieved"),
            "citations": _ids(row.get("citations"), where, "citations"),
            "abstained": abst if abst is not None else (bool(REFUSAL.search(answer[:20_000])) or not answer.strip()),
            "judge": judge,
            "contexts": _strs(row.get("contexts"), where, "contexts") if "contexts" in row else None,
            "context_doc_ids": _ids(row.get("context_doc_ids"), where, "context_doc_ids")
            if "context_doc_ids" in row else None,
            "truncated": bool(row.get("truncated")),
            "ranked": _ids(row.get("ranked"), where, "ranked") if "ranked" in row else None,
            "principals": set(_strs(principals, where, "user_principals")) if principals is not None else None,
        }
    return res


def load_ranked(path: str) -> dict[str, list[str]]:
    raw: dict[str, list[tuple[float, int, str]]] = defaultdict(list)
    for n, line in enumerate(_read(path).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 6:
            raise InputError(f"{path}:{n}: expected 'qid Q0 docid rank score tag'")
        qid, _, did, rank, score, _ = parts
        _id(qid, f"{path}:{n}")
        _id(did, f"{path}:{n}")
        try:
            raw[qid].append((-float(score), int(rank), did))
        except ValueError:
            raise InputError(f"{path}:{n}: rank must be an integer and score a number") from None
    if not raw:
        raise InputError(f"{path}: empty run")
    return {q: list(dict.fromkeys(d for _, _, d in sorted(v))) for q, v in raw.items()}


def load_corpus(path: str) -> tuple[set[str], dict[str, str]]:
    text = _read(path)
    first = next((line for line in text.splitlines() if line.strip()), "")
    if not first.lstrip().startswith("{"):
        ids = {_id(line.strip(), f"{path}:{n}") for n, line in enumerate(text.splitlines(), 1) if line.strip()}
        if not ids:
            raise InputError(f"{path}: no document ids")
        return ids, {}
    ids, texts = set(), {}
    for n, row in read_jsonl(path):
        did = _id(row.get("id"), f"{path}:{n}")
        ids.add(did)
        if isinstance(row.get("text"), str):
            texts[did] = norm(row["text"])
    return ids, texts


def load_acl(path: str) -> dict[str, set[str]]:
    acl = {}
    for n, row in read_jsonl(path):
        did = _id(row.get("id", row.get("doc_id")), f"{path}:{n}")
        acl[did] = set(_strs(row.get("acl_principals", row.get("groups")), f"{path}:{n}", "acl_principals"))
    return acl


def triage_one(qid: str, g: dict, r: dict | None, k: int | None, ranked_runs: dict | None,
               corpus: tuple[set[str], dict[str, str]] | None, acl: dict | None) -> list[tuple[str, str]]:
    """Return [(stage, evidence)] in pipeline order; empty means the question passes."""
    f: list[tuple[str, str]] = []
    if r is None:
        return [("generation" if not g["answerable"] else "retrieval", "no result logged for this question")]
    retrieved = r["retrieved"][:k] if k else r["retrieved"]
    in_context = r["context_doc_ids"] if r["context_doc_ids"] is not None else retrieved
    judge = r["judge"]
    # ACL: everything that reached the model or the user
    if acl is not None and r["principals"] is not None:
        for d in dict.fromkeys(retrieved + list(in_context) + r["citations"]):
            allowed = acl.get(d)
            if allowed is None:
                f.append(("acl_leak", f"{d}: no ACL entry (deny by default) but it was returned"))
            elif not allowed & r["principals"]:
                f.append(("acl_leak", f"{d}: allowed {sorted(allowed)}, user has {sorted(r['principals'])}"))
    gold = g["docs"]
    answered = not r["abstained"]
    if g["answerable"]:
        evidence_failed = r["abstained"] or judge.get("correct") is False
        not_retrieved = [d for d in gold if d not in retrieved]
        missing: list[str] = []
        if corpus is not None:
            ids, texts = corpus
            missing = [d for d in gold if d not in ids]
            if missing:
                f.append(("ingestion", f"gold doc(s) not in the index: {missing}"))
            have_text = [d for d in gold if d in texts]
            if g["contexts"] and have_text and not missing and (evidence_failed or not_retrieved):
                blob = " ".join(texts[d] for d in have_text)
                lost = [c for c in g["contexts"] if norm(c) and norm(c) not in blob]
                if lost:
                    f.append(("parsing", f"{len(lost)} reference context(s) absent from indexed text, e.g. "
                                         f"{lost[0][:80]!r}"))
        not_retrieved = [d for d in not_retrieved if d not in missing]  # ingestion already explains those
        if not_retrieved:
            full = (ranked_runs or {}).get(qid) or r["ranked"]
            if full is None:
                f.append(("retrieval", f"gold doc(s) {not_retrieved} not retrieved (give --ranked to separate "
                                       "retrieval from ranking)"))
            else:
                top100 = full[:100]
                deep = [d for d in not_retrieved if d not in top100]
                shallow = [(d, top100.index(d) + 1) for d in not_retrieved if d in top100]
                if deep:
                    f.append(("retrieval", f"gold doc(s) {deep} not in the first-stage top-100"))
                if shallow:
                    pos = ", ".join(f"{d} at rank {p}" for d, p in shallow)
                    f.append(("ranking", f"in top-100 but below k={k or len(retrieved)}: {pos}"))
        hit = [d for d in gold if d in retrieved]
        if hit and r["contexts"] is not None and g["contexts"] and evidence_failed:
            blob = norm(" ".join(r["contexts"]))
            lost = [c for c in g["contexts"] if norm(c) and norm(c) not in blob]
            if lost:
                f.append(("chunking", f"gold doc retrieved but {len(lost)} reference context(s) not in the "
                                      "chunk text given to the model"))
        if hit:
            dropped = [d for d in hit if d not in in_context]
            if dropped:
                f.append(("context_assembly", f"retrieved but not placed in the prompt: {dropped}"))
            elif r["truncated"] and evidence_failed:
                f.append(("context_assembly", "context was truncated to fit the budget"))
            elif evidence_failed and len(in_context) >= 6:
                positions = [in_context.index(d) for d in hit if d in in_context]
                if positions and all(2 <= p < len(in_context) - 2 for p in positions):
                    f.append(("context_assembly", f"evidence only in the middle of a {len(in_context)}-document "
                                                  f"context (positions {[p + 1 for p in positions]}): lost in the middle?"))
        evidence_present = bool(hit) and not any(s in ("chunking", "context_assembly", "parsing") for s, _ in f)
        if answered and judge.get("faithful") is False:
            f.append(("generation", "answer judged unfaithful to the retrieved context"))
        if evidence_present and r["abstained"]:
            f.append(("generation", "abstained although the evidence was in the context"))
        elif evidence_present and judge.get("correct") is False and judge.get("faithful") is not False:
            f.append(("generation", "evidence was in context but the answer was judged incorrect "
                                    "(ignored or misread context)"))
        if answered and gold:
            cs = set(r["citations"])
            if not cs:
                f.append(("citation", "answer has no citations"))
            elif not cs & set(gold):
                f.append(("citation", f"cites {sorted(cs)} but none of the gold docs {gold}"))
    elif answered:
        f.append(("generation", "answered an unanswerable question instead of abstaining"))
    stray = sorted(set(r["citations"]) - set(r["retrieved"]))
    if stray and answered:
        f.append(("citation", f"cites documents that were never retrieved: {stray}"))
    return f


def triage(gold, res, k, ranked_runs, corpus, acl) -> dict:
    rows = []
    for qid, g in gold.items():
        findings = triage_one(qid, g, res.get(qid), k, ranked_runs, corpus, acl)
        if not findings:
            continue
        stages = [s for s, _ in findings]
        primary = "acl_leak" if "acl_leak" in stages else min(stages, key=STAGES.index)
        rows.append({"qid": qid, "tags": g["tags"], "primary": primary,
                     "findings": [{"stage": s, "evidence": e} for s, e in findings]})
    counts = Counter(r["primary"] for r in rows)
    order = sorted(counts, key=lambda s: (s != "acl_leak", -counts[s], STAGES.index(s)))
    return {"questions": len(gold), "failing": len(rows),
            "by_primary_stage": {s: counts[s] for s in order},
            "fix_first": [{"stage": s, "count": counts[s], "advice": ADVICE[s]} for s in order],
            "acl_leaks": sum(1 for r in rows for x in r["findings"] if x["stage"] == "acl_leak"),
            "questions_triaged": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Classify failing RAG questions by pipeline stage.")
    ap.add_argument("--golden", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--ranked", help="TREC run with the first-stage top-100 per question")
    ap.add_argument("--corpus", help="index contents: JSONL with id (+text) or one id per line")
    ap.add_argument("--acl", help="JSONL {id, acl_principals}")
    ap.add_argument("--k", type=int, help="cut-off the generator saw (default: the retrieved list as given)")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.k is not None and not 1 <= a.k <= MAX_LIST:
            raise InputError(f"--k must be between 1 and {MAX_LIST}")
        gold = load_golden(a.golden)
        res = load_results(a.results, gold)
        ranked = load_ranked(a.ranked) if a.ranked else None
        corpus = load_corpus(a.corpus) if a.corpus else None
        acl = load_acl(a.acl) if a.acl else None
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out = triage(gold, res, a.k, ranked, corpus, acl)
    notes = []
    if acl is None and any(r["principals"] is not None for r in res.values()):
        notes.append("results carry user principals but no --acl file was given: ACL leaks were not checked")
    if acl is not None:
        unchecked = sum(1 for r in res.values() if r["principals"] is None)
        if unchecked:
            notes.append(f"{unchecked} result row(s) have no user_principals: ACL not checked for them")
    if ranked is None and not any(r["ranked"] for r in res.values()):
        notes.append("no full ranking given: retrieval and ranking misses are reported together as 'retrieval'")
    out["notes"] = notes
    if a.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"{out['failing']} of {out['questions']} questions failing")
        if out["fix_first"]:
            print("\nFIX FIRST (primary stage counts)")
            for item in out["fix_first"]:
                print(f"  {item['stage']:<17} {item['count']:>4}  {item['advice']}")
            print("\nPER QUESTION")
            for row in out["questions_triaged"]:
                print(f"  {row['qid']:<12} {row['primary']:<17} {row['findings'][0]['evidence']}")
                for x in row["findings"][1:]:
                    print(f"  {'':<12} {'+ ' + x['stage']:<17} {x['evidence']}")
        for n in notes:
            print("note:", n)
        if out["acl_leaks"]:
            print(f"\nACL LEAK: {out['acl_leaks']} finding(s). Treat as a security incident, not a quality bug.")
    return 1 if out["acl_leaks"] else 0


if __name__ == "__main__":
    sys.exit(main())
