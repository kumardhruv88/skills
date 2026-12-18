# Domains 08 + 09 — RAG and Evals (with Golden Datasets)

> The topic teams skip most often: **"how do we know it got better?"** These domains make evaluation the
> default, not an afterthought.

## 1. The golden-dataset workflow (`rag-golden-dataset`, `golden-dataset-curation`)

Research consensus (Microsoft "path to a golden dataset", RAG dataset taxonomy papers, practitioner guides):

```
 corpus + real user queries
        │
        ▼
 1. SEED       collect real queries (logs, support tickets, SMEs); stratify by intent/difficulty/language
 2. SILVER     synthesise extra Q/A from documents (Ragas test-set generation, local LLM via Ollama)
 3. REVIEW     human (SME) review: fix, reject, label "answerable / unanswerable / multi-hop / time-sensitive"
 4. GOLD       versioned file: question, reference answer, source doc IDs + spans, tags, created_at
 5. BASELINE   run pipeline, READ outputs next to ground truth before automating any scoring
 6. AUTOMATE   metrics (retrieval + generation), CI regression gate
 7. REFRESH    drift checks: corpus changes, stale answers, new query clusters → back to step 1
```

Rules the skill enforces:
- ~**100 well-reviewed items** is a reasonable starting size; quality beats quantity.
- Include **unanswerable** questions (the correct behaviour is to abstain) and **adversarial** ones
  (injection inside documents; links to 🛡 `indirect-injection-defense`).
- Include **outdated-version traps** if the corpus contains superseded documents.
- Synthetic sets agree with human sets for *retriever* comparisons but are unreliable for ranking
  *generators*, so keep a human-reviewed core.
- Version the dataset (git + DVC or plain JSONL with a changelog) and never tune on the test split.
- Slice by language 🌐, tenant and intent. Aggregate scores hide regressions.

Schema (JSONL):
```json
{"id":"q-0042","question":"...","reference_answer":"...","source_ids":["doc-17#p3"],
 "answerable":true,"tags":["multi-hop","billing"],"lang":"en","version":"2026-12-18","reviewer":"sme-2"}
```

## 2. RAG skills

| Skill | Judgment it encodes |
|---|---|
| `document-parsing-and-chunking` | Parse first (tables, PDFs, layouts; Docling/Unstructured), then choose chunking by document structure; measure, don't guess |
| `embedding-model-selection` 🌐 | Pick by language and domain using MTEB-style evidence *plus* your golden set; dimension and cost trade-offs |
| `hybrid-retrieval` | BM25 + dense + reciprocal rank fusion; when keyword search wins (codes, IDs, names) |
| `reranking` | Cross-encoder rerankers; top-k budgets; latency cost |
| `rag-evaluation` | Separate **retrieval** metrics (recall@k, MRR, context precision) from **generation** metrics (faithfulness, answer relevance, correctness) |
| `rag-failure-triage` | Symptom → stage: not retrieved? retrieved but ranked low? in context but ignored? hallucinated? |
| `rag-access-control` 🛡 | Filter by ACL *in the retriever*; tenant isolation tests |
| `rag-freshness-and-drift` | Re-index strategy, stale-answer detection, golden-set refresh |
| `multilingual-rag` 🌐 | Cross-lingual embeddings, query translation vs native retrieval, per-language evaluation |

## 3. Eval skills

| Skill | Judgment it encodes |
|---|---|
| `eval-strategy` | What to measure for this product; code-based checks first, LLM judges second, humans for calibration |
| `error-analysis` | Read ~100 traces, open-code failures, cluster into a taxonomy, prioritise by frequency × impact |
| `llm-as-judge-calibration` | Binary pass/fail judges; train/dev/test split of human labels; report **TPR/TNR**; correct the estimated pass rate |
| `synthetic-test-generation` | Dimension-driven generation (persona × intent × difficulty); dedupe; human spot-check |
| `regression-evals-in-ci` | Small, fast suite on every PR (promptfoo/DeepEval); thresholds; flaky-test handling for stochastic outputs |
| `agent-trajectory-evals` | Evaluate tool choice and order, not only the final answer |
| `online-evals-and-feedback` | Production sampling, user feedback signals, guardrail-hit dashboards |
| `benchmark-contamination-check` | n-gram overlap and canary checks before trusting public benchmarks |
| `multilingual-evals` 🌐 | Per-language slices; translation artefacts; native-speaker review |

## 4. Free tooling

Ragas (vibrantlabsai/ragas), DeepEval, promptfoo, Inspect AI, lm-evaluation-harness, Phoenix and Langfuse
(self-hosted), Ollama as local judge/generator. Judges on small local models must be **calibrated**
before use; the skill makes this explicit.
