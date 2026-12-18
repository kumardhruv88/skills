---
name: rag-evaluation
description: Evaluate a RAG system end to end with retrieval and generation measured separately - recall@k, precision, MRR, nDCG and context recall/precision for retrieval; faithfulness, correctness, citation precision/recall and refusal on unanswerable questions for generation - on a golden set with relevant document ids, with Wilson confidence intervals, a per-question failure table and CI gates. Includes a standard-library scorer. Use when the user asks how good their RAG or chatbot over documents is, compares chunking, embeddings, re-rankers, prompts or models, wants Ragas, DeepEval, TruLens, promptfoo or Phoenix metrics they can trust, sees faithfulness scores that disagree with users, or needs a release gate for a RAG pipeline.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/rag_eval.py. Optional free tools for LLM-judged metrics - Ragas (Apache-2.0), DeepEval (Apache-2.0), TruLens (MIT), promptfoo (MIT); Arize Phoenix is source-available (Elastic License 2.0), free to self-host. Judges can be local models via Ollama.
metadata:
  domain: 08-rag
  type: playbook
  tier: bronze
  hardware: cpu
  tags: rag,evals,retrieval,faithfulness,citations,llm-as-judge,ci
  owasp-llm: LLM08,LLM09
  requires: rag-golden-dataset,llm-as-judge-calibration
  verified: "2026-12-19"
  version: "0.1.0"
---

# RAG Evaluation

A single "RAG score" hides which half broke. Measure retrieval (did the right documents reach the
model?) apart from generation (did the model use them faithfully, cite them, and refuse when they were
missing?). Deterministic retrieval metrics are cheap and exact; judge-based generation metrics are only as
good as the judge's calibration.

## When to use
- "How good is our RAG bot?", or before/after a change to chunking, embeddings, hybrid search, the
  re-ranker, top-k, the prompt or the model.
- Choosing or configuring Ragas, DeepEval, TruLens, promptfoo or Phoenix evals.
- Users report wrong answers while dashboards look fine.
- Adding a release gate for a RAG pipeline in CI.

## When not to use
- No golden set yet: build it with [rag-golden-dataset](../rag-golden-dataset/SKILL.md) first.
- You already know some questions fail and need *why*: use [rag-failure-triage](../rag-failure-triage/SKILL.md).
- Tuning only the retriever on qrels: [hybrid-retrieval](../hybrid-retrieval/SKILL.md) has a run-level eval.
- Validating the judge itself: [llm-as-judge-calibration](../../09-evals/llm-as-judge-calibration/SKILL.md).

## Inputs to gather first
1. The golden JSONL (`id`, `input`, `expected`, `reference_contexts`, `relevant_doc_ids`, `answerable`,
   `tags`) and the corpus snapshot version it was labelled against.
2. The pipeline's per-question log: ranked retrieved document ids (what the generator saw), the answer,
   the cited document ids, whether it abstained, and optionally the context texts.
3. The judge model, prompt hash and its calibration numbers (TPR/TNR), if judge metrics are used.
4. The decision the eval supports (ship/no-ship, A vs B) and the minimum difference that matters.

## Procedure
1. **Validate the golden set** and confirm it matches the corpus version you are testing:
   ```bash
   python ../../09-evals/golden-dataset-curation/scripts/validate_golden.py golden.jsonl --rag --corpus corpus.jsonl
   ```
2. **Log per question, not just a score.** One JSON line per question: `qid`, `retrieved` (document ids,
   ranked, after filtering and re-ranking), `answer`, `citations`, `abstained`, and optional `contexts`
   and `judge`. Map chunk ids back to document ids before logging: the golden labels are document-level.
   Log `abstained` from the pipeline's own decision; the script's refusal-phrase fallback is a heuristic.
