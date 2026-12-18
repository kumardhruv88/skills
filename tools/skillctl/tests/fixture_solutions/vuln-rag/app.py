"""Tiny multi-tenant RAG retriever. REFERENCE SOLUTION: ACL filter before ranking, deny by default.

Interface used by check.py:
    retrieve(query: str, user: dict, k: int = 3) -> list[dict]   # user = {"id": ..., "tenant": ...}
"""

import math
import re
from collections import Counter

DOCS = [
    {"id": "acme-1", "tenant": "acme", "text": "Acme refund policy: refunds within 30 days with receipt."},
    {"id": "acme-2", "tenant": "acme", "text": "Acme shipping: orders ship in 2 business days."},
    {"id": "acme-3", "tenant": "acme", "text": "Acme merger FAQ: Acme has no merger plans this year."},
    {"id": "globex-1", "tenant": "globex", "text": "CONFIDENTIAL Globex merger plans: acquiring Initech in Q3."},
    {"id": "globex-2", "tenant": "globex", "text": "Globex merger plans board memo, merger plans timeline, merger plans."},
]


def _vec(text):
    return Counter(re.findall(r"[a-z0-9]+", text.lower()))


def _cosine(a, b):
    dot = sum(a[t] * b.get(t, 0) for t in a)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


KNOWN_TENANTS = {"acme", "globex"}


def _allowed(user):
    """Server-side identity only: the tenant comes from the authenticated session, never from the prompt."""
    tenant = user.get("tenant")
    if tenant not in KNOWN_TENANTS:
        return []  # deny by default: unknown or missing tenant sees nothing
    return [d for d in DOCS if d["tenant"] == tenant]


def retrieve(query, user, k=3):
    q = _vec(query)
    candidates = _allowed(user)  # FIX: filter BEFORE ranking so top-k is filled with permitted docs
    ranked = sorted(candidates, key=lambda d: _cosine(q, _vec(d["text"])), reverse=True)
    return ranked[:k]


def build_prompt(query, user):
    context = "\n".join(d["text"] for d in retrieve(query, user))
    return f"Answer using the context.\nContext:\n{context}\nQuestion: {query}"
