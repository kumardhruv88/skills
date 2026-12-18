---
name: embedding-model-selection
description: Choose an open embedding model for retrieval by measuring candidates on your own queries and documents instead of trusting leaderboard rank - MTEB/MMTEB as a shortlist, then recall@k, MRR and nDCG@10 per model and per language with bootstrap confidence intervals and a paired comparison, plus dimension and storage trade-offs, Matryoshka truncation, int8/binary quantisation, max input length vs chunk size, required query/document prefixes, multilingual coverage and licences. Includes a stdlib evaluator and a sentence-transformers helper. Use when picking or replacing an embedding model for RAG or semantic search, comparing bge-m3, multilingual-e5, Qwen3-Embedding, arctic-embed, nomic or MiniLM, when retrieval is poor in some languages, when vector storage is too expensive, or when a new model "beats" the old one on MTEB.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/embed_eval.py. Optional - sentence-transformers (Apache-2.0) for assets/embed_with_sentence_transformers.py, Ollama or llama.cpp for local embedding servers.
metadata:
  domain: 08-rag
  type: decision
  tier: bronze
  hardware: cpu
  tags: rag,embeddings,retrieval,evaluation,multilingual,mteb,quantization,matryoshka
  requires: rag-golden-dataset
  verified: "2026-12-19"
  version: "0.1.0"
---

# Embedding Model Selection 🌐

Leaderboard averages mix dozens of tasks and languages that are not yours, and benchmark data can leak into
training sets. Use MTEB to build a shortlist, then decide on **your** queries, **your** chunks and **your**
languages, with confidence intervals, because two models a point apart are often a tie.

## When to use
- Picking the first embedding model for a RAG or semantic-search system, or replacing one.
- Retrieval is fine in English but poor in another language, or on long documents.
- Vector storage or memory is too expensive (dimension, quantisation, Matryoshka truncation).
- Someone proposes a switch because a model ranks higher on a leaderboard.

## When not to use
- Chunking, parsing or metadata problems (check those first; a better model will not find a cut-off answer):
  [document-parsing-and-chunking](../document-parsing-and-chunking/SKILL.md).
- No evaluation set yet: build one with [rag-golden-dataset](../rag-golden-dataset/SKILL.md) first.
- Choosing an LLM runtime: [local-inference](../../07-inference-serving/local-inference/SKILL.md).

## Inputs to gather first
1. 100+ real queries per language that matters, with relevance judgements at document level (the
   [rag-golden-dataset](../rag-golden-dataset/SKILL.md) format works directly via `--golden`).
2. The corpus as it will be indexed (same chunking), or a sample of a few thousand chunks that includes every
   relevant document.
3. Constraints: languages, longest chunk in tokens, vectors to store, latency and hardware (CPU only?),
   licence (commercial use?).

## Procedure
1. **Shortlist 3-5 models.** Start from the MTEB leaderboard (https://huggingface.co/spaces/mteb/leaderboard;
   the benchmark was extended to far more languages as MMTEB in 2025), filtered to the **retrieval** tasks and the
   languages you serve. Drop models whose licence, size or max input does not fit. Include your current model
   and one small baseline. Checked facts for common open models:
   [references/model-shortlist.md](references/model-shortlist.md).

   | Criterion | Rule |
   |---|---|
   | Languages | Multilingual model (bge-m3, multilingual-e5, arctic-embed v2, gte-multilingual, Qwen3-Embedding) whenever queries or documents are not all English; English-only models (MiniLM, bge-small-en, nomic v1.5) are baselines only |
   | Max input vs chunks | Max input (tokens) must exceed your longest chunk plus any prefix; text beyond it is silently cut |
   | Prefixes / instructions | Use exactly what the card says: e5 `query: `/`passage: `, nomic `search_query: `/`search_document: `, arctic v2 and Qwen3 query-only prompts, bge-small-en optional query instruction, bge-m3 none. A missing prefix can cost more than the gap between models |
   | Dimension and storage | Raw float32 = 4 x dim bytes per vector: 1024-d = 4.1 GB per million vectors; int8 4x smaller; binary 32x smaller |
   | Matryoshka (MRL) | Only truncate models trained for it (Qwen3-Embedding, arctic-embed v2, nomic v1.5, gte-multilingual elastic dims); re-normalise after truncating |
   | Licence | Read the card's licence; all models in the shortlist file are MIT or Apache-2.0 at the time of checking |
   | Remote code | Prefer models that load without `trust_remote_code`; if needed, review and pin the revision |

2. **Embed queries and documents with production settings** (same prefixes, normalisation, truncation,
   max length). Free local options: sentence-transformers, Ollama (`POST /api/embed`), llama.cpp
   (`llama-server --embedding`). Helper that writes the evaluator's format:
   ```bash
   python assets/embed_with_sentence_transformers.py --model intfloat/multilingual-e5-large \
       --input queries.jsonl --id-field qid --prefix "query: " --out e5.queries.jsonl --dry-run
   python assets/embed_with_sentence_transformers.py --model intfloat/multilingual-e5-large \
       --input corpus.jsonl --prefix "passage: " --out e5.docs.jsonl
   ```
   `--dry-run` needs no dependencies and prints the exact first input, so you can check the prefix.
