# RAG metrics and how tools name them

## Definitions used by `rag_eval.py`

Let `R` be the ranked retrieved document ids (truncated to k), `G` the golden `relevant_doc_ids`, `C` the
cited ids.

| Metric | Formula | Notes |
|---|---|---|
| recall@k | \|G ∩ R[:k]\| / \|G\| | Multi-hop questions need every piece; partial recall is a failure. |
| precision@k | \|G ∩ R[:k]\| / k | Low precision costs tokens and invites distraction. |
| hit@k | 1 if G ∩ R[:k] ≠ ∅ | Reported with a Wilson interval. |
| MRR@k | 1 / rank of first relevant | 0 if none in top k. |
| nDCG@k | Σ_{i: R_i ∈ G} 1/log2(i+1) ÷ ideal | Binary gain from `relevant_doc_ids`. |
| context precision | mean over relevant positions i of precision@i | Rank-aware, like average precision; Ragas computes a similar quantity with an LLM deciding relevance per chunk. |
| context recall (text) | share of `reference_contexts` found verbatim (normalised) in the logged context text | Catches chunking that cut the evidence even when the document id was retrieved. |
| faithfulness | judged faithful / answered | Every claim supported by retrieved context. |
| correctness | judged correct / answerable | An abstention on an answerable question counts as not correct. |
| citation precision | Σ\|C ∩ G\| / Σ\|C\| | Micro-averaged over answered, answerable questions. |
| citation recall | Σ\|C ∩ G\| / Σ\|G\| | |
| abstention on unanswerable | abstained / unanswerable | Want high. |
| false abstention | abstained / answerable | Want low. Track with the previous row. |

Wilson 95% interval for k successes in n: `(p + z²/2n ± z·sqrt(p(1-p)/n + z²/4n²)) / (1 + z²/n)`, z = 1.96.
Unlike the normal approximation it stays inside [0, 1] and behaves at small n and at 0% or 100%.

## Tool mapping (checked 2026-12-19; confirm for your installed version)

| This skill | Ragas (Apache-2.0) | DeepEval (Apache-2.0) | TruLens (MIT) |
|---|---|---|---|
| context precision | Context Precision | Contextual Precision | Context Relevance (RAG triad) |
| context recall | Context Recall, Context Entities Recall | Contextual Recall | - |
| faithfulness | Faithfulness | Faithfulness | Groundedness |
| answer relevance | Response Relevancy | Answer Relevancy | Answer Relevance |
| robustness to noise | Noise Sensitivity | - | - |

- These library metrics are mostly LLM-judged: their numbers move with the judge model and prompt.
  Calibrate them against human labels before trusting them.
- promptfoo (MIT) has model-graded RAG assertions (e.g. context faithfulness, context relevance) for
  regression tests in CI.
- Arize Phoenix ships evaluators for retrieval relevance and hallucination plus tracing. Its licence is
  the Elastic License 2.0: free to self-host and use, not OSI open source, and it forbids offering it as a
  managed service.
- GitHub now serves the Ragas repository from the `vibrantlabsai` organisation (formerly
  `explodinggradients`); the package name is still `ragas`.
