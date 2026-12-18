# Engines and fusion details

Checked against vendor documentation on 2026-12-19. Hybrid features move fast: confirm on the docs for
the version you run.

## Free/open-source engines with keyword + vector search

| Engine | Licence | Keyword side | Hybrid / fusion | Notes |
|---|---|---|---|---|
| OpenSearch | Apache-2.0 | Lucene BM25 | `hybrid` query + search pipeline: `normalization-processor` (`min_max` default, `l2`, `z_score`) with weighted combination, or `score-ranker-processor` with RRF (`rank_constant` default 60) | Normalisation happens per sub-query across shards. |
| Elasticsearch | AGPLv3 option for the source since 2024 (alongside SSPL and ELv2; default binaries ELv2) | Lucene BM25 | `rrf` retriever | Check Elastic's subscription matrix: the built-in RRF retriever has been reported as not available on the free Basic tier. Fallback: run BM25 and kNN separately and fuse in your code (or in `hybrid.py`). |
| Qdrant | Apache-2.0 | Sparse vectors with `modifier: idf` (BM25-style; IDF computed by the server at query time) | Query API: `prefetch` per retriever, then `fusion: rrf` or `dbsf` (distribution-based score fusion, v1.11+) | Sparse vectors must be produced by a model or tokeniser (e.g. FastEmbed `Qdrant/bm25`). |
| Weaviate | BSD-3-Clause | BM25F | `hybrid` with `alpha` (1 = pure vector, 0 = pure keyword) and `fusionType`: `relativeScoreFusion` (default since v1.24) or `rankedFusion` | Set `alpha` explicitly: effective defaults have differed between server and clients. |
| PostgreSQL + pgvector | PostgreSQL licence | Built-in full-text (`tsvector`, `ts_rank`) is **not BM25** (no corpus IDF). BM25 extensions: ParadeDB `pg_search` (AGPLv3, Tantivy-based), `pg_textsearch` (PostgreSQL licence) | Write RRF in SQL over two CTEs (ranked keyword, ranked vector) | Keeps ACL filters and row-level security in one place. |
| LanceDB | Apache-2.0 | Full-text index | Hybrid query with a reranker; RRF is the default | Embedded, file-based; good for prototypes and edge. |
| Vespa | Apache-2.0 | `bm25` rank feature | Any rank expression; multi-phase ranking, `reciprocal_rank_fusion` in global-phase | Most flexible, steepest learning curve. |
| Tantivy | MIT | BM25 (Rust library) | None built in: fuse in your code | Library, not a server. |

## Fusion formulas

- **RRF:** `score(d) = Σ_r w_r / (k + rank_r(d))`, rank from 1, k = 60. Documents absent from a list get
  nothing from it. k damps the head: with k = 60 the gap between rank 1 and rank 2 is small, so agreement
  across lists matters more than one list's top hit. Cormack et al. found k = 60 near-optimal in a pilot
  and not critical.
- **Min-max:** `(s - min) / (max - min)` per query per list, then `Σ w_r * norm_r(d)`. Sensitive to
  outliers and to the depth you retrieve (the min changes with depth).
- **Z-score:** `(s - mean) / sd` per query per list. Less sensitive to one outlier, still depth-dependent.
- **Weaviate relativeScoreFusion / Qdrant DBSF** are engine-specific normalisations of the same idea.

## BM25 in `hybrid.py`

`score(q, d) = Σ_{t in distinct q terms} idf(t) * f(t,d) * (k1 + 1) / (f(t,d) + k1 * (1 - b + b * |d| / avgdl))`
with `idf(t) = ln(1 + (N - n(t) + 0.5) / (n(t) + 0.5))` (the non-negative Lucene form). Lucene 8+ drops
the `(k1 + 1)` factor; that rescales every score equally and does not change ranking. Differences from an
engine's BM25 will mostly come from tokenisation (stemming, stopwords, field boosts), not the formula.

## Re-rankers (licences from the Hugging Face model cards, 2026-12-19)

| Checkpoint | Licence | Use |
|---|---|---|
| `cross-encoder/ms-marco-MiniLM-L6-v2` | Apache-2.0 | Small English cross-encoder; CPU-friendly |
| `BAAI/bge-reranker-v2-m3` | Apache-2.0 | Multilingual |
| `mixedbread-ai/mxbai-rerank-base-v2` | Apache-2.0 | Multilingual, larger |

Licences can differ between sizes and versions of the same family: read the card of the exact checkpoint.