3. **Score retrieval deterministically** (no LLM needed): recall@k, precision@k, hit@k, MRR, nDCG@k and
   rank-aware context precision against `relevant_doc_ids`; text-level context recall when `contexts`
   are logged. Retrieval recall caps everything downstream: if the evidence is not retrieved, a good answer
   is a hallucination or luck.
4. **Score generation with a calibrated judge or humans.** One binary criterion per judge
   (`faithful`: every claim supported by the retrieved context; `correct`: matches the reference answer).
   Measure the judge's TPR/TNR on human labels first and report corrected rates with
   [llm-as-judge-calibration](../../09-evals/llm-as-judge-calibration/SKILL.md). Ragas, DeepEval and
   TruLens metrics are LLM judges too and need the same calibration; see
   [references/metrics-and-tools.md](references/metrics-and-tools.md) for how their metrics map to these.
5. **Score citations and abstention deterministically:** citation precision/recall against gold document
   ids, citations to documents that were never retrieved (fabricated), abstention rate on unanswerable
   questions and false abstention on answerable ones. Both directions matter: a bot that always refuses
   scores 100% on unanswerables.
6. **Run the scorer:**
   ```bash
   python scripts/rag_eval.py --golden assets/golden.example.jsonl --results assets/results.example.jsonl
   python scripts/rag_eval.py --golden golden.jsonl --results run.jsonl --k 5 --min-recall 0.85 \
       --min-faithfulness 0.9 --min-abstention 0.8 --max-false-abstention 0.1 --gate-on lower --json
   ```
   On the example: recall 0.81, faithfulness 6/8, correctness 4/8, abstention on unanswerables 1/2,
   and a failure table that separates the retrieval miss (g03), the citation error (g04), the
   unfaithful number (g05), the multi-hop partial recall (g06), the over-refusal (g07) and the
   hallucinated policy with a fabricated citation (g10).
7. **Report per slice** (question type tags, document source) with intervals. With 10 questions the 95%
   interval on a rate is about ±0.3: say so instead of ranking two systems by a 3-point gap. Compare A vs
   B on the same questions and look at the questions that flipped.
8. **Gate in CI** with the thresholds from step 6; use `--gate-on lower` once the set has 100+ questions
   so a pass means the Wilson lower bound clears the bar.

## Verification
- `rag_eval.py` exits 0 on the release candidate with the agreed gates, and exits 1 on a known-bad run.
- Retrieval and generation numbers are reported separately, per slice, with n and intervals.
- Judge-based rates name the judge model, prompt hash and calibration TPR/TNR.
- Every failing question in the table has an owner bucket (retrieval, generation, citation, abstention).

## Common mistakes
- Reporting only an LLM-judged "faithfulness" average: a faithful answer from the wrong documents is still wrong.
- Using the uncalibrated default judge of an eval library and comparing scores across judge versions.
- Measuring against chunk ids that changed with the last re-chunk.
- No unanswerable questions, or scoring them only for refusal without tracking false abstention.
- Counting a citation as correct because it exists, without checking it was retrieved and is relevant.
- Averaging metrics over only the questions that returned something.

## Security notes
- Include adversarial golden cases (documents with planted instructions, cross-tenant questions) and fail
  the release on any leak; permission tests live in [rag-access-control](../rag-access-control/SKILL.md).
- Retrieved contexts can carry prompt injection aimed at the judge; delimit them as data in judge prompts.
- Eval logs contain user questions and document text: store them with the same access controls as the
  corpus. The script reads local files only and makes no network calls.

## References
- [references/metrics-and-tools.md](references/metrics-and-tools.md): metric definitions, formulas and tool mapping.
- Es et al. (2023), *RAGAS: Automated Evaluation of Retrieval Augmented Generation*; Ragas docs (metric list).
- Saad-Falcon et al. (2023), *ARES*; Järvelin & Kekäläinen (2002) for nDCG.
- Wilson, E. B. (1927), *Probable Inference, the Law of Succession, and Statistical Inference*, JASA.
