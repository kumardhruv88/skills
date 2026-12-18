#!/usr/bin/env python3
"""Compare embedding models on YOUR retrieval data: recall@k, MRR@10, nDCG@10 per model and per language,
bootstrap confidence intervals, a paired comparison between models, vector sanity checks and storage cost.

Inputs (JSONL, one object per line)
  --queries  {"qid", "text", "lang"?}                    queries; lang defaults to "und"
  --qrels    {"qid", "doc_id", "relevance"}              graded relevance (0 = not relevant), TREC-style
  --golden   rag-golden.jsonl                            alternative to --queries/--qrels: the rag-golden-dataset
                                                         format (id, input, relevant_doc_ids, lang?); cases with
                                                         answerable=false or no relevant_doc_ids are skipped
  --model NAME QUERY_VECTORS DOC_VECTORS                 repeatable; vector files hold {"id", "vector": [...]},
                                                         query ids = qid, doc ids = doc_id. Compute them with the
                                                         SAME prefixes/instructions you will use in production.

  python embed_eval.py --queries q.jsonl --qrels qrels.jsonl \
      --model bge-m3 bge-m3.q.jsonl bge-m3.d.jsonl --model e5 e5.q.jsonl e5.d.jsonl \
      [--truncate 256] [--binary] [--min-ndcg 0.6 --gate bge-m3] [--json]

What it does
  - Exact (brute-force) cosine retrieval over every doc vector of each model, ties broken by doc id.
  - recall@k for --k (default 1,5,10), MRR@10, nDCG@10 (gain 2^rel - 1), averaged over queries that have at
    least one relevant doc; per language too.
  - Percentile bootstrap 95% CIs over queries (seeded, deterministic); a paired bootstrap of the per-query
    nDCG@10 difference of every model against the first one, and of every @variant against its own
    model (mean diff, CI, two-sided p, wins/losses).
  - Vector checks: consistent dimension per model, finite numbers, zero vectors, share of unit-norm vectors,
    queries/qrels docs that have no vector, doc sets that differ between models.
  - Storage per million vectors at the model's dimension for float32, float16, int8 and binary.
  - --truncate D adds a Matryoshka variant "NAME@D" (first D dims, re-normalised); only meaningful for
    models trained with MRL. --binary adds "NAME@bin" (sign bits, Hamming similarity), which shows how much a
    binary index loses before any rescoring.

Exit codes: 0 = done (and --min-ndcg met), 1 = --min-ndcg not met, 2 = usage/input error.
Python 3.10+, standard library only, no network. Brute force is O(queries x docs x dim): meant for
evaluation-sized samples (hundreds of queries, thousands to tens of thousands of docs); --max-ops caps it.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from operator import mul
from pathlib import Path

MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_LINE_CHARS = 2 * 1024 * 1024
MAX_ROWS = 2_000_000
MAX_DIM = 16_384
MAX_MODELS = 12
NORM_TOL = 1e-3


class InputError(ValueError):
    pass


def _reject_constant(c: str):
    raise InputError(f"non-finite number {c} is not allowed")


def read_jsonl(path: str):
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    if size > MAX_FILE_BYTES:
        raise InputError(f"{path}: file too large")
    n = 0
    with p.open(encoding="utf-8-sig", newline="") as f:
        for lineno, raw in enumerate(f, 1):
            if len(raw) > MAX_LINE_CHARS:
                raise InputError(f"{path}:{lineno}: line too long")
            raw = raw.strip()
            if not raw:
                continue
            n += 1
            if n > MAX_ROWS:
                raise InputError(f"{path}: more than {MAX_ROWS} rows")
            try:
                obj = json.loads(raw, parse_constant=_reject_constant)
            except InputError as e:
                raise InputError(f"{path}:{lineno}: {e}") from None
            except json.JSONDecodeError as e:
                raise InputError(f"{path}:{lineno}: invalid JSON ({e.msg})") from None
            if not isinstance(obj, dict):
                raise InputError(f"{path}:{lineno}: each line must be a JSON object")
            yield lineno, obj


def _id(obj: dict, key: str, where: str) -> str:
    v = obj.get(key)
    if isinstance(v, bool) or not isinstance(v, (str, int)) or (isinstance(v, str) and not v.strip()):
        raise InputError(f"{where}: {key!r} must be a non-empty string (or integer)")
    return str(v)


def load_queries(path: str) -> dict[str, str]:
    out = {}
    for ln, o in read_jsonl(path):
        qid = _id(o, "qid", f"{path}:{ln}")
        lang = o.get("lang", "und")
        if not isinstance(lang, str) or not lang.strip() or len(lang) > 35:
            raise InputError(f"{path}:{ln}: 'lang' must be a short string")
        if qid in out:
            raise InputError(f"{path}:{ln}: duplicate qid {qid!r}")
        out[qid] = lang.strip()
    if not out:
        raise InputError(f"{path}: no queries")
    return out


def load_qrels(path: str) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for ln, o in read_jsonl(path):
        where = f"{path}:{ln}"
        qid, doc = _id(o, "qid", where), _id(o, "doc_id", where)
        rel = o.get("relevance", 1)
        if isinstance(rel, bool) or not isinstance(rel, (int, float)) or not math.isfinite(rel) or rel < 0:
            raise InputError(f"{where}: 'relevance' must be a finite number >= 0")
        out[qid][doc] = float(rel)
    return dict(out)


def load_golden(path: str) -> tuple[dict[str, str], dict[str, dict[str, float]]]:
    langs, qrels = {}, {}
    for ln, o in read_jsonl(path):
        if o.get("answerable") is False or not o.get("relevant_doc_ids"):
            continue
        qid = _id(o, "id", f"{path}:{ln}")
        docs = o["relevant_doc_ids"]
        if not isinstance(docs, list) or not all(isinstance(d, str) and d for d in docs):
            raise InputError(f"{path}:{ln}: 'relevant_doc_ids' must be a list of strings")
        lang = o.get("lang", "und")
        langs[qid] = lang if isinstance(lang, str) and lang.strip() else "und"
        qrels[qid] = {d: 1.0 for d in docs}
    if not langs:
        raise InputError(f"{path}: no answerable cases with relevant_doc_ids")
    return langs, qrels


def load_vectors(path: str) -> tuple[dict[str, list[float]], int]:
    vecs, dim = {}, None
    for ln, o in read_jsonl(path):
        where = f"{path}:{ln}"
        vid = _id(o, "id", where)
        v = o.get("vector")
        if not isinstance(v, list) or not v:
            raise InputError(f"{where}: 'vector' must be a non-empty list")
        if len(v) > MAX_DIM:
            raise InputError(f"{where}: dimension {len(v)} exceeds {MAX_DIM}")
        for x in v:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
                raise InputError(f"{where}: vector values must be finite numbers")
        if dim is None:
            dim = len(v)
        elif len(v) != dim:
            raise InputError(f"{where}: dimension {len(v)} differs from the first vector's {dim}")
        if vid in vecs:
            raise InputError(f"{where}: duplicate id {vid!r}")
        vecs[vid] = [float(x) for x in v]
    if not vecs:
        raise InputError(f"{path}: no vectors")
    return vecs, dim


# ---------------------------------------------------------------- vector maths

def norm(v: list[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


def normalise(vecs: dict[str, list[float]]) -> dict[str, list[float]]:
    out = {}
    for k, v in vecs.items():
        n = norm(v)
        out[k] = [x / n for x in v] if n > 0 else v
    return out


def vector_stats(vecs: dict[str, list[float]]) -> dict:
    norms = [norm(v) for v in vecs.values()]
    return {"count": len(norms), "zero_vectors": sum(1 for n in norms if n == 0),
            "unit_norm_share": round(sum(1 for n in norms if abs(n - 1) <= NORM_TOL) / len(norms), 4),
            "norm_min": round(min(norms), 4), "norm_max": round(max(norms), 4)}


def to_bits(v: list[float]) -> int:
    b = 0
    for i, x in enumerate(v):
        if x > 0:
            b |= 1 << i
    return b


def rank_all(qv: dict, dv: dict, qids: list[str], depth: int, binary_dim: int | None = None) -> dict[str, list[str]]:
    doc_ids = sorted(dv)
    runs = {}
    if binary_dim:
        dbits = [(to_bits(dv[d]), d) for d in doc_ids]
        for q in qids:
            qb = to_bits(qv[q])
            scored = sorted(((-(binary_dim - (qb ^ b).bit_count()), d) for b, d in dbits))
            runs[q] = [d for _, d in scored[:depth]]
        return runs
    dl = [(dv[d], d) for d in doc_ids]
    for q in qids:
        v = qv[q]
        scored = sorted(((-sum(map(mul, v, dvec)), d) for dvec, d in dl))
        runs[q] = [d for _, d in scored[:depth]]
    return runs


# ---------------------------------------------------------------- metrics

def metrics_for(ranked: list[str], rels: dict[str, float], ks: list[int]) -> dict[str, float]:
    relevant = {d for d, r in rels.items() if r > 0}
    m = {}
    for k in ks:
        m[f"recall@{k}"] = len(relevant & set(ranked[:k])) / len(relevant)
    rr = 0.0
    for i, d in enumerate(ranked[:10]):
        if d in relevant:
            rr = 1.0 / (i + 1)
            break
    m["mrr@10"] = rr
    dcg = sum((2 ** rels.get(d, 0.0) - 1) / math.log2(i + 2) for i, d in enumerate(ranked[:10]))
    ideal = sorted((r for r in rels.values() if r > 0), reverse=True)[:10]
    idcg = sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(ideal))
    m["ndcg@10"] = dcg / idcg if idcg > 0 else 0.0
    return m


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def bootstrap_ci(xs: list[float], n_boot: int, seed: int, level: float) -> tuple[float, float]:
    if len(xs) < 2 or n_boot == 0:
        return (mean(xs), mean(xs))
    rng = random.Random(seed)
    n = len(xs)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    lo = means[int(math.floor((1 - level) / 2 * (n_boot - 1)))]
    hi = means[int(math.ceil((1 + level) / 2 * (n_boot - 1)))]
    return (lo, hi)


def paired(a: list[float], b: list[float], n_boot: int, seed: int, level: float) -> dict:
    diffs = [y - x for x, y in zip(a, b)]
    d = mean(diffs)
    lo, hi = bootstrap_ci(diffs, n_boot, seed, level)
    rng = random.Random(seed + 1)
    n = len(diffs)
    if n >= 2 and n_boot:
        boots = [sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot)]
        # two-sided p: how often the resampled mean falls on the other side of 0 (centred-at-zero shift test)
        centred = [x - d for x in boots]
        p = (sum(1 for x in centred if abs(x) >= abs(d)) + 1) / (n_boot + 1)
    else:
        p = 1.0
    eps = 1e-12
    return {"mean_diff": round(d, 4), "ci": [round(lo, 4), round(hi, 4)], "p_value": round(p, 4),
            "wins": sum(1 for x in diffs if x > eps), "losses": sum(1 for x in diffs if x < -eps),
            "ties": sum(1 for x in diffs if abs(x) <= eps), "n": n,
            "significant": (lo > 0 or hi < 0) and n >= 2}


def storage(dim: int) -> dict:
    mb = lambda bytes_per_vec: round(bytes_per_vec * 1_000_000 / 1e6, 1)  # noqa: E731  MB per 1M vectors
    return {"dim": dim, "float32_mb": mb(4 * dim), "float16_mb": mb(2 * dim), "int8_mb": mb(dim),
            "binary_mb": mb(math.ceil(dim / 8)), "note": "raw vectors only; indexes (HNSW graphs, IVF lists) add more"}


# ---------------------------------------------------------------- evaluation

def evaluate(langs, qrels, models, ks, n_boot, seed, level, truncate, binary, max_ops) -> dict:
    warnings: list[str] = []
    judged = {q: r for q, r in qrels.items() if any(v > 0 for v in r.values())}
    unknown = sorted(set(judged) - set(langs))
    if unknown:
        raise InputError(f"qrels reference {len(unknown)} qid(s) not in the queries file, e.g. {unknown[:3]}")
    qids = sorted(judged)
    skipped = len(langs) - len(qids)
    if skipped:
        warnings.append(f"{skipped} query(ies) have no relevant doc in qrels and are not scored")
    if not qids:
        raise InputError("no query has a relevant document (relevance > 0)")
    if len(qids) < 50:
        warnings.append(f"only {len(qids)} scored queries: confidence intervals will be wide; aim for 100+ "
                        f"per language you care about")
    depth = max(max(ks), 10)
    variants = []
    doc_sets = {}
    for name, qpath, dpath in models:
        qv, qdim = load_vectors(qpath)
        dv, ddim = load_vectors(dpath)
        if qdim != ddim:
            raise InputError(f"model {name}: query dim {qdim} != doc dim {ddim}")
        missing_q = [q for q in qids if q not in qv]
        if missing_q:
            raise InputError(f"model {name}: {len(missing_q)} scored query(ies) have no vector, e.g. {missing_q[:3]}")
        if len(qids) * len(dv) * qdim > max_ops:
            raise InputError(f"model {name}: {len(qids)} x {len(dv)} x {qdim} exceeds --max-ops {max_ops:.0e}; "
                             f"evaluate on a sample or raise --max-ops")
        missing_rel = sorted({d for q in qids for d, r in judged[q].items() if r > 0 and d not in dv})
        if missing_rel:
            warnings.append(f"model {name}: {len(missing_rel)} relevant doc(s) have no vector (they can never be "
                            f"retrieved), e.g. {missing_rel[:3]}")
        doc_sets[name] = set(dv)
        checks = {"queries": vector_stats({q: qv[q] for q in qids}), "docs": vector_stats(dv)}
        for side in ("queries", "docs"):
            if checks[side]["zero_vectors"]:
                warnings.append(f"model {name}: {checks[side]['zero_vectors']} zero {side} vector(s)")
            if checks[side]["unit_norm_share"] < 1:
                warnings.append(f"model {name}: {side} vectors are not all unit-normalised (scored with cosine "
                                f"here; make sure your vector store uses cosine or normalise before dot product)")
        qn, dn = normalise(qv), normalise(dv)
        variants.append((name, qdim, qn, dn, None, checks))
        for t in truncate:
            if t < qdim:
                variants.append((f"{name}@{t}", t, normalise({k: v[:t] for k, v in qn.items()}),
                                 normalise({k: v[:t] for k, v in dn.items()}), None, None))
            else:
                warnings.append(f"--truncate {t} >= {name} dimension {qdim}; skipped")
        if binary:
            variants.append((f"{name}@bin", qdim, qn, dn, qdim, None))
    if len({frozenset(s) for s in doc_sets.values()}) > 1:
        warnings.append("models were given different doc id sets: the comparison is not like-for-like")
    lang_list = sorted({langs[q] for q in qids})
    results, per_query = [], {}
    for name, dim, qn, dn, bdim, checks in variants:
        runs = rank_all(qn, dn, qids, depth, bdim)
        pq = {q: metrics_for(runs[q], judged[q], ks) for q in qids}
        per_query[name] = pq
        keys = list(next(iter(pq.values())).keys())

        def summarise(subset: list[str], salt: int) -> dict:
            out = {"n": len(subset)}
            for k in keys:
                xs = [pq[q][k] for q in subset]
                lo, hi = bootstrap_ci(xs, n_boot, seed + salt, level)
                out[k] = {"mean": round(mean(xs), 4), "ci": [round(lo, 4), round(hi, 4)]}
            return out
        row = {"model": name, "storage_per_million": storage(dim) if bdim is None else
               dict(storage(dim), effective="binary"), "overall": summarise(qids, 0),
               "by_lang": {lg: summarise([q for q in qids if langs[q] == lg], 1 + i)
                           for i, lg in enumerate(lang_list)}}
        if checks:
            row["vector_checks"] = checks
        results.append(row)
    comparisons = []
    first = variants[0][0]
    for name, *_ in variants[1:]:
        base = name.split("@", 1)[0] if "@" in name else first  # variants vs their own model, models vs the first
        comp = {"baseline": base, "model": name,
                "overall": paired([per_query[base][q]["ndcg@10"] for q in qids],
                                  [per_query[name][q]["ndcg@10"] for q in qids], n_boot, seed, level),
                "by_lang": {}}
        for lg in lang_list:
            sub = [q for q in qids if langs[q] == lg]
            comp["by_lang"][lg] = paired([per_query[base][q]["ndcg@10"] for q in sub],
                                         [per_query[name][q]["ndcg@10"] for q in sub], n_boot, seed, level)
        comparisons.append(comp)
    return {"queries_scored": len(qids), "languages": lang_list, "ks": ks, "bootstrap": n_boot, "seed": seed,
            "ci_level": level, "models": results, "comparisons": comparisons, "warnings": warnings}


def render(r: dict) -> str:
    ks = r["ks"]
    cols = [f"recall@{k}" for k in ks] + ["mrr@10", "ndcg@10"]
    out = [f"{r['queries_scored']} scored queries, languages: {', '.join(r['languages'])}. "
           f"{int(r['ci_level'] * 100)}% bootstrap CIs ({r['bootstrap']} resamples, seed {r['seed']})."]
    out.append(f"{'model':24} {'lang':6} {'n':>4} " + " ".join(f"{c:>9}" for c in cols) + "   ndcg@10 CI")
    for m in r["models"]:
        for lg, s in [("all", m["overall"])] + list(m["by_lang"].items()):
            out.append(f"{m['model']:24} {lg:6} {s['n']:>4} " + " ".join(f"{s[c]['mean']:>9.3f}" for c in cols)
                       + f"   [{s['ndcg@10']['ci'][0]:.3f}, {s['ndcg@10']['ci'][1]:.3f}]")
    out.append("Storage per 1M raw vectors (MB): " + "; ".join(
        f"{m['model']} d={m['storage_per_million']['dim']}: fp32 {m['storage_per_million']['float32_mb']}, "
        f"int8 {m['storage_per_million']['int8_mb']}, binary {m['storage_per_million']['binary_mb']}"
        for m in r["models"] if "@" not in m["model"]))
    for c in r["comparisons"]:
        o = c["overall"]
        verdict = "significant" if o["significant"] else "not significant"
        out.append(f"{c['model']} vs {c['baseline']}: nDCG@10 diff {o['mean_diff']:+.3f} CI [{o['ci'][0]:+.3f}, "
                   f"{o['ci'][1]:+.3f}] p={o['p_value']:.3f} ({verdict}); wins/losses/ties {o['wins']}/"
                   f"{o['losses']}/{o['ties']}")
        for lg, s in c["by_lang"].items():
            out.append(f"    {lg}: diff {s['mean_diff']:+.3f} CI [{s['ci'][0]:+.3f}, {s['ci'][1]:+.3f}] n={s['n']}")
    for w in r["warnings"]:
        out.append(f"warning: {w}")
    if "gate" in r:
        g = r["gate"]
        out.append(f"Gate nDCG@10 >= {g['min_ndcg']}: " + ", ".join(
            f"{k} {v:.3f}" for k, v in g["values"].items()) + f" -> {'PASS' if g['pass'] else 'FAIL'}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate embedding models on your own queries and relevance "
                                             "judgements (stdlib, exact cosine search).")
    ap.add_argument("--queries", help="queries JSONL {qid, text, lang?}")
    ap.add_argument("--qrels", help="qrels JSONL {qid, doc_id, relevance}")
    ap.add_argument("--golden", help="rag-golden-dataset JSONL instead of --queries/--qrels")
    ap.add_argument("--model", nargs=3, action="append", metavar=("NAME", "QUERY_VECS", "DOC_VECS"), required=True)
    ap.add_argument("--k", default="1,5,10", help="recall cut-offs (default 1,5,10)")
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ci", type=float, default=0.95)
    ap.add_argument("--truncate", default="", help="comma-separated Matryoshka dims to also evaluate, e.g. 256,512")
    ap.add_argument("--binary", action="store_true", help="also evaluate sign-binarised vectors (Hamming)")
    ap.add_argument("--min-ndcg", type=float, help="exit 1 if nDCG@10 of the gated model(s) is below this")
    ap.add_argument("--gate", action="append", help="model name(s) the --min-ndcg gate applies to (default: all "
                                                    "full-precision models)")
    ap.add_argument("--max-ops", type=float, default=2e9, help="cap on queries x docs x dim per model")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.golden and (a.queries or a.qrels):
            raise InputError("use either --golden or --queries with --qrels")
        if not a.golden and not (a.queries and a.qrels):
            raise InputError("give --queries and --qrels (or --golden)")
        try:
            ks = sorted({int(x) for x in a.k.split(",") if x.strip()})
            truncate = sorted({int(x) for x in a.truncate.split(",") if x.strip()})
        except ValueError:
            raise InputError("--k and --truncate take comma-separated integers") from None
        if not ks or ks[0] < 1 or ks[-1] > 1000:
            raise InputError("--k values must be between 1 and 1000")
        if truncate and truncate[0] < 1:
            raise InputError("--truncate dims must be positive")
        if not 0 <= a.bootstrap <= 100_000:
            raise InputError("--bootstrap must be between 0 and 100000")
        if not math.isfinite(a.ci) or not 0.5 <= a.ci < 1:
            raise InputError("--ci must be in [0.5, 1)")
        if a.min_ndcg is not None and (not math.isfinite(a.min_ndcg) or not 0 <= a.min_ndcg <= 1):
            raise InputError("--min-ndcg must be between 0 and 1")
        if not math.isfinite(a.max_ops) or a.max_ops <= 0:
            raise InputError("--max-ops must be positive")
        if len(a.model) > MAX_MODELS:
            raise InputError(f"at most {MAX_MODELS} models")
        names = [m[0] for m in a.model]
        if len(set(names)) != len(names) or any(not n.strip() or "@" in n for n in names):
            raise InputError("model names must be unique, non-empty and must not contain '@'")
        if a.golden:
            langs, qrels = load_golden(a.golden)
        else:
            langs, qrels = load_queries(a.queries), load_qrels(a.qrels)
        r = evaluate(langs, qrels, a.model, ks, a.bootstrap, a.seed, a.ci, truncate, a.binary, a.max_ops)
        rc = 0
        if a.min_ndcg is not None:
            gate = a.gate or names
            unknown = [g for g in gate if g not in {m["model"] for m in r["models"]}]
            if unknown:
                raise InputError(f"--gate names unknown model(s): {unknown}")
            values = {m["model"]: m["overall"]["ndcg@10"]["mean"] for m in r["models"] if m["model"] in gate}
            ok = all(v >= a.min_ndcg for v in values.values())
            r["gate"] = {"min_ndcg": a.min_ndcg, "values": values, "pass": ok}
            rc = 0 if ok else 1
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2) if a.json else render(r))
    return rc


if __name__ == "__main__":
    sys.exit(main())
