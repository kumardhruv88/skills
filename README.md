# AI Engineering Skills

**The single, tested, free and open-source library of AI-engineering skills for coding agents.**

Works with Claude Code · Codex CLI · Gemini CLI · Cursor · GitHub Copilot · OpenCode · any
[Agent Skills](https://agentskills.io)-compatible agent.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
![Status](https://img.shields.io/badge/status-v0.0%20planning-orange)

---

## Why this exists

AI-engineering knowledge for agents is **scattered** across hundreds of small repos, written in different
formats, often **vendor-locked**, and almost never **verified**. Meanwhile developers ask agents to build RAG
systems, fine-tune models, serve LLMs, build voice agents and secure them. Those are exactly the tasks where
agents make expensive, silent mistakes.

This repo brings that knowledge together in one place, with four rules:

| Rule | Meaning |
|---|---|
| 🧠 **Judgment over docs** | Skills encode diagnosis, trade-offs and verification, not API docs the model already knows |
| 🆓 **Free and local-first** | Laptop, free Colab/Kaggle GPU or free CI. Nothing paid is ever required |
| 📏 **Evidence or it didn't happen** | Every skill ships evals; tiers (🥉🥈🥇) are earned by measured uplift |
| 🛡 **Secure by default** | Every skill that touches models, data, tools or input includes security steps mapped to OWASP/ATLAS |

## What's inside (planned: 16 domains, ~215 skills)

| # | Domain | Highlights |
|---|---|---|
| 00 | Skill engineering | Author, evaluate and security-review skills |
| 01 | Data analytics & dashboards | A/B tests done right, metric definitions, honest dashboards (DuckDB, Evidence, Metabase, Superset) |
| 02 | ML engineering | Leakage audits, baselines, error analysis, MLflow |
| 03 | Deep learning | **Diagnostics**: NaN loss, GPU OOM, training sanity checks |
| 04 | LLMs from scratch | **Build your own LLM** on free hardware: tokenizer → transformer → pretraining → eval |
| 05 | LLM post-training | LoRA/QLoRA on a free T4, DPO, GRPO, regression checks |
| 06 | GPU & distributed | VRAM estimation, parallelism strategy, profiling |
| 07 | Inference & serving | Serving-stack and quantisation decisions, load testing |
| 08 | RAG | **Golden datasets**, hybrid retrieval, failure triage, access control |
| 09 | Evals | Error analysis, **LLM-judge calibration**, CI regression evals |
| 10 | LLMOps & gateways | **Self-hosted LLM gateways**, tracing, cost budgets |
| 11 | 🛡 **AI security** (flagship) | Threat modelling, prompt injection, agents & MCP, supply chain, **security gateways**, red teaming; mapped to OWASP LLM 2025, OWASP Agentic 2026, MITRE ATLAS |
| 12 | Agents & MCP | Build MCP servers, tool design, memory, orchestration |
| 13 | 🎙 **Voice agents** | Pipelines (Pipecat/LiveKit), turn-taking, telephony, **multilingual**, **voice security** |
| 14 | AI platform infra | Local Kubernetes serving, registries, CI/CD for ML |
| 15 | 🎨 **Frontend design & 3D** | Best-of consolidation of the most-starred design skills, **measured in the Design Arena** |

Full backlog: **[docs/CATALOG.md](docs/CATALOG.md)**

## What makes it different

- **🛡 Full-lifecycle AI security.** Model, data, RAG, tools/MCP, agents, gateway, supply chain, coding agents
  and voice. Built on frontier-lab patterns (DeepMind CaMeL, Meta's *Agents Rule of Two*, prompt-injection
  design patterns) and the OWASP and MITRE frameworks. → [docs/domains/ai-security.md](docs/domains/ai-security.md)
- **🎙 Voice agents end to end.** Almost no agent skills cover voice today. →
  [docs/domains/voice-agents.md](docs/domains/voice-agents.md)
- **📊 The topics teams skip.** Golden datasets, judge calibration, security gateways, output handling,
  denial-of-wallet, model-file supply chain. → [docs/domains/rag-and-evals.md](docs/domains/rag-and-evals.md)
- **🎨 Design Arena.** The same website briefs built with no skill, with upstream skills and with ours, then
  scored by Playwright + axe-core + Lighthouse + human votes. →
  [docs/domains/frontend-and-3d.md](docs/domains/frontend-and-3d.md)

## Install (lands in v0.1)

```bash
# Any of ~40 agents, via the open skills CLI
npx skills add kumardhruv88/skills

# Cross-platform installer (Windows / macOS / Linux, Python stdlib only)
python tools/skillctl/install.py --agent claude --pack 11-ai-security

# Or copy any folder from skills/ into your agent's skills directory
```

## Documentation

| Read | For |
|---|---|
| [Vision](docs/VISION.md) · [Scope](docs/SCOPE.md) · [Roadmap](docs/ROADMAP.md) | What and why |
| [Skill format](docs/SKILL-FORMAT.md) · [Quality bar](docs/QUALITY.md) · [Architecture](docs/ARCHITECTURE.md) | How |
| [How agentic IDEs work](docs/learning/how-agentic-ides-work.md) | Learning: agent loop, skills, MCP, hooks |
| [Research](docs/research/) | Evidence: landscape, gaps, AI security, frontier labs, voice, frontend |
| [ADRs](docs/adr/) | Key decisions |

## Roadmap at a glance

| Version | Milestone |
|---|---|
| v0.1 | Tooling (lint/scan/install) + first frontend skills + **first Design Arena run on a simple website** |
| v0.2 | 🛡 AI-security flagship batch + golden-dataset/eval skills + eval harness → 25 skills |
| v0.3 | 🎙 Voice agents + LLMOps gateways |
| v0.4 | Training diagnostics, GPU, serving, build-your-own-LLM path |
| v0.5 | Breadth, public arena leaderboard, MCP discovery server, docs site |
| v1.0 | All P0 skills, ≥ 40 Gold, full OWASP LLM + Agentic coverage |

## Contributing

Every skill in the catalogue is an open task. Start with [CONTRIBUTING.md](CONTRIBUTING.md), open a
**Skill proposal** issue, and use the [template](templates/skill/). Security issues go through
[SECURITY.md](SECURITY.md).

## Acknowledgements

Built on the shoulders of the open Agent Skills ecosystem. Where we adapt MIT/Apache-licensed work, upstream
authors are credited in [NOTICE.md](NOTICE.md); repos we link to are listed in
[registry/external.yaml](registry/external.yaml).

## License

[MIT](LICENSE)
