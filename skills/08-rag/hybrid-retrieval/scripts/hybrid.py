#!/usr/bin/env python3
"""Reference BM25, rank fusion and retrieval evaluation over TREC-format runs, so you can compare
keyword, dense and hybrid retrieval on your own labelled queries before changing a production engine.

Subcommands
  bm25   index a JSONL corpus ({"id", "text"[, "title"]} per line) and write a TREC run for a queries
         file (JSONL with "id"+"input" as in rag-golden-dataset, or "qid"+"query").
           python hybrid.py bm25 corpus.jsonl queries.jsonl --out bm25.run [--k1 1.2 --b 0.75]
                  [--stopwords english] [--depth 100] [--tag bm25]
         Okapi BM25 (Robertson & Zaragoza 2009) with the non-negative Lucene IDF
         ln(1 + (N - n + 0.5) / (n + 0.5)) and term weight f*(k1+1) / (f + k1*(1 - b + b*dl/avgdl)),
         summed over the distinct query terms. Tokeniser: Unicode casefold, runs of letters/digits
         (no stemming, no CJK word segmentation).
  fuse   fuse two or more runs into one.
           python hybrid.py fuse bm25.run dense.run --method rrf [--rrf-k 60] --out fused.run
           python hybrid.py fuse bm25.run dense.run --method minmax --weights 0.3,0.7
         rrf:     score = sum 1 / (k + rank) (Cormack, Clarke & Buettcher, SIGIR 2009; k = 60).
         minmax:  per query and run, (s - min) / (max - min), then a weighted sum.
         zscore:  per query and run, (s - mean) / sd, then a weighted sum.
         A document missing from a run gets 0 (rrf), 0 (minmax) or that run's lowest z (zscore).
  eval   score runs against relevance judgements.
           python hybrid.py eval bm25.run dense.run fused.run --qrels qrels.txt [--k 5,10]
           python hybrid.py eval fused.run --golden rag-golden.jsonl
         recall@k, MRR@10, nDCG@10 (linear gain, log2 discount) averaged over every judged query
         (a query missing from a run scores 0, unlike trec_eval's default).

Formats
  run    qid Q0 docid rank score tag   (whitespace separated; ordered by score desc, then rank)
  qrels  qid 0 docid rel               (rel > 0 is relevant; graded relevance allowed)

Exit codes: 0 = done, 1 = eval --min-* gate failed, 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

MAX_BYTES = 200 * 1024 * 1024
MAX_DOCS = 1_000_000
MAX_QUERIES = 100_000
MAX_DEPTH = 10_000
MAX_TOKEN_LEN = 64
TOKEN = re.compile(r"[^\W_]+")
ID_RE = re.compile(r"^[^\s]{1,256}$")
STOPWORDS = {
    "english": frozenset(
        "a an and are as at be but by for from has have how i if in into is it its me my of on or our so "
        "that the their them then there these they this to was we were what when where which who why will "
        "with you your do does did can could should would".split()
    ),
}


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- input

def _read_text(path: str) -> str:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    if size > MAX_BYTES:
        raise InputError(f"{path}: larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"{path}: {e}") from None


def _check_id(value, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise InputError(f"{where}: id must be a string or integer")
    s = str(value)
    if not ID_RE.match(s):
        raise InputError(f"{where}: id {s[:40]!r} must be 1-256 non-space characters")
    return s


def read_jsonl(path: str, limit: int) -> list[tuple[int, dict]]:
    rows = []
    for n, line in enumerate(_read_text(path).splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise InputError(f"{path}:{n}: invalid JSON ({e.msg})") from None
        if not isinstance(row, dict):
            raise InputError(f"{path}:{n}: each line must be a JSON object")
        rows.append((n, row))
        if len(rows) > limit:
            raise InputError(f"{path}: more than {limit} rows")
    if not rows:
        raise InputError(f"{path}: no rows")
    return rows


def load_corpus(path: str) -> dict[str, str]:
    docs: dict[str, str] = {}
    for n, row in read_jsonl(path, MAX_DOCS):
        did = _check_id(row.get("id"), f"{path}:{n}")
        text = row.get("text")
        if not isinstance(text, str):
            raise InputError(f"{path}:{n}: 'text' must be a string")
        title = row.get("title")
        if title is not None and not isinstance(title, str):
            raise InputError(f"{path}:{n}: 'title' must be a string")
        if did in docs:
            raise InputError(f"{path}:{n}: duplicate document id {did!r}")
        docs[did] = f"{title}\n{text}" if title else text
    return docs


def load_queries(path: str) -> dict[str, str]:
    queries: dict[str, str] = {}
    for n, row in read_jsonl(path, MAX_QUERIES):
        qid = row.get("qid", row.get("id"))
        text = row.get("query", row.get("input"))
        qid = _check_id(qid, f"{path}:{n}")
        if not isinstance(text, str) or not text.strip():
            raise InputError(f"{path}:{n}: needs a non-empty 'input' (or 'query') string")
        if qid in queries:
            raise InputError(f"{path}:{n}: duplicate query id {qid!r}")
        queries[qid] = text
    return queries


def load_run(path: str) -> dict[str, list[tuple[str, float]]]:
    """Return {qid: [(docid, score), ...]} ordered best first."""
    raw: dict[str, list[tuple[float, int, str]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    count = 0
    for n, line in enumerate(_read_text(path).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 6:
            raise InputError(f"{path}:{n}: expected 'qid Q0 docid rank score tag' (6 fields), got {len(parts)}")
        qid, _, did, rank, score, _tag = parts
        _check_id(qid, f"{path}:{n}")
        _check_id(did, f"{path}:{n}")
        try:
            r, s = int(rank), float(score)
        except ValueError:
            raise InputError(f"{path}:{n}: rank must be an integer and score a number") from None
        if r < 0 or not math.isfinite(s):
            raise InputError(f"{path}:{n}: rank must be >= 0 and score finite")
        if (qid, did) in seen:
            raise InputError(f"{path}:{n}: document {did!r} appears twice for query {qid!r}")
        seen.add((qid, did))
        raw[qid].append((s, r, did))
        count += 1
        if count > MAX_QUERIES * 100:
            raise InputError(f"{path}: too many lines")
    if not raw:
        raise InputError(f"{path}: empty run")
    return {q: [(d, s) for s, r, d in sorted(v, key=lambda x: (-x[0], x[1], x[2]))] for q, v in raw.items()}


def load_qrels(path: str) -> dict[str, dict[str, int]]:
    qrels: dict[str, dict[str, int]] = defaultdict(dict)
    for n, line in enumerate(_read_text(path).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 4:
            raise InputError(f"{path}:{n}: expected 'qid 0 docid rel' (4 fields)")
        qid, _, did, rel = parts
        _check_id(qid, f"{path}:{n}")
        _check_id(did, f"{path}:{n}")
        try:
            qrels[qid][did] = int(rel)
        except ValueError:
            raise InputError(f"{path}:{n}: rel must be an integer") from None
    return _judged(qrels, path)


def qrels_from_golden(path: str) -> dict[str, dict[str, int]]:
    qrels: dict[str, dict[str, int]] = {}
    for n, row in read_jsonl(path, MAX_QUERIES):
        qid = _check_id(row.get("id"), f"{path}:{n}")
        if row.get("answerable", True) is False:
            continue
        docs = row.get("relevant_doc_ids") or []
        if not isinstance(docs, list):
            raise InputError(f"{path}:{n}: relevant_doc_ids must be a list")
        qrels[qid] = {_check_id(d, f"{path}:{n}"): 1 for d in docs}
    return _judged(qrels, path)


def _judged(qrels, path):
    out = {q: d for q, d in qrels.items() if any(v > 0 for v in d.values())}
    if not out:
        raise InputError(f"{path}: no query has a relevant document")
    return out


# ---------------------------------------------------------------- BM25

def tokenize(text: str, stop: frozenset = frozenset()) -> list[str]:
    return [t for t in TOKEN.findall(text.casefold()) if len(t) <= MAX_TOKEN_LEN and t not in stop]


class BM25:
    def __init__(self, docs: dict[str, str], k1: float = 1.2, b: float = 0.75, stop: frozenset = frozenset()):
        if k1 < 0 or not 0 <= b <= 1:
            raise InputError("--k1 must be >= 0 and --b between 0 and 1")
        self.k1, self.b, self.stop = k1, b, stop
        self.tf: dict[str, Counter] = {}
        self.dl: dict[str, int] = {}
        self.df: Counter = Counter()
        self.postings: dict[str, list[str]] = defaultdict(list)
        for did, text in docs.items():
            c = Counter(tokenize(text, stop))
            self.tf[did], self.dl[did] = c, sum(c.values())
            for t in c:
                self.df[t] += 1
                self.postings[t].append(did)
        self.n = len(docs)
        self.avgdl = (sum(self.dl.values()) / self.n) if self.n else 0.0

    def idf(self, term: str) -> float:
        n = self.df.get(term, 0)
        return math.log(1 + (self.n - n + 0.5) / (n + 0.5))

    def score(self, query: str, did: str) -> float:
        return sum(self._term(t, did) for t in dict.fromkeys(tokenize(query, self.stop)))

    def _term(self, t: str, did: str) -> float:
        f = self.tf[did].get(t, 0)
        if not f:
            return 0.0
        norm = 1 - self.b + self.b * (self.dl[did] / self.avgdl if self.avgdl else 0)
        return self.idf(t) * f * (self.k1 + 1) / (f + self.k1 * norm)

    def search(self, query: str, depth: int) -> list[tuple[str, float]]:
        terms = list(dict.fromkeys(tokenize(query, self.stop)))
        cands = {d for t in terms for d in self.postings.get(t, ())}
        scored = [(d, sum(self._term(t, d) for t in terms)) for d in cands]
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:depth]


# ---------------------------------------------------------------- fusion

def fuse(runs: list[dict], method: str = "rrf", weights: list[float] | None = None, rrf_k: float = 60.0,
         depth: int = 100) -> dict[str, list[tuple[str, float]]]:
    if len(runs) < 2:
        raise InputError("fuse needs at least two runs")
    weights = weights or [1.0] * len(runs)
    if len(weights) != len(runs) or any(w < 0 or not math.isfinite(w) for w in weights) or sum(weights) == 0:
        raise InputError("--weights needs one non-negative number per run, not all zero")
    if rrf_k < 0:
        raise InputError("--rrf-k must be >= 0")
    out = {}
    if method not in ("rrf", "minmax", "zscore"):
        raise InputError(f"unknown method {method!r}")
    for qid in sorted(set().union(*runs)):
        pool = {d for run in runs for d, _ in run.get(qid, [])}
        total: dict[str, float] = dict.fromkeys(pool, 0.0)
        for run, w in zip(runs, weights):
            ranked = run.get(qid, [])
            if not ranked:
                continue  # the run has no answer for this query: it neither helps nor hurts any document
            if method == "rrf":
                for i, (d, _) in enumerate(ranked, 1):
                    total[d] += w / (rrf_k + i)
                continue
            scores = [s for _, s in ranked]
            if method == "minmax":
                lo, hi = min(scores), max(scores)
                norm = {d: ((s - lo) / (hi - lo) if hi > lo else 1.0) for d, s in ranked}
                floor = 0.0
            else:
                mu, sd = statistics.fmean(scores), statistics.pstdev(scores)
                norm = {d: ((s - mu) / sd if sd > 0 else 0.0) for d, s in ranked}
                floor = min(norm.values())
            for d in pool:
                total[d] += w * norm.get(d, floor)
        ordered = sorted(total.items(), key=lambda x: (-x[1], x[0]))[:depth]
        out[qid] = ordered
    return out


def format_run(run: dict, tag: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", tag):
        raise InputError("--tag must be 1-64 letters, digits, '.', '_' or '-'")
    lines = []
    for qid in sorted(run):
        for i, (d, s) in enumerate(run[qid], 1):
            lines.append(f"{qid} Q0 {d} {i} {s:.6f} {tag}")
    return "\n".join(lines) + ("\n" if lines else "")


# ---------------------------------------------------------------- metrics

def recall_at(ranked: list[str], rel: dict[str, int], k: int) -> float:
    relevant = {d for d, r in rel.items() if r > 0}
    return len(relevant & set(ranked[:k])) / len(relevant) if relevant else 0.0


def mrr_at(ranked: list[str], rel: dict[str, int], k: int = 10) -> float:
    for i, d in enumerate(ranked[:k], 1):
        if rel.get(d, 0) > 0:
            return 1.0 / i
    return 0.0


def ndcg_at(ranked: list[str], rel: dict[str, int], k: int = 10) -> float:
    dcg = sum(max(rel.get(d, 0), 0) / math.log2(i + 1) for i, d in enumerate(ranked[:k], 1))
    ideal = sorted((r for r in rel.values() if r > 0), reverse=True)[:k]
    idcg = sum(r / math.log2(i + 1) for i, r in enumerate(ideal, 1))
    return dcg / idcg if idcg else 0.0


def evaluate(run: dict, qrels: dict, ks: list[int]) -> dict:
    per_q = {}
    for qid, rel in qrels.items():
        ranked = [d for d, _ in run.get(qid, [])]
        m = {f"recall@{k}": recall_at(ranked, rel, k) for k in ks}
        m["mrr@10"] = mrr_at(ranked, rel, 10)
        m["ndcg@10"] = ndcg_at(ranked, rel, 10)
        per_q[qid] = m
    keys = list(next(iter(per_q.values())))
    mean = {k: round(statistics.fmean(v[k] for v in per_q.values()), 4) for k in keys}
    return {"queries": len(per_q), "missing_queries": sorted(set(qrels) - set(run)),
            "mean": mean, "per_query": {q: {k: round(v, 4) for k, v in m.items()} for q, m in per_q.items()}}


# ---------------------------------------------------------------- CLI

def _ks(text: str) -> list[int]:
    try:
        ks = [int(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise InputError("--k must be comma-separated integers, e.g. 5,10") from None
    if not ks or any(k < 1 or k > MAX_DEPTH for k in ks):
        raise InputError(f"--k values must be between 1 and {MAX_DEPTH}")
    return sorted(set(ks))


def _write(text: str, out: str | None) -> None:
    if out:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Reference BM25, rank fusion (RRF/min-max/z-score) and retrieval eval.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bm25", help="index a JSONL corpus and write a TREC run for a queries file")
    b.add_argument("corpus")
    b.add_argument("queries")
    b.add_argument("--k1", type=float, default=1.2)
    b.add_argument("--b", type=float, default=0.75)
    b.add_argument("--stopwords", choices=sorted(STOPWORDS), help="drop a built-in stopword list")
    b.add_argument("--depth", type=int, default=100)
    b.add_argument("--tag", default="bm25")
    b.add_argument("--out", help="write the run here (default stdout)")
    f = sub.add_parser("fuse", help="fuse two or more TREC runs")
    f.add_argument("runs", nargs="+")
    f.add_argument("--method", choices=("rrf", "minmax", "zscore"), default="rrf")
    f.add_argument("--rrf-k", type=float, default=60.0)
    f.add_argument("--weights", help="comma-separated, one per run (default equal)")
    f.add_argument("--depth", type=int, default=100)
    f.add_argument("--tag", default="fused")
    f.add_argument("--out")
    e = sub.add_parser("eval", help="score runs against qrels or a rag-golden-dataset file")
    e.add_argument("runs", nargs="+")
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--qrels", help="TREC qrels: qid 0 docid rel")
    g.add_argument("--golden", help="golden JSONL with id + relevant_doc_ids (unanswerable rows skipped)")
    e.add_argument("--k", default="5,10", help="recall cut-offs, e.g. 5,10,20")
    e.add_argument("--min-recall", type=float, help="fail (exit 1) if recall@<largest k> of any run is below")
    e.add_argument("--min-ndcg", type=float, help="fail (exit 1) if nDCG@10 of any run is below")
    for p in (b, f, e):
        p.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as ex:
        return 0 if ex.code == 0 else 2
    try:
        if a.cmd in ("bm25", "fuse") and not 1 <= a.depth <= MAX_DEPTH:
            raise InputError(f"--depth must be between 1 and {MAX_DEPTH}")
        if a.cmd == "bm25":
            stop = STOPWORDS[a.stopwords] if a.stopwords else frozenset()
            index = BM25(load_corpus(a.corpus), a.k1, a.b, stop)
            queries = load_queries(a.queries)
            run = {q: index.search(text, a.depth) for q, text in queries.items()}
            text = format_run(run, a.tag)
            _write(text, a.out)
            empty = sorted(q for q, r in run.items() if not r)
            if a.json and a.out:
                print(json.dumps({"docs": index.n, "avgdl": round(index.avgdl, 3), "queries": len(queries),
                                  "queries_without_hits": empty}, indent=2))
            elif empty:
                print(f"note: {len(empty)} query(ies) matched no term: {', '.join(empty[:10])}", file=sys.stderr)
            return 0
        if a.cmd == "fuse":
            weights = None
            if a.weights:
                try:
                    weights = [float(x) for x in a.weights.split(",")]
                except ValueError:
                    raise InputError("--weights must be comma-separated numbers") from None
            fused = fuse([load_run(p) for p in a.runs], a.method, weights, a.rrf_k, a.depth)
            text = format_run(fused, a.tag)
            _write(text, a.out)
            if a.json and a.out:
                print(json.dumps({"method": a.method, "runs": a.runs, "queries": len(fused)}, indent=2))
            return 0
        ks = _ks(a.k)
        for name in ("min_recall", "min_ndcg"):
            v = getattr(a, name)
            if v is not None and not 0 <= v <= 1:
                raise InputError(f"--{name.replace('_', '-')} must be between 0 and 1")
        qrels = load_qrels(a.qrels) if a.qrels else qrels_from_golden(a.golden)
        results = {p: evaluate(load_run(p), qrels, ks) for p in a.runs}
    except InputError as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    except OSError as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    failed = []
    top = f"recall@{ks[-1]}"
    for p, r in results.items():
        if a.min_recall is not None and r["mean"][top] < a.min_recall:
            failed.append(f"{p}: {top} {r['mean'][top]:.3f} < {a.min_recall}")
        if a.min_ndcg is not None and r["mean"]["ndcg@10"] < a.min_ndcg:
            failed.append(f"{p}: ndcg@10 {r['mean']['ndcg@10']:.3f} < {a.min_ndcg}")
    if a.json:
        print(json.dumps({"runs": results, "gate_failures": failed}, indent=2))
    else:
        cols = list(next(iter(results.values()))["mean"])
        width = max(len(Path(p).name) for p in results) + 2
        print("run".ljust(width) + "".join(c.rjust(11) for c in cols))
        for p, r in results.items():
            print(Path(p).name.ljust(width) + "".join(f"{r['mean'][c]:11.3f}" for c in cols))
            if r["missing_queries"]:
                print(f"  {len(r['missing_queries'])} judged query(ies) absent from this run (scored 0)")
        n = next(iter(results.values()))["queries"]
        print(f"\n{n} judged queries. With fewer than ~50, differences of a few points are noise.")
        for msg in failed:
            print("GATE FAIL", msg)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
