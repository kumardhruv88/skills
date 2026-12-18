# ADR-0006: Security as a horizontal concern

- Status: Accepted
- Date: 2026-12-18

## Context
AI security failures usually happen in non-security code: a RAG retriever without ACLs, a chat UI rendering
raw HTML, an agent with over-scoped tools. A security folder alone would not prevent them.

## Decision
- Domain 11 holds dedicated security skills.
- **Every** skill that touches models, data, tools or user input must include a "Security notes" section
  linking to the relevant domain-11 skill.
- Security skills map to OWASP LLM 2025, OWASP Agentic 2026 and MITRE ATLAS IDs in `metadata`.
- Testing skills are defensive and require an authorisation/scope gate.
- The library secures itself: every PR is scanned and the installer verifies checksums.

## Consequences
- Reviewers check security notes in every domain.
- Coverage of OWASP IDs is measurable and reported.
