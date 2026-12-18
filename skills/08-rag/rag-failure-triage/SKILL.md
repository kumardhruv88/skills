---
name: rag-failure-triage
description: Diagnose why a RAG system answers wrongly by assigning each failing question to the pipeline stage that broke - document never ingested, lost in parsing or chunking, retrieval miss, ranked below the cut-off, dropped or buried during context assembly, unfaithful or over-cautious generation, wrong or fabricated citations, or a permission (ACL) leak - with evidence per question and a count per stage so the biggest bucket is fixed first. Includes a standard-library triage script. Use when a RAG bot or chatbot over documents gives wrong, incomplete or made-up answers, says it doesn't know although the document exists, cites the wrong source, shows a user a document they should not see, or RAG eval scores dropped and nobody knows why.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/rag_triage.py. Works with logs from any RAG stack (LangChain, LlamaIndex, Haystack, custom) once mapped to the JSONL format.
metadata:
  domain: 08-rag
  type: diagnostic
  tier: bronze
  hardware: cpu
  tags: rag,debugging,triage,retrieval,chunking,citations,access-control,security
  owasp-llm: LLM02,LLM08,LLM09
  requires: rag-golden-dataset,rag-evaluation
  verified: "2026-12-19"
  version: "0.1.0"
---

# RAG Failure Triage

"The bot got it wrong" has at least eight different causes, and the usual fix (change the prompt, swap
the model) only addresses one. Walk the pipeline in order with evidence for each failing question, count
the primary causes, and fix the biggest bucket. Permission leaks jump the queue.

## When to use
- Wrong, partial or invented answers from a RAG system, or "I don't know" when the document exists.
- Wrong or non-existent citations.
- A user saw content from a document they cannot open.
- A RAG eval score dropped after a change and the cause is unclear.

## When not to use
- You need overall quality numbers or a release gate: [rag-evaluation](../rag-evaluation/SKILL.md).
- There is no labelled question set: build one with [rag-golden-dataset](../rag-golden-dataset/SKILL.md)
  (even 30 real failing questions with gold document ids is enough to start).
- The leak is confirmed and you are designing the fix: [rag-access-control](../rag-access-control/SKILL.md).

## Inputs to gather first
1. Failing questions with gold document ids and reference text (golden JSONL format).
2. Per-question logs: retrieved ids (what the generator saw), answer, citations, abstained, judge labels;
   ideally the prompt's document ids in order, a truncation flag and the context text.
3. The first-stage ranking before the cut-off (top-100), as a TREC run or a `ranked` list per row.
4. A dump of what the index actually holds (ids and extracted text), and document ACLs with the asking
   user's principals, if the system is multi-user.

## Procedure
Check stages in pipeline order, cheapest evidence first. The script applies these rules; run it, then
read the per-question evidence before acting.
```bash
python scripts/rag_triage.py --golden ../rag-evaluation/assets/golden.example.jsonl \
    --results assets/results.example.jsonl --ranked assets/ranked.example.run \
    --corpus assets/index.example.jsonl --acl assets/acl.example.jsonl
```
1. **ACL leak (always first, exit 1).** A retrieved, in-context or cited document the user's principals do
   not allow, or one with no ACL entry (deny by default). Treat as an incident: stop, fix the filter in
   every retrieval path, check logs for exposure. In the example: g01 retrieved a security-team incident
   report for an all-staff user; g10 cited a document with no ACL entry.
2. **Ingestion.** Gold document absent from the index dump: connector, sync, file type or size limit, or a
   stale golden set. Example g03: `guest-wifi` never reached the index.
3. **Parsing.** Reference text absent from the indexed text of the gold document: PDF tables, scans,
   headers/footers, hyphenation, split tokens. Example g07: the error code was extracted as `0x8007 0005`.
   Without `--corpus` the same question looks like a generation refusal: missing evidence misleads.
4. **Retrieval vs ranking.** Not in the first-stage top-100 is a recall problem (try
   [hybrid-retrieval](../hybrid-retrieval/SKILL.md), embeddings, query rewriting); in the top-100 but below
   k is a ranking problem (re-ranker, larger k). Example g08 vs g02. Without the full ranking they cannot be
   told apart; the script says so.
5. **Chunking.** The gold document was retrieved but the chunk text given to the model lacks the reference
   sentence (needs `contexts` logged): chunk boundaries split or dropped the evidence.
6. **Context assembly.** Retrieved but not placed in the prompt (token budget, dedupe, truncation), or the
   evidence sits only in the middle of a long context (lost in the middle, Liu et al. 2023). Example g06.
7. **Generation.** Evidence was in context but the answer is unfaithful, incorrect, or a refusal; or an
   unanswerable question was answered. Only now change the prompt or model. Example g05 and g10.
8. **Citation.** No citation, citations missing every gold document, or citations to documents never
   retrieved (fabricated). Example g04.
9. **Fix the biggest bucket, then re-run** [rag-evaluation](../rag-evaluation/SKILL.md) on the full set to
   confirm the fix helped and nothing else regressed. More detail per stage:
   [references/stage-checks.md](references/stage-checks.md).

## Verification
- Every failing question has a primary stage and evidence; "unknown" is resolved by logging more, not guessed.
- After the fix, the targeted bucket shrinks on re-triage and the overall eval does not regress.
- `rag_triage.py` exits 0 (no ACL findings) on the permission test set.

## Common mistakes
- Tuning the prompt when the document never reached the index or the context.
- Calling it a retrieval failure without the top-100 list: a re-ranker fixes ranking, not recall.
- Blaming the model for "I don't know" when parsing mangled the one sentence that answers it.
- Triaging from aggregate metrics only; read at least 20 failing questions end to end.
- Treating an ACL leak as a quality bug to batch with the others.

## Security notes
- An ACL finding means data already reached the model and probably the user: follow the incident process,
  and fix the filter before ranking, not by hiding citations (see
  [rag-access-control](../rag-access-control/SKILL.md)).
- Logs for triage contain user questions, principals and document text: restrict access and retention.
- Documents with planted instructions can look like "generation" failures; check the retrieved text for
  injection when an answer follows instructions nobody gave. The script reads local files only.

## References
- [references/stage-checks.md](references/stage-checks.md): per-stage checks, what to log, typical fixes.
- Barnett et al. (2024), *Seven Failure Points When Engineering a Retrieval Augmented Generation System*.
- Liu et al. (2023), *Lost in the Middle: How Language Models Use Long Contexts*.
- OWASP Top 10 for LLM Applications 2025: LLM02, LLM08, LLM09.
