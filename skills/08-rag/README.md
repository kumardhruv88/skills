# 08-rag

Retrieval, golden datasets, RAG evaluation and access control.

Available:
- [document-parsing-and-chunking](document-parsing-and-chunking/SKILL.md): pick parsers (licences flagged) and chunking; chunk auditor and a structure-aware reference chunker.
- [embedding-model-selection](embedding-model-selection/SKILL.md): choose an open embedding model on your own data, per language, with paired bootstrap and storage costs.
- [hybrid-retrieval](hybrid-retrieval/SKILL.md): BM25 + dense + RRF/score fusion and reranking; reference BM25, fusion and run scoring.
- [rag-evaluation](rag-evaluation/SKILL.md): retrieval vs generation metrics, citations and abstention, with CI gates.
- [rag-failure-triage](rag-failure-triage/SKILL.md): put each failing question in one pipeline stage; ACL leaks flagged as incidents.
- [rag-access-control](rag-access-control/SKILL.md): tenant isolation and document ACLs before ranking.
- [rag-golden-dataset](rag-golden-dataset/SKILL.md): RAG eval sets with evidence and unanswerable cases.

Claude Code: `/plugin install aiforge-rag --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
