---
name: hybrid-retrieval
description: Build and tune hybrid retrieval for RAG - BM25 keyword search plus dense vectors, fused with Reciprocal Rank Fusion (k=60) or normalised weighted scores, an optional cross-encoder re-ranker, and permission/metadata filters applied before ranking - and prove it beats each retriever alone with recall@k, MRR and nDCG on labelled queries. Includes a standard-library script for BM25, RRF/min-max/z-score fusion and TREC-run evaluation. Use when RAG misses exact terms (error codes, SKUs, names, acronyms), dense search returns near-misses, the user asks about BM25, hybrid search, RRF, re-ranking or alpha weighting, or picks between OpenSearch, Elasticsearch, Qdrant, Weaviate, pgvector, LanceDB, Vespa or Tantivy for keyword plus vector search.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/hybrid.py. Engines are free/open-source options - OpenSearch, Elasticsearch (AGPLv3 option), Qdrant, Weaviate, PostgreSQL + pgvector, LanceDB, Vespa, Tantivy. Re-rankers run on CPU (small) or GPU.
metadata:
  domain: 08-rag
  type: playbook
  tier: bronze
  hardware: cpu
  tags: rag,retrieval,bm25,hybrid-search,rrf,reranking,vector-db,evals
  owasp-llm: LLM08
  requires: rag-golden-dataset
  verified: "2026-12-19"
  version: "0.1.0"
---

# Hybrid Retrieval

Dense embeddings match meaning but blur exact tokens: an error code, a part number or a surname. BM25
matches tokens but not paraphrases. Running both and fusing the ranked lists usually beats either, but
only measurement on your own labelled queries tells you, and the fusion method has traps of its own.

## When to use
- RAG answers miss documents that contain the exact term the user typed (codes, SKUs, names, acronyms).
- Dense retrieval returns "related but wrong" documents, or BM25 fails on paraphrased questions.
- Choosing a fusion method (RRF vs weighted scores), an alpha/weight, or whether to add a re-ranker.
- Picking an engine for keyword plus vector search.

## When not to use
- No labelled queries yet: build them first with [rag-golden-dataset](../rag-golden-dataset/SKILL.md).
  Tuning retrieval without them is guessing.
- The failure is not retrieval (answer wrong although the right document was retrieved): triage with
  [rag-failure-triage](../rag-failure-triage/SKILL.md).
- Choosing the embedding model itself: see `embedding-model-selection`; parsing and chunk size: see
  `document-parsing-and-chunking`.

## Inputs to gather first
1. A corpus snapshot with stable document ids, and 50+ labelled queries (qrels or a golden file with
   `relevant_doc_ids`), including exact-term and paraphrased queries.
2. The engine in use and its version (hybrid support differs a lot between versions).
3. The top-k the generator receives and the latency budget (a re-ranker costs one model call per candidate).
4. Whether documents carry ACL or tenant metadata ([rag-access-control](../rag-access-control/SKILL.md)).

## Procedure
1. **Baseline each retriever alone.** Export a TREC run (`qid Q0 docid rank score tag`, top-100) from the
   dense retriever, and build a BM25 run:
   ```bash
   python scripts/hybrid.py bm25 assets/corpus.jsonl assets/queries.jsonl --out bm25.run
   python scripts/hybrid.py eval bm25.run assets/dense.run --qrels assets/qrels.txt
   ```
   The script's BM25 is a reference (Okapi, k1=1.2, b=0.75, Lucene IDF, no stemming); use it to check your
   engine's BM25 is configured sanely and to prototype, not as a production index.
2. **Fuse with RRF first:** score = Σ 1/(k + rank), k = 60 (Cormack et al. 2009). It uses ranks only, so
   BM25 scores (unbounded) and cosine similarities (bounded) never need to share a scale.
   ```bash
   python scripts/hybrid.py fuse bm25.run assets/dense.run --method rrf --out rrf.run
   python scripts/hybrid.py eval bm25.run assets/dense.run rrf.run --qrels assets/qrels.txt
   ```
   On the example, MRR@10 goes from 0.625 (BM25) and 0.681 (dense) to 0.812 (RRF): BM25 wins the error
   codes, dense wins the paraphrases, fusion keeps both.
