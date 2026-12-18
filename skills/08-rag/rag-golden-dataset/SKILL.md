---
name: rag-golden-dataset
description: Build a golden dataset for evaluating RAG systems - questions grounded in a versioned corpus with reference answers, reference contexts and relevant document ids, covering single-hop, multi-hop, numeric, temporal, ambiguous, adversarial and unanswerable questions, so both retrieval (recall@k, MRR) and generation (faithfulness, correctness, refusal) can be measured. Use when the user evaluates or tunes a RAG pipeline, chunking, embeddings, re-rankers or prompts, wants Ragas/DeepEval-style metrics they can trust, or asks how to test a chatbot over documents.
license: MIT
compatibility: Python 3.10+ (stdlib only) via golden-dataset-curation's validate_golden.py --rag. Optional free tools - Ragas (Apache-2.0) test-set generation with a local model through Ollama, DeepEval (Apache-2.0).
metadata:
  domain: 08-rag
  type: playbook
  tier: bronze
  hardware: cpu
  tags: rag,evals,golden-dataset,retrieval,faithfulness,security
  requires: golden-dataset-curation
  verified: "2026-12-18"
  version: "0.1.0"
---

# RAG Golden Dataset

A RAG system fails in two places: it **retrieves** the wrong evidence, or it **generates** an answer the
evidence doesn't support. A RAG golden set records both the right answer and *where in the corpus it lives*,
so you can tell which half broke. This skill extends
[golden-dataset-curation](../../09-evals/golden-dataset-curation/SKILL.md); follow that first for sourcing,
review, PII and sizing.

## When to use
- Tuning chunking, embeddings, hybrid search, re-rankers, top-k or prompts in a RAG app.
- RAG metrics (faithfulness, context recall) look fine but users complain, or nobody trusts the numbers.
- Building a chatbot over docs, policies, tickets or code.

## When not to use
- Non-RAG tasks: [golden-dataset-curation](../../09-evals/golden-dataset-curation/SKILL.md) alone is enough.
- Grading answers with an LLM judge: calibrate it with [llm-as-judge-calibration](../../09-evals/llm-as-judge-calibration/SKILL.md).

## Procedure
1. **Freeze a corpus snapshot.** Give each source document a stable `id` and `version` (not chunk ids: they
   change whenever you re-chunk). Store the snapshot or its hashes with the dataset version.
2. **Collect questions** from real users first (search logs, tickets, chat logs), then fill gaps per
   question type in [references/question-types.md](references/question-types.md). Aim for at least 10–15%
   **unanswerable** questions and some ambiguous/adversarial ones.
3. **Record evidence for each answerable case:** `relevant_doc_ids` (document level, for retrieval metrics)
   and `reference_contexts` (the exact supporting sentences, quoted from the corpus). Multi-hop cases list
   every needed piece.
4. **Write the reference answer** from the evidence only. If the corpus is wrong or out of date, fix the
   corpus or mark the case; don't encode outside knowledge as truth.
5. **Synthetic generation (optional, reviewed):** generate candidate Q/A pairs from documents with a local
   model (e.g. Ragas test-set generation via Ollama), then have a human keep, edit or drop each one. Label them
   `source: synthetic`. Unreviewed synthetic sets mostly test whether the model can paraphrase.
6. **Validate** (errors block; check warnings about weak grounding):
   ```bash
   python ../../09-evals/golden-dataset-curation/scripts/validate_golden.py rag-golden.jsonl --rag --corpus corpus.jsonl
   ```
   Examples: [assets/rag-golden.example.jsonl](assets/rag-golden.example.jsonl),
   [assets/corpus.example.jsonl](assets/corpus.example.jsonl).
7. **Map fields to metrics:** retrieval = recall@k / MRR / nDCG over `relevant_doc_ids`; generation =
   correctness vs `expected`, faithfulness vs retrieved context; unanswerable = correct refusal rate and
   hallucination rate. Report per question type.
8. **Add permission cases** if the app is multi-user: the same question asked by users with different access,
   with different expected answers (see [rag-access-control](../rag-access-control/SKILL.md)).

## Verification
- `validate_golden.py --rag --corpus` exits 0.
- Every answerable case's reference contexts are verbatim corpus text and its doc ids exist in the snapshot.
- Unanswerable cases are at least ~10% of the set, and each question type you report has enough cases.
- Retrieval and generation scores are reported separately and per type.

## Common mistakes
- Using chunk ids as ground truth, then re-chunking and silently breaking every label.
- Only single-hop "what does section X say" questions, so multi-hop and numeric failures are invisible.
- No unanswerable questions, so hallucination under missing evidence is never measured.
- Reference answers that use knowledge outside the corpus.

## Security notes
Corpus snapshots and questions may contain confidential or personal data: anonymise, restrict access and
never commit production documents to a public repo. Include a few documents with embedded injected
instructions as adversarial cases to check the generator treats context as data.

## References
- [references/question-types.md](references/question-types.md): question taxonomy with examples and target mix.
- Ragas docs (metrics and test-set generation), Es et al., *RAGAS* (2023); Saad-Falcon et al., *ARES* (2023).
