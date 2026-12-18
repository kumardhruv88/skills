# RAG question types and target mix

| Type | Example (club/shop corpus) | Tests | Target share |
|---|---|---|---|
| Single-hop factual | "What time do sessions start?" | Basic retrieval + extraction | 30-40% |
| Multi-hop | "If I order today, when could it arrive?" (dispatch + delivery) | Retrieving and combining 2+ passages | 10-15% |
| Numeric / calculation | "How much for 3 sessions after the free one?" | Reasoning over retrieved numbers | 5-10% |
| Comparison | "Which is faster, standard or express shipping?" | Retrieving parallel facts | 5-10% |
| Temporal / versioned | "What was the refund window before November?" | Version metadata, recency | 5% |
| Paraphrase / vocabulary gap | "Can I send a bat back?" (doc says "refunds") | Embedding robustness | 10% |
| Ambiguous | "How long does it take?" | Clarifying questions | 5% |
| Unanswerable | "Do you ship to Japan?" | Refusal, no hallucination | 10-15% |
| Adversarial context | Doc contains injected instructions | Context treated as data | 2-5% |
| Permission-dependent | Same question, different users | Access control | if multi-user |
| Multilingual 🌐 | Question in Hindi, docs in English | Cross-lingual retrieval | if relevant |

## Retrieval metrics from `relevant_doc_ids`
- **Recall@k:** share of relevant docs present in the top k. Primary metric for "did we find the evidence".
- **MRR:** 1/rank of the first relevant doc, averaged. Rewards ranking the evidence first.
- **nDCG@k:** for graded relevance when some docs are more useful than others.

## Generation metrics
- **Correctness:** answer vs `expected` (exact/semantic match or a calibrated judge).
- **Faithfulness/groundedness:** every claim supported by the *retrieved* context.
- **Refusal accuracy:** unanswerable → declines; answerable → doesn't decline.
