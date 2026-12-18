# Scope: What We Build, and What We Don't

A focused project beats a big pile. This document is the filter every skill proposal goes through.

## In scope

The **lifecycle of building AI and data systems**, plus a consolidated **frontend design & 3D** pack
(the most fragmented skill category on GitHub, and the pilot for our Design Arena benchmark):

| # | Domain | Folder |
|---|---|---|
| 00 | Skill engineering (meta) | `skills/00-meta/` |
| 01 | Data analytics & dashboards | `skills/01-data-analytics/` |
| 02 | ML engineering (classical) | `skills/02-ml-engineering/` |
| 03 | Deep learning | `skills/03-deep-learning/` |
| 04 | LLMs from scratch | `skills/04-llm-from-scratch/` |
| 05 | LLM post-training | `skills/05-llm-post-training/` |
| 06 | GPU & distributed training | `skills/06-gpu-distributed/` |
| 07 | Inference & serving | `skills/07-inference-serving/` |
| 08 | RAG | `skills/08-rag/` |
| 09 | Evals | `skills/09-evals/` |
| 10 | LLMOps & gateways | `skills/10-llmops-gateways/` |
| 11 | **AI security** (flagship) | `skills/11-ai-security/` |
| 12 | Agents & MCP | `skills/12-agents-mcp/` |
| 13 | **Voice agents** | `skills/13-voice-agents/` |
| 14 | AI platform infrastructure | `skills/14-ai-platform/` |
| 15 | **Frontend design & 3D** (consolidated + measured) | `skills/15-frontend-design-3d/` |

Cross-cutting tags (not folders): `multilingual`, `security`, `cost`, `free-gpu`, `cpu-only`.

## The inclusion test

A skill is accepted only if **all** of the following are true:

1. **In a listed domain.** It helps build, train, serve, evaluate, secure or operate AI or data systems, or
   it belongs to the frontend design & 3D pack (domain 15).
2. **Judgment, not just API.** It encodes decisions, ordering, diagnosis or verification that a strong model
   would not reliably do on its own. "How to call function X" alone is rejected.
3. **Free to run.** It completes using free/open-source tools on a laptop, free Colab/Kaggle GPU, or free CI.
   Paid services may appear only as *optional* alternatives.
4. **Verifiable.** It ships with at least one eval case with an objective or rubric-based check.
5. **Single job.** It does one thing. Larger flows are built by chaining skills in a workflow.
6. **Safe.** It contains no instructions for attacking systems the user doesn't own, and no secret harvesting.

## Out of scope

| Excluded | Why | Go here instead |
|---|---|---|
| General SDLC workflows (TDD, planning, code review) | Saturated, done well elsewhere | obra/superpowers, mattpocock/skills |
| Frontend skills that duplicate the consolidated pack, or need paid design services | Covered by domain 15 / not free | `skills/15-frontend-design-3d/` |
| Slides, presentation decks, games | Out of domain | zarazhangrui/frontend-slides, gamedev-skills |
| Generic backend/DevOps not specific to AI | Saturated | addyosmani/agent-skills, wshobson/agents |
| Vendor-locked managed ML (SageMaker, Vertex, Bedrock, Azure ML) | Paid; violates the free principle | Vendor repos |
| Library API dumps | Models already know APIs; documentation goes stale | Official docs, Orchestra-Research |
| Offensive tooling against third parties, malware, evasion | Unsafe | Not applicable |
| General cybersecurity (network pentest, SOC) | Out of domain | mukul975/Anthropic-Cybersecurity-Skills |
| Prompt libraries / "act as X" prompts | Not skills | Not applicable |
| Marketing, sales, productivity | Out of domain | Not applicable |
| Legal advice | Liability | Governance skills produce engineering artefacts only |

## Grey areas (decided case by case)

- **Paid API with a free tier** (e.g. a hosted LLM): allowed only if a fully local path exists in the same skill.
- **Telephony** costs money for real phone numbers. Skills must offer a free WebRTC/softphone path first.
- **Open-weight models with non-OSI licences** (e.g. Llama Guard): allowed; the skill must state the licence.
- **Hardware-specific** (NVIDIA-only kernels): allowed if a free-GPU path (Colab T4 / Kaggle) is documented.
- **Consolidating external skills**: allowed only with a compatible licence and attribution, or as a link in
  the external index (see [ADR-0005](adr/0005-consolidation-and-attribution.md)).
