# Changelog

All notable changes to AIFORGE are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the library follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html):

- **MAJOR**: a skill is removed or renamed, or the installer, registry or MCP server breaks compatibility.
- **MINOR**: new skills, new domains, new tooling features.
- **PATCH**: fixes to skills, scripts or tooling that change no interface.

Each skill also carries its own `metadata.version`, bumped when that skill changes.

## [Unreleased]

## [1.0.0] - 2026-12-19

First public release: **86 skills in 15 domains**, every one at Bronze tier (lint, security scan, unit-tested
scripts and eval cases), with full OWASP LLM Top 10 and OWASP Agentic Top 10 coverage.

### Added

- **Skills (86)**
  - Skill engineering (3): `skill-authoring`, `skill-security-review`, `skill-evaluation`.
  - Data analytics (5): `ab-test-analysis`, `exploratory-sql-analysis`, `data-profiling-and-quality`,
    `chart-selection`, `dashboard-design`.
  - ML engineering (1): `data-leakage-audit`.
  - Deep learning (3): `gpu-oom-triage`, `loss-divergence-triage`, `training-sanity-checks`.
  - LLMs from scratch (4): `llm-from-scratch-path`, `bpe-tokenizer-training`, `transformer-implementation`,
    `small-gpt-pretraining`.
  - LLM post-training (4): `finetune-or-not`, `sft-dataset-curation`, `lora-qlora-finetuning`,
    `finetune-regression-check`.
  - GPU & distributed (2): `vram-estimation`, `free-gpu-platforms`.
  - Inference & serving (3): `quantization-selection`, `local-inference`, `serving-stack-selection`.
  - RAG (7): `document-parsing-and-chunking`, `embedding-model-selection`, `hybrid-retrieval`,
    `rag-golden-dataset`, `rag-evaluation`, `rag-failure-triage`, `rag-access-control`.
  - Evals (5): `eval-strategy`, `error-analysis`, `golden-dataset-curation`, `llm-as-judge-calibration`,
    `regression-evals-in-ci`.
  - LLMOps & gateways (3): `llm-gateway-setup`, `llm-observability-tracing`, `cost-and-token-budgeting`.
  - AI security (22): threat modelling, prompt and indirect injection, output handling, security gateways,
    MCP audit and hardening, model-file scanning, approval gates, kill switches, multi-agent trust,
    hallucinated dependencies, sandboxing, PII redaction, guardrails, secure agent architecture, excessive
    agency, coding-agent lockdown, red teaming, security evals in CI, unbounded consumption.
  - Agents & MCP (2): `build-mcp-server-python`, `tool-design-for-agents`.
  - Voice agents (11): architecture, latency budget, Pipecat build, STT/TTS selection, VAD and turn-taking,
    multilingual, threat model, audio prompt injection, voice cloning and spoofing, evaluation.
  - Frontend, design & 3D (11): design direction, design systems, accessibility, browser QA, anti-slop review,
    responsive layout, Core Web Vitals, current three.js API, 3D performance budget, streaming chat UI, safe
    LLM output rendering.
- **Installers**: `npx github:kumardhruv88/skills`, `tools/skillctl/install.py` (six agents, project or user
  scope, checksum verification, dependency resolution, safe uninstall), compatible with `npx skills add`.
- **Claude Code plugin marketplace**: one plugin per domain plus `aiforge` with everything.
- **MCP discovery server** (`tools/mcp/aiforge_mcp.py`): `search_skills`, `get_skill`, `list_domains`;
  MCP 2026-07-28 with a fallback for clients that send `initialize`.
- **Quality tooling**: linter, security scanner, registry index with checksums, OWASP coverage report, eval
  harness with uplift and confidence intervals (mock, Ollama and command adapters).
- **Vulnerable fixtures** for security skills: `vuln-rag`, `vuln-output`, `vuln-agent`, `vuln-mcp`,
  `vuln-gateway`, `vuln-voice`.
- **Design Arena**: briefs, Playwright + axe-core scorer, leaderboard aggregation and a self-test.
- **Release process**: `VERSION`, this changelog, `tools/skillctl/release.py` (version checks, reproducible
  zip, SHA256SUMS) and a tag-triggered workflow that publishes signed build-provenance attestations.
- **Docs site** (`tools/skillctl/site.py`): searchable catalogue and one page per skill, static HTML with
  a strict Content-Security-Policy, deployed to GitHub Pages by `.github/workflows/pages.yml`.
- CI on Ubuntu, macOS and Windows with 800+ unit tests.

[Unreleased]: https://github.com/kumardhruv88/skills/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/kumardhruv88/skills/releases/tag/v1.0.0
