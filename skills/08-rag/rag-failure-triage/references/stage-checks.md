# Stage checks: what to log, how to confirm, typical fixes

| Stage | Log this | Confirm by hand | Typical fixes |
|---|---|---|---|
| ACL leak | user principals, retrieved/in-context/cited ids, document ACLs | Re-run the query as the user with the filter printed | Filter inside each retriever (vector, BM25, cache, re-ranker input); deny docs without ACL metadata |
| Ingestion | index dump of document ids + versions | Search the index for the document id | Fix connector auth/limits, file-type support, deletion sync; refresh the golden set if the corpus changed |
| Parsing | extracted text per document | Grep the extracted text for the reference sentence | Better parser for PDFs/tables, OCR for scans, strip headers/footers, fix hyphenation |
| Retrieval | first-stage top-100 ids per query | Is any gold doc in the top-100? | Hybrid BM25 + dense, better embeddings, query rewriting fused with the original query, metadata boosts |
| Ranking | first-stage ranks and the cut-off k | Gold doc rank > k | Cross-encoder re-ranker over top 20-100, larger k, fusion tuning |
| Chunking | chunk text given to the model | Reference sentence split across chunks or missing | Structure-aware splitting (headings, tables), overlap, parent-document retrieval |
| Context assembly | prompt document ids in order, token counts, truncation flag | Gold doc dropped, truncated, or mid-context | Budget per document, dedupe near-duplicates, put strongest evidence first/last, fewer but better chunks |
| Generation | answer, judge labels, prompt version | Evidence present yet answer wrong or refused | Instruct to answer only from context and abstain otherwise, few-shot examples, stronger model, lower temperature |
| Citation | cited ids | Cited ids not retrieved or not relevant | Restrict citations to retrieved ids, verify post-generation, cite per sentence |

## Rule details in `rag_triage.py`

- The primary stage is the earliest stage that applies, because an upstream failure makes downstream
  checks meaningless (a model cannot cite a document that was never indexed). ACL leaks override everything.
- Parsing and chunking checks match normalised text (case-folded words) of `reference_contexts`; a
  paraphrased reference context will look "lost". Quote reference contexts verbatim from the corpus, as
  rag-golden-dataset requires.
- "Lost in the middle" is flagged only when the context has 6+ documents, the answer failed, and every
  gold document sits outside the first two and last two positions. It is a hypothesis to test (reorder and
  re-run), not proof.
- Without `abstained` in the logs, a refusal-phrase heuristic is used; log the pipeline's own decision.
