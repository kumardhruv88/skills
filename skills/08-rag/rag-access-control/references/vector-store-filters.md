# Permission filters per vector store

All snippets assume `user` comes from the verified session: `user.tenant`, `user.id`, `user.groups`.
APIs change; check the current docs of the version you run.

## PostgreSQL + pgvector (row-level security)
```sql
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_acl ON chunks USING (
  tenant_id = current_setting('app.tenant_id')
  AND acl_principals && string_to_array(current_setting('app.principals'), ',')
);
-- per request, in the same transaction, as a non-owner role:
SET LOCAL app.tenant_id = 'acme';
SET LOCAL app.principals = 'user:42,group:sales';
SELECT id, text FROM chunks ORDER BY embedding <=> $1 LIMIT 5;
```
RLS makes a forgotten WHERE clause fail closed. Use a role that is not the table owner (owners bypass RLS
unless FORCE is set).

## Qdrant
```python
from qdrant_client import models
flt = models.Filter(must=[
    models.FieldCondition(key="tenant_id", match=models.MatchValue(value=user.tenant)),
    models.FieldCondition(key="acl", match=models.MatchAny(any=[f"user:{user.id}", *user.groups])),
])
client.query_points("chunks", query=vec, query_filter=flt, limit=5)
```
Create payload indexes on `tenant_id` (mark it as tenant index for multitenancy) and `acl`.

## Weaviate (multi-tenancy)
Enable multi-tenancy on the collection; each tenant is a separate shard. Query with
`collection.with_tenant(user.tenant)`, then add a `Filter.by_property("acl").contains_any([...])` for
document ACLs.

## Milvus
Use a `partition_key` field for tenant and a filter expression:
`expr = f'tenant_id == "{t}" and array_contains_any(acl, {principals})'` (build values safely, not from
user text).

## Chroma
Store the allowed principals as an array metadata field (`acl: ["user:alice", "group:finance"]`) and match
**any** of the caller's principals (user id and every group), always together with the tenant:
```python
principals = [f"user:{user.id}"] + [f"group:{g}" for g in user.groups]   # from the auth system, never user text
collection.query(
    query_embeddings=[vec], n_results=5,
    where={"$and": [{"tenant_id": user.tenant},
                    {"$or": [{"acl": {"$contains": p}} for p in principals]}]},
)
```
Array metadata with `$contains` needs a recent Chroma release (2026). On older versions, use one boolean key
per principal and an `$or` over all of them, or one collection per tenant. Note that `$or` needs at least two
conditions in some versions: when there is only one principal, use the single condition directly.

## LanceDB
```python
tbl.search(vec).where(f"tenant_id = '{tenant}'", prefilter=True).limit(5).to_list()
```
`prefilter=True` applies the filter before the vector search. Never build the string from user input.

## Keyword/hybrid
Apply the identical filter in BM25 (e.g. Postgres full-text with the same RLS, OpenSearch/Elasticsearch
`filter` clause) before fusion (RRF). A hybrid system is only as safe as its least-filtered branch.
