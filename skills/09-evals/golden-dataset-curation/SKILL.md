---
name: golden-dataset-curation
description: Build and maintain a golden evaluation dataset for an LLM, RAG or agent feature - sourcing real cases, writing reference answers or pass criteria with domain experts, covering slices and adversarial/negative cases, avoiding leakage and duplicates, removing PII, sizing for statistical confidence, versioning, and validating with a script. Use when the user needs an eval set, test set or benchmark for an AI feature, asks how many examples they need, wants to measure prompt/model changes, or has eval scores they don't trust.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/validate_golden.py. Dataset format is plain JSONL usable by promptfoo, Ragas, DeepEval, Inspect or custom harnesses (all free).
metadata:
  domain: 09-evals
  type: playbook
  tier: bronze
  hardware: cpu
  tags: evals,golden-dataset,test-set,llm,rag,quality,data
  verified: "2026-12-18"
  version: "0.1.0"
---

# Golden Dataset Curation

Every eval score is only as good as the dataset under it. A golden set is a **versioned, reviewed set of
real-looking inputs with an agreed definition of a good output**, sliced so you can see where the system
fails. Fifty well-chosen cases beat five thousand synthetic ones nobody has read.

## When to use
- Before changing prompts, models, retrieval or tools in an AI feature (you need a baseline).
- An eval score went up but users say it got worse (the set doesn't represent real use).
- Someone asks "how many test cases do we need?" or "is this benchmark good enough?".

## When not to use
- RAG-specific fields (contexts, relevant doc ids, unanswerable questions): start here, then follow
  [rag-golden-dataset](../../08-rag/rag-golden-dataset/SKILL.md).
- Calibrating an LLM judge that grades the set: [llm-as-judge-calibration](../llm-as-judge-calibration/SKILL.md).

## Procedure
1. **Define the task and what "good" means** in one page with the product owner: success criteria, failure
   modes that matter (wrong facts, unsafe actions, tone, format), and who decides disputes.
2. **Source real inputs first:** anonymised production logs, support tickets, search queries, user research.
   Sample across time and user types; don't cherry-pick. Add synthetic cases only to fill gaps you can name,
   and label them `source: synthetic`.
3. **Design slices** (tags) up front: happy path, edge cases, adversarial/red-team, out-of-scope, each
   important user segment, each language 🌐. Aim for 30+ cases per slice you plan to report on.
4. **Write the expected outcome per case:** a reference answer (`expected`) when there is one right answer,
   otherwise pass criteria (`expected_behavior`) a grader can apply. Have a domain expert write or review them;
   record disagreements and fix the guidelines, not just the case.
5. **Remove PII and secrets.** Replace with consistent fakes (`@example.com`, test card numbers). The
   validator flags common patterns, not all.
6. **Split and freeze:** `dev` for iterating on prompts, `test` for decisions. Never tune on `test`. Record
   dataset version (git tag or content hash) with every result.
7. **Validate** with the script; fix all errors, review warnings:
   ```bash
   python scripts/validate_golden.py golden.jsonl            # add --rag for RAG sets
   ```
   Format: [assets/golden.example.jsonl](assets/golden.example.jsonl).
8. **Size for the decision you need to make.** For a pass rate around 80%, ±5 points at 95% confidence needs
   ~250 cases; ±10 points needs ~60. See [references/sizing-and-maintenance.md](references/sizing-and-maintenance.md).
9. **Maintain:** add every production failure as a new case (with the fix's PR), review a sample quarterly,
   retire cases that no longer reflect the product, and bump the version.

## Verification
- `validate_golden.py` exits 0; warnings reviewed and either fixed or accepted in the dataset README.
- Every reported slice has enough cases for the confidence interval you quote.
- A second person can grade 20 random cases using only the `expected`/`expected_behavior` text and agrees
  with the first grader on at least ~85% of them.
- Results files record the dataset version.

## Common mistakes
- Generating the whole set with the same model you are evaluating (it grades its own blind spots as fine).
- Only happy paths: no adversarial, out-of-scope or "should refuse" cases.
- Leakage: the same or near-identical case in dev and test, or in few-shot examples in the prompt.
- Reporting one average that hides a failing slice.
- Never updating the set, so it measures last year's product.

## Security notes
Golden sets built from production data are sensitive: anonymise before committing, restrict access, and keep
adversarial prompts clearly labelled so nobody pastes them into production systems. The script only reads files.

## References
- [references/sizing-and-maintenance.md](references/sizing-and-maintenance.md): sample sizes, confidence intervals, schema, lifecycle.
- Hamel Husain, *Your AI product needs evals*; Shankar et al., *Who validates the validators?* (2024);
  Anthropic and OpenAI eval-design guides.
