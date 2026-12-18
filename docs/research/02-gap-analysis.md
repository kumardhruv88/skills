# 02 — Gap Analysis: What Is Missing and What We Will Build

## 1. Problem statement

Developers using agentic IDEs to build **AI systems** (RAG apps, fine-tuned models, LLM services,
agents, data products) get weak help from their agents in exactly the places that matter most:

| Where agents fail today | Typical symptom |
|---|---|
| Diagnosis | "Loss is NaN": the agent changes random hyper-parameters instead of running a triage procedure |
| Trade-off decisions | Picks vLLM for a laptop, or LoRA rank 256 for 500 examples |
| Evaluation | Declares a RAG pipeline "improved" with no golden dataset and no metric |
| Security | Wires user input straight into tools, ships no output encoding, and trusts MCP tool descriptions |
| Cost / resources | Has no VRAM estimate, no token budget and no rate limits; the first run OOMs or the bill spikes |
| Free-tier reality | Assumes A100s, paid APIs and managed cloud services the developer doesn't have |

Existing skills are **scattered** (dozens of repos), **inconsistent** (formats, voices, assumptions),
**unverified** (no evidence they improve outcomes), and often **vendor-locked**.

## 2. Gap matrix

Legend: ● well covered, ◐ partial, ○ missing or weak. "Best existing" names the strongest repo we found.

| Domain | Best existing | Coverage | Our opportunity |
|---|---|---|---|
| General SDLC workflows | superpowers, mattpocock | ● | **Out of scope** |
| Frontend / React / design | ui-ux-pro-max, taste-skill, vercel-labs | ● but fragmented, unmeasured | **Consolidate + measure** (domain 15, Design Arena; see [06](06-frontend-design-skills.md)) |
| Library how-tos (vLLM, DeepSpeed…) | Orchestra | ● | Do not duplicate; link instead |
| Training **diagnosis** (NaN, OOM, divergence) | — | ○ | Triage playbooks |
| VRAM / compute budgeting | scattered | ○ | Calculators + decision skills |
| Build-an-LLM-from-scratch path | rasbt / karpathy (not skills) | ◐ | Turn proven curricula into agent-executable skills on free hardware |
| Fine-tuning on free GPUs | unsloth-buddy, HF (paid jobs) | ◐ | Colab/Kaggle-first post-training skills |
| **RAG golden datasets** | evals-skills (partial) | ○ | Silver → gold dataset workflow with human review |
| RAG evaluation & failure triage | evals-skills | ◐ | Retrieval vs generation diagnosis |
| LLM-as-judge calibration | evals-skills | ◐ | Calibrate against human labels (TPR/TNR) |
| **LLM gateways** (routing, budgets, keys) | — | ○ | Self-hosted LiteLLM/Portkey gateway skills |
| **LLM security gateway** (guardrails at the edge) | — | ○ | Defence-in-depth gateway pattern |
| Observability (OTel GenAI, Langfuse, Phoenix) | vendor skills | ◐ | Vendor-neutral tracing skills |
| **AI security (full lifecycle)** | small repos | ○/◐ | Flagship domain (see §4) |
| MCP server building + hardening | scattered | ◐ | Build *and* secure MCP servers |
| Data analytics (SQL, A/B tests, dashboards) | scattered single skills | ◐ | Open-source analytics stack (DuckDB, Evidence, Metabase, Superset, Streamlit) |
| Classical ML hygiene (leakage, baselines) | — | ○ | Judgment skills |
| AI platform infra (k8s serving, registries) | DevOps repos | ◐ | Laptop-reproducible (kind, Docker) |
| Skill quality + skill security | tools only | ○ | Meta-skills + CI harness |

## 3. Topics developers usually ignore (and agents never raise)

These are the topics this project will push into every relevant workflow, because they cause
real production incidents:

1. **Golden datasets.** Teams "vibe-check" RAG. Without a versioned golden set, regressions go unseen.
2. **Judge calibration.** An uncalibrated LLM-as-judge is just a second opinion. It needs agreement numbers.
3. **Security gateways.** API keys get pasted into apps, with no per-user quotas and no central PII redaction.
4. **Output handling.** LLM output gets rendered as HTML or run as SQL/shell (OWASP LLM05).
5. **Excessive agency.** Agents and MCP tools are given write and delete scopes "just in case" (LLM06, ASI02/ASI03).
6. **Indirect prompt injection.** Retrieved documents, web pages, emails and tool results carry instructions.
7. **Model-file supply chain.** Loading untrusted pickle checkpoints can execute arbitrary code.
8. **Unbounded consumption.** There are no max-token or recursion limits and no cost alarms (LLM10).
9. **Eval drift.** Golden sets go stale as the corpus and the users change.
10. **Reproducibility.** Runs have no seed control, no data versioning and no environment lockfile.
11. **Data leakage in ML.** Target leakage and split contamination inflate offline metrics.
12. **Skill and plugin supply chain.** A third-party `SKILL.md` can itself carry an injection payload.

## 4. Why AI security is the flagship

- The OWASP GenAI Security Project now maintains **three** separate top-10 lists (LLM apps 2025,
  Agentic Applications 2026, MCP). The attack surface is expanding faster than developer knowledge.
- Coding agents themselves are being attacked. Published research (2025–2026) shows sandbox escapes and
  secret exfiltration across major agentic IDEs.
- Regulation is arriving (EU AI Act phased obligations, NIST AI RMF / AI 600-1, ISO/IEC 42001). Teams
  need engineering-level controls that map to those frameworks.
- The free open-source tooling is strong (garak, PyRIT, promptfoo, NeMo Guardrails, Presidio,
  modelscan, agent-scan), but **knowing which tool to use, when and how** is the missing layer.
  That layer is exactly what skills provide.

## 5. Positioning statement

> **The one tested, free, open-source library of AI-engineering skills for coding agents.**
> It covers the full lifecycle of building AI systems: data → training → serving → evaluation →
> security → operations. The skills encode engineering judgment rather than API docs, run on free
> hardware, and each one is backed by an eval showing that it helps.

## 6. Explicit non-goals (summary; see [SCOPE.md](../SCOPE.md))

- No general web or app development skills (frontend *design* is the exception: consolidated in domain 15).
- No vendor-locked or paid-only workflows (managed cloud ML platforms, paid APIs required).
- No "awesome list". We author and verify skills; we do not just link to them.
- No offensive tooling aimed at systems the user does not own.
