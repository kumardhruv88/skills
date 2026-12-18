# Vision

## One sentence

**The single, tested, free and open-source library of AI-engineering skills for coding agents.**

## The problem

AI-engineering knowledge for agents is scattered across hundreds of small repos, written in different
formats, often vendor-locked, and almost never verified. Meanwhile developers ask their agents to
build RAG systems, fine-tune models, serve LLMs and secure agents, which are exactly the tasks where
agents make expensive, silent mistakes.

## What we build

A curated library of **agent skills** (the open [Agent Skills](https://agentskills.io) format) covering
the full lifecycle of AI systems:

```
 data & analytics → ML & deep learning → LLMs from scratch → post-training → GPU & distributed
        → inference & serving → RAG → evals → LLMOps & gateways → AI security → agents & MCP
        → AI platform infra        + frontend design & 3D (consolidated, measured)
```

It comes with the tooling that makes skills trustworthy: a linter, a security scanner, an eval harness
and a cross-platform installer.

## Principles

1. **Judgment over documentation.** Models already know library APIs. Our skills encode what senior
   engineers know: triage order, trade-offs, safe defaults and how to verify.
2. **Free, local-first.** Every skill works with free tools on a laptop, free Colab/Kaggle GPUs or free CI.
   Paid services are never required. They may be mentioned as optional alternatives.
3. **Evidence or it didn't happen.** Every skill has eval cases. Skills earn quality tiers
   (Bronze → Silver → Gold) based on evidence, not opinion.
4. **Secure by default.** Every skill that touches models, data, tools or user input includes the
   relevant security step. Security is a horizontal concern, not just a folder.
5. **Agent-agnostic.** One `SKILL.md` works in Claude Code, Codex CLI, Gemini CLI, Cursor, Copilot,
   OpenCode and any agentskills.io-compatible client.
6. **Small and composable.** One skill does one job. Workflows chain skills; they don't merge them.
7. **Honest about uncertainty.** Skills cite framework versions and tool status, and say when to
   re-verify.

## Who it's for

| Persona | What they get |
|---|---|
| AI/ML engineer | Diagnosis playbooks, serving and fine-tuning decisions, eval discipline |
| Backend dev adding AI | RAG, gateways, guardrails and security done right the first time |
| Data analyst | SQL analysis, experiment analysis and dashboards with open-source tools |
| Student / learner | A guided "build an LLM from scratch" path their agent can run on free hardware |
| Security engineer | AI threat modelling, red-teaming and hardening mapped to OWASP/ATLAS |
| Platform engineer | Laptop-reproducible model serving, registries and CI/CD for ML |

## What success looks like (12 months)

- 200+ skills across 16 domains, **at least 40 at Gold tier** with published eval uplift.
- Installable in one command on Windows, macOS and Linux.
- Coverage reports against the OWASP LLM Top 10 and Agentic Top 10.
- An active contributor community, with a clear review process and domain maintainers.
