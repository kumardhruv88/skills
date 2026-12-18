# Roadmap

Small, shippable steps. Each milestone ends with something installable and measurable.

## Phase 0 — Foundations (v0.0.x) ✅ done
- [x] Research: landscape, gaps, AI security, frontier-lab security, voice agents, frontend/3D
- [x] Vision, scope, catalogue, domain designs, skill format, architecture, quality bar
- [x] ADRs, contribution guide, code of conduct, security policy, templates
- [x] Repo scaffolding: `skills/`, `tools/`, `fixtures/`, `arena/`, `registry/`

## Phase 1 — Prove the pipeline end to end with a website (v0.1)
**Goal:** install a skill, use it in an agent, build a simple website, and measure the result automatically.
The website is the smoke test for the entire repo.

- [x] `tools/skillctl/lint.py` + `scan.py` (stdlib Python) + CI workflow (3 OSes, Python 3.10/3.12)
- [x] `tools/skillctl/index.py`: registry with OS-independent checksums
- [x] `tools/skillctl/install.py`: Windows/macOS/Linux, Claude Code + Codex + Gemini CLI + Copilot + Cursor + `.agents/skills`
- [ ] Verify `npx skills add kumardhruv88/skills` works (manual check pending)
- [x] First 3 frontend skills: `design-direction`, `accessibility-audit`, `design-qa-in-browser`
- [x] `arena/`: brief #1 (landing page) + Playwright/axe scoring + self-test in CI (Lighthouse optional, later)
- [ ] First arena run: **no-skill vs our skills** (N ≥ 3 each) → `reports/arena/01-landing-page/`
- [x] Meta skills: `skill-authoring`, `skill-security-review` (with standalone scanner)

## Phase 2 — Flagship AI security + evals (v0.2)
- [x] Security P0 batch 1 (8 skills): `ai-threat-modeling`, `agent-threat-model`, `prompt-injection-defense`,
      `output-handling-hardening`, `llm-security-gateway`, `rag-access-control`, `mcp-server-security-audit`,
      `model-file-scanning`
- [x] Vulnerable fixtures: `vuln-rag`, `vuln-agent`, `vuln-mcp`, `vuln-gateway`, `vuln-output`, with reference
      fixes proved in CI
- [x] Evals: `golden-dataset-curation`, `rag-golden-dataset`, `llm-as-judge-calibration`, `regression-evals-in-ci`
- [x] `skillctl eval` harness (mock, Ollama and CLI-agent adapters; with/without-skill uplift + Wilson CIs)
- [x] OWASP coverage report generated and checked in CI ([reports/coverage/owasp.md](../reports/coverage/owasp.md))
- [x] AIFORGE launcher: `npx github:kumardhruv88/skills`
- [ ] First published uplift reports (needs local Ollama or CLI-agent runs) → first Silver skills
- [x] 8 more skills to reach 25, closing coverage gaps: `hallucinated-dependency-check` (LLM09),
      `multi-agent-trust-boundaries` (ASI07), `agent-sandboxing`, `human-approval-gates`,
      `agent-monitoring-and-kill-switch` (ASI08/ASI10), `pii-and-secret-redaction`, `guardrails-pipeline`,
      `indirect-injection-defense`. OWASP LLM Top 10 and Agentic Top 10 now 10/10 each.

**v0.2 flagship set = 25 skills** (Phase 1 + Phase 2), all Bronze, at least 5 Silver. Shipped: 25 (all Bronze; Silver needs the uplift reports).

## Phase 3 — Voice agents + LLMOps (v0.3)
- [x] Voice P0: architecture, latency budget, Pipecat build, STT/TTS selection, turn detection, threat model,
      audio injection, spoofing defence, multilingual voice, evaluation (11 skills)
- [x] `vuln-voice` fixture + scripted-caller harness (`voice_eval.py`), reference fix proved in CI
- [x] LLMOps P0: `llm-gateway-setup`, `llm-observability-tracing`, `cost-and-token-budgeting`
- [x] Security P0 batch 2: `secure-agent-architecture`, `excessive-agency-review`, `mcp-server-hardening`,
      `securing-your-coding-agent`, `llm-red-teaming`, `security-evals-in-ci`, `unbounded-consumption-controls`
      (`skill-and-plugin-vetting` is covered by `skill-security-review`)

## Phase 4 — Training, GPU, serving, build-your-own-LLM (v0.4)
- [x] Diagnostics: `loss-divergence-triage`, `gpu-oom-triage`, `training-sanity-checks`
- [x] `vram-estimation`, `sft-dataset-curation`
- [x] Decisions: `finetune-or-not`, `quantization-selection`, `serving-stack-selection`; plus `local-inference`, `finetune-regression-check`
- [x] Build-your-own-LLM path (tokenizer → transformer → pretraining → evaluation) with checkpoint tests
- [x] Free-GPU recipes (Colab/Kaggle) for LoRA/QLoRA: `free-gpu-platforms`, `lora-qlora-finetuning`

## Phase 5 — Breadth and polish (v0.5)
- [x] Data analytics P0, ML engineering P0, agents & MCP P0, remaining frontend/3D P0
- [ ] Design Arena: all 4 briefs; upstream-skill contestants; public leaderboard
- [x] MCP discovery server (`search_skills`, `get_skill`, `list_domains`): [tools/mcp/aiforge_mcp.py](../tools/mcp/aiforge_mcp.py)
- [ ] Docs site on GitHub Pages
- [x] Claude Code plugin marketplace manifest: [.claude-plugin/marketplace.json](../.claude-plugin/marketplace.json)

## v1.0 — Production-grade library
- [x] All P0 skills at Bronze or better (86 skills in the registry, 2026-12-19)
- [ ] ≥ 40 skills at Gold (needs measured uplift reports, see `skill-evaluation`)
- [x] OWASP LLM Top 10 + Agentic Top 10 fully covered ([reports/coverage/owasp.md](../reports/coverage/owasp.md))
- [ ] Domain maintainers for ≥ 6 domains
- [ ] Release process: semantic versions, changelog, signed release artefacts

## After v1.0
P1/P2 skills, community packs, translations of skill descriptions 🌐, more arena briefs, AI platform
infrastructure on local Kubernetes.

## How to help right now
Pick an unchecked item or a catalogue entry marked P0, open a **Skill proposal** issue, and follow
[CONTRIBUTING.md](../CONTRIBUTING.md).