3. **Try weighted score fusion only against RRF, on the same queries.** Normalise per query and per run
   (`--method minmax` or `zscore`, `--weights 0.3,0.7`). Pitfalls the script makes visible:
   - Min-max maps the top hit of every list to 1.0, even when the query matched almost nothing; a weak
     list gets the same say as a strong one.
   - A list of one result, or equal scores, has no range; the script gives them 1.0 (min-max) or 0 (z).
   - Documents missing from one list need a value (0 for min-max, the run's lowest z for z-score); engines
     differ here, which is why "alpha 0.5" is not portable between them.
   - A weight tuned on 20 queries is noise. Keep it only if it beats RRF on held-out queries.
4. **Apply filters before ranking, in every retriever.** Tenant, ACL, language and date filters must be
   in the BM25 query and the vector query (pre-filter), not applied to the fused top-k. Otherwise the
   fused list is short or leaks. See [rag-access-control](../rag-access-control/SKILL.md).
5. **Add a re-ranker only if it pays.** Re-rank the fused top 20-100 with a cross-encoder and measure
   nDCG@10 and p95 latency. Apache-2.0 options: `cross-encoder/ms-marco-MiniLM-L6-v2` (small, CPU,
   English), `BAAI/bge-reranker-v2-m3` (multilingual), `mixedbread-ai/mxbai-rerank-base-v2`. Check the
   licence on the model card of the exact checkpoint you deploy. The re-ranker only sees the candidates:
   it cannot fix recall, so measure recall@100 of the fused list first.
6. **Treat query rewriting as a separate experiment.** LLM rewrites, HyDE and multi-query expansion can
   raise recall, but they add latency and can drift from what the user asked (dropping the error code
   is the classic failure). Always fuse rewritten-query results with the original query's results, and
   evaluate with and without.
7. **Implement in your engine** using its native hybrid feature where available; see
   [references/engines-and-fusion.md](references/engines-and-fusion.md). Export its runs and re-run
   `eval` to confirm the engine reproduces the prototype numbers.
8. **Gate in CI** on recall and nDCG so a later change cannot silently regress retrieval:
   ```bash
   python scripts/hybrid.py eval rrf.run --golden rag-golden.jsonl --min-recall 0.9 --min-ndcg 0.7
   ```

## Verification
- `hybrid.py eval` shows the fused run at or above the best single retriever on recall@k and nDCG@10, on
  held-out queries, with at least ~50 judged queries.
- Results are reported per query type (exact-term vs paraphrase): a gain on one type must not hide a loss
  on the other.
- The engine's own run reproduces the prototype's metrics within a few points.
- A filtered query (one tenant, one ACL group) still returns k permitted documents.

## Common mistakes
- Adding raw BM25 and cosine scores: BM25 dominates because it is unbounded.
- Tuning alpha/weights on the test queries and reporting the tuned score.
- Fusing after filtering only one of the retrievers, so the BM25 side leaks or returns forbidden documents.
- Expecting a re-ranker to fix low recall@100.
- Averaging metrics only over queries that returned something (trec_eval's default without `-c`): a
  retriever that returns nothing for hard queries then looks better.
- Treating PostgreSQL `ts_rank` as BM25: it has no corpus-level IDF. Use a BM25 extension or engine.

## Security notes
- Keyword and vector indexes must carry the same ACL metadata and filters (OWASP LLM08:2025 vector and
  embedding weaknesses). A hybrid path is a second door: test it with the leak tests from
  [rag-access-control](../rag-access-control/SKILL.md).
- BM25 is easy to game with keyword stuffing in user-contributed documents; poisoned documents can
  rank first for target queries. Restrict who can write to the corpus and review high-impact sources.
- Re-ranker and embedding checkpoints are downloaded code-adjacent artefacts: prefer safetensors and pin
  revisions. The script reads local files only and never fetches anything.

## References
- [references/engines-and-fusion.md](references/engines-and-fusion.md): engine support, licences, fusion maths.
- Cormack, Clarke & Büttcher (2009), *Reciprocal Rank Fusion outperforms Condorcet and individual Rank
  Learning Methods*, SIGIR (k = 60).
- Robertson & Zaragoza (2009), *The Probabilistic Relevance Framework: BM25 and Beyond*, FnTIR 3(4).
- Järvelin & Kekäläinen (2002), *Cumulated gain-based evaluation of IR techniques*, ACM TOIS (nDCG).
- Related: [rag-evaluation](../rag-evaluation/SKILL.md) for end-to-end RAG metrics.