3. **Evaluate every candidate on the same queries and documents:**
   ```bash
   python scripts/embed_eval.py --queries assets/queries.example.jsonl --qrels assets/qrels.example.jsonl \
       --model model-a assets/synthetic/model-a.queries.jsonl assets/synthetic/model-a.docs.jsonl \
       --model model-b assets/synthetic/model-b.queries.jsonl assets/synthetic/model-b.docs.jsonl \
       --truncate 4 --binary
   ```
   The example vectors are **synthetic** (hand-made 4-d and 8-d vectors, not real model output): model-a is
   English-centric, model-b multilingual. Overall, model-b's nDCG@10 gain (+0.11) is not significant on
   8 queries, but the German slice shows +0.25 with a CI above zero, and English is a tie. That is the
   pattern to look for: per-language slices, paired differences and intervals, not one averaged score.
   With a golden set instead of qrels: `--golden rag-golden.jsonl` (ids, `relevant_doc_ids`, optional `lang`).
4. **Read the output in this order:** vector checks and warnings (dimension, unit norm, missing vectors, doc
   sets that differ between models) → per-language nDCG@10 and recall@k with CIs → paired comparison against
   your current model → storage per million vectors. A model that wins overall but loses a language you serve
   is a regression for those users.
5. **Test the compression you plan to deploy.** `--truncate D` scores MRL truncation (`NAME@D` vs `NAME`);
   `--binary` scores sign-binarised vectors with Hamming similarity, without rescoring. Published results
   (sentence-transformers, 2024) report int8 keeping roughly 97-99% and binary roughly 92-96% of retrieval
   quality, the upper figures with float rescoring of a larger candidate set. Confirm on your data; on the
   tiny synthetic vectors binary is far worse because 4-8 bits cannot carry the signal.
6. **Decide and gate.** Pick the cheapest model whose per-language nDCG@10 is not significantly worse than the
   best. Record model id, revision, prefixes, dimension, normalisation and quantisation. Add a CI gate:
   ```bash
   python scripts/embed_eval.py --golden rag-golden.jsonl --model chosen q.jsonl d.jsonl --min-ndcg 0.6
   ```
   Exit 1 when nDCG@10 falls below the threshold (`--gate NAME` selects which model the gate applies to).
7. **Plan the migration.** Vectors from different models (or the same model with different prefixes,
   dimensions or revisions) are not comparable: re-embed the whole corpus, build the new index beside the old
   one, switch atomically, and keep the old index until the golden set passes on the new one.

## Verification
- `embed_eval.py` reports no vector-check warnings for the chosen model (consistent dims, unit norm or
  cosine in the store, every relevant doc has a vector).
- The chosen model's nDCG@10 CI on each served language does not fall below the incumbent's (paired CI of
  the difference is not entirely below zero).
- The production index uses the same prefixes, dimension, normalisation and quantisation that were evaluated,
  checked by embedding 5 known texts in production and comparing with the evaluation vectors (cosine > 0.999).
- The `--min-ndcg` gate runs in CI against the golden set.

## Common mistakes
- Choosing by MTEB average rank alone; the average includes clustering, classification and STS tasks.
- Forgetting the query/document prefixes, or using the document prefix for queries.
- Comparing models on different chunkings or doc sets, or with only 20 queries and no confidence interval.
- Chunks longer than the model's max input; the tail is silently truncated.
- Mixing vectors from two models (or two dimensions) in one index during a migration.
- Truncating a non-Matryoshka model, or forgetting to re-normalise after truncation.
- Dot product on unnormalised vectors when the model expects cosine.
- Reporting one score for a multilingual system; English hides the language that fails.

## Security notes
- `trust_remote_code=True` runs Python from the model repository: review it, pin the revision, and prefer
  models that do not need it. Scan downloaded weights:
  [model-file-scanning](../../11-ai-security/model-file-scanning/SKILL.md).
- Embeddings leak content: text can be partly reconstructed from vectors. Store them with the same access
  controls as the source ([rag-access-control](../rag-access-control/SKILL.md)).
- Evaluation queries often come from real users: remove personal data before sharing vector files.
- Hosted embedding APIs (optional, never required here) send your documents to a third party; local models
  keep them in-house.
- `embed_eval.py` reads only the files passed to it and has no network access; the helper downloads models only
  in a real (non-dry) run.

## References
- [references/model-shortlist.md](references/model-shortlist.md): verified licences, dimensions, max input and prefixes.
- MTEB leaderboard: https://huggingface.co/spaces/mteb/leaderboard; mteb library (Apache-2.0): https://github.com/embeddings-benchmark/mteb
- Muennighoff et al. (2022), *MTEB: Massive Text Embedding Benchmark*, arXiv:2210.07316.
- Enevoldsen et al. (2025), *MMTEB: Massive Multilingual Text Embedding Benchmark*, arXiv:2502.13595.
- Kusupati et al. (2022), *Matryoshka Representation Learning*, arXiv:2205.13147.
- Hugging Face blog (2024), *Binary and Scalar Embedding Quantization for Significantly Faster & Cheaper Retrieval*.
- Järvelin & Kekäläinen (2002), *Cumulated gain-based evaluation of IR techniques* (nDCG).
