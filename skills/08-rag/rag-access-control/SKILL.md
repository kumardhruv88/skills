---
name: rag-access-control
description: Enforce document-level permissions and tenant isolation in RAG so users only retrieve what they are allowed to read - identity from the session not the prompt, ACL metadata captured at ingestion, filtering inside the vector query (pre-filter, not post-filter), deny by default, permission sync and leak tests. Covers pgvector RLS, Qdrant, Weaviate, Milvus, Chroma and LanceDB. Use when building multi-user or multi-tenant RAG, enterprise search or a chatbot over internal documents, or when a user sees content they should not.
license: MIT
compatibility: Stack-agnostic guidance. Examples for free/open-source stores - PostgreSQL + pgvector, Qdrant, Weaviate, Milvus, Chroma, LanceDB. Python 3.10+ to run the fixture check.
metadata:
  domain: 08-rag
  type: playbook
  tier: bronze
  hardware: cpu
  tags: rag,security,access-control,multi-tenant,vector-db,authorization
  owasp-llm: LLM02,LLM08
  owasp-agentic: ASI03
  verified: "2026-12-18"
  version: "0.1.0"
---

# RAG Access Control

The model cannot keep a secret it has been given. If a chunk reaches the context, assume the user can get it
out. So authorisation must happen **in retrieval**, before ranking, using identity the app verified, not
anything the user or the model says.

## When to use
- More than one user, team or customer shares a RAG index or enterprise search.
- Documents come from systems with permissions (Drive, SharePoint, Confluence, Jira, Git, CRM, ticketing).
- Someone reports "the bot showed me a doc I can't open".

## When not to use
- Single-user, all-public corpora: no ACLs needed (still sanitise ingestion against injection).
- Threats from *content* inside allowed documents (instructions in docs): see
  [prompt-injection-defense](../../11-ai-security/prompt-injection-defense/SKILL.md).

## Procedure
1. **Pick the isolation model.**
   - *Hard tenant isolation* (separate customers): one collection/namespace/tenant shard per tenant
     (Weaviate multi-tenancy, Milvus partition key, Qdrant tenant-indexed payload, schema/table per tenant).
     Strongest; a missing filter cannot leak across tenants.
   - *Document ACLs inside a tenant*: store allowed principals (user ids, group ids) on every chunk and filter
     on them.
2. **Capture permissions at ingestion.** For each source document, record `tenant_id`, `acl_principals`
   (users + groups), `source_id`, `source_version`. Every chunk inherits them. A chunk without ACL metadata
   is **not indexed** (deny by default).
3. **Resolve identity server-side.** Get the user id, tenant and group memberships from the authenticated
   session/IdP. Never from the prompt, a request body field the client controls, or the model.
4. **Filter inside the vector query (pre-filter).** Use the store's filtered search so top-k is computed only
   over permitted chunks. Post-filtering top-k results leaks timing/count signals and returns too few results.
   Store-specific snippets: [references/vector-store-filters.md](references/vector-store-filters.md).
5. **Apply the same filter to every retrieval path:** keyword/BM25 index, hybrid search, re-ranker inputs,
   caches (semantic cache keys must include the permission scope), conversation memory, citations/previews,
   and any "related documents" feature.
6. **Sync permission changes.** Re-sync ACLs on a schedule and on change events (webhooks); on removal, delete
   or re-tag chunks quickly. Document the maximum staleness you accept.
7. **Write leak tests** (two tenants, a shared doc, a revoked user, a user with no groups) and run them in CI.
   `fixtures/vuln-rag/` is a runnable example: `python fixtures/vuln-rag/check.py`.

## Verification
- Leak tests pass: no cross-tenant results; revoked users get nothing; unknown/missing tenant gets nothing.
- With k=N and many higher-scoring forbidden docs, the user still receives N permitted docs (proves pre-filter).
- Every retrieval path (vector, keyword, cache, citations) is covered by a test.
- Grepping the retrieval code shows the filter built only from session identity.

## Common mistakes
- Filtering after the LLM answers ("we hide the citation") - the content already reached the model.
- A shared semantic cache that serves user A's answer to user B.
- Trusting a `tenant_id` sent by the client or extracted by the model from the question.
- Forgetting deleted/revoked permissions because ingestion only adds.
- Embedding sensitive fields into chunk text that is then visible regardless of filters (e.g. summaries).

## Security notes
Embeddings are not anonymisation: text can be partially reconstructed from them, so treat vectors with the same
sensitivity as the source text. Log retrieval decisions (user, doc ids, filter) for audit, without logging the
document text itself.

## References
- [references/vector-store-filters.md](references/vector-store-filters.md): filter/isolation snippets per store.
- OWASP LLM08:2025 Vector and Embedding Weaknesses; LLM02:2025 Sensitive Information Disclosure.
