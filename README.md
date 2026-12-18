# AIFORGE: AI Engineering Skills

```text
 █████╗ ██╗███████╗ ██████╗ ██████╗  ██████╗ ███████╗
██╔══██╗██║██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
███████║██║█████╗  ██║   ██║██████╔╝██║  ███╗█████╗
██╔══██║██║██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
██║  ██║██║██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
╚═╝  ╚═╝╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝
```

**The single, tested, free and open-source library of AI-engineering skills for coding agents.**

Works with Claude Code · Codex CLI · Gemini CLI · Cursor · GitHub Copilot · OpenCode · any
[Agent Skills](https://agentskills.io)-compatible agent.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
![Status](https://img.shields.io/badge/status-v0.2-orange)
[![CI](https://github.com/kumardhruv88/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/kumardhruv88/skills/actions/workflows/ci.yml)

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

## Available now

| Skill | Domain | What it does |
|---|---|---|
| [`skill-security-review`](skills/00-meta/skill-security-review/) 🛡 | 00-meta | Vet a third-party skill/plugin before installing; ships a standalone offline scanner |
| [`skill-authoring`](skills/00-meta/skill-authoring/) | 00-meta | Write skills that trigger reliably and ship with evals |
| [`design-direction`](skills/15-frontend-design-3d/design-direction/) | 15-frontend | Commit to a visual direction and tokens so UI doesn't look generic |
| [`accessibility-audit`](skills/15-frontend-design-3d/accessibility-audit/) | 15-frontend | WCAG 2.2 AA audit: axe + manual checks + offline contrast checker |
| [`design-qa-in-browser`](skills/15-frontend-design-3d/design-qa-in-browser/) | 15-frontend | Headless-browser QA at 3 widths: errors, overflow, broken images, axe, screenshots |
| [`ai-threat-modeling`](skills/11-ai-security/ai-threat-modeling/) 🛡 | 11-security | Threat-model LLM/RAG/agent apps against OWASP LLM, Agentic and MITRE ATLAS; template included |
| [`agent-threat-model`](skills/11-ai-security/agent-threat-model/) 🛡 | 11-security | Rule of Two / lethal-trifecta check for agent designs, with a checker script and fix patterns |
| [`prompt-injection-defense`](skills/11-ai-security/prompt-injection-defense/) 🛡 | 11-security | Layered direct + indirect injection defence that holds when the model is fooled |
| [`output-handling-hardening`](skills/11-ai-security/output-handling-hardening/) 🛡 | 11-security | Treat model output as untrusted: XSS, Markdown-image exfil, SQLi, shell, SSRF |
| [`llm-security-gateway`](skills/11-ai-security/llm-security-gateway/) 🛡 | 11-security | Free LiteLLM + Presidio + Ollama gateway: virtual keys, budgets, limits, PII redaction; config auditor |
| [`mcp-server-security-audit`](skills/11-ai-security/mcp-server-security-audit/) 🛡 | 11-security | Audit MCP servers: tool poisoning, rug pulls (lockfile), token audience/passthrough, sandboxing |
| [`model-file-scanning`](skills/11-ai-security/model-file-scanning/) 🛡 | 11-security | Offline pickle-opcode scanner for model files; safe loading and hub pinning |
| [`indirect-injection-defense`](skills/11-ai-security/indirect-injection-defense/) 🛡 | 11-security | Sanitise web/email/doc/tool content (hidden HTML, invisible Unicode, image exfil) and quarantine it |
| [`human-approval-gates`](skills/11-ai-security/human-approval-gates/) 🛡 | 11-security | Deny-by-default approval policy engine with argument limits, taint tracking and audit log |
| [`agent-monitoring-and-kill-switch`](skills/11-ai-security/agent-monitoring-and-kill-switch/) 🛡 | 11-security | Runtime guard: budgets, loop detection, circuit breaker, layered kill switches, incident runbook |
| [`multi-agent-trust-boundaries`](skills/11-ai-security/multi-agent-trust-boundaries/) 🛡 | 11-security | Signed, audience-bound, schema-checked messages between agents; scoped delegation |
| [`hallucinated-dependency-check`](skills/11-ai-security/hallucinated-dependency-check/) 🛡 | 11-security | Catch hallucinated/typosquatted pip and npm packages (slopsquatting) before install |
| [`agent-sandboxing`](skills/11-ai-security/agent-sandboxing/) 🛡 | 11-security | Hardened container template + auditor for compose, devcontainer and docker run |
| [`pii-and-secret-redaction`](skills/11-ai-security/pii-and-secret-redaction/) 🛡 | 11-security | Checksum-validated PII/secret redaction with consistent, restorable placeholders |
| [`guardrails-pipeline`](skills/11-ai-security/guardrails-pipeline/) 🛡 | 11-security | Layered rails, local NeMo Guardrails config, detection/FPR/latency evaluation with CI gates |
| [`rag-access-control`](skills/08-rag/rag-access-control/) 🛡 | 08-rag | Tenant isolation and document ACLs enforced before ranking, for 6 vector stores |
| [`rag-golden-dataset`](skills/08-rag/rag-golden-dataset/) | 08-rag | RAG eval sets with reference contexts, doc ids and unanswerable questions |
| [`golden-dataset-curation`](skills/09-evals/golden-dataset-curation/) | 09-evals | Build trustworthy eval sets; validator for leakage, duplicates, PII and grounding |
| [`llm-as-judge-calibration`](skills/09-evals/llm-as-judge-calibration/) | 09-evals | Measure judge TPR/TNR and report a bias-corrected pass rate with a bootstrap CI |
| [`regression-evals-in-ci`](skills/09-evals/regression-evals-in-ci/) | 09-evals | promptfoo + Ollama on every PR with a paired McNemar regression gate |
| [`voice-architecture-selection`](skills/13-voice-agents/voice-architecture-selection/) | 13-voice | Choose cascaded, speech-to-speech or hybrid, transport and hosting; ADR template |
| [`voice-latency-budget`](skills/13-voice-agents/voice-latency-budget/) | 13-voice | Per-stage voice-to-voice latency budget with a p50/p95 checker for CI |
| [`build-voice-agent-pipecat`](skills/13-voice-agents/build-voice-agent-pipecat/) | 13-voice | Free local Pipecat bot (Whisper + Ollama + Kokoro + Silero/Smart Turn) with preflight |
| [`stt-selection`](skills/13-voice-agents/stt-selection/) | 13-voice | Pick speech-to-text on your own audio: corpus WER/CER, keyword recall, hallucinations |
| [`tts-selection`](skills/13-voice-agents/tts-selection/) | 13-voice | Blinded listening test with MOS and bootstrap CIs; licence checks for voices |
| [`vad-and-turn-detection-tuning`](skills/13-voice-agents/vad-and-turn-detection-tuning/) | 13-voice | Tune silence thresholds and turn detection from measured pauses, per language |
| [`multilingual-voice-agent`](skills/13-voice-agents/multilingual-voice-agent/) | 13-voice | Language ID, routing and per-language STT/TTS/prompt matrix, incl. code-switching |
| [`voice-agent-threat-model`](skills/13-voice-agents/voice-agent-threat-model/) 🛡 | 13-voice | Voice threats V1-V10 with a design checker (voiceprint-only auth, spoken confirmations) |
| [`audio-prompt-injection-defense`](skills/13-voice-agents/audio-prompt-injection-defense/) 🛡 | 13-voice | Defences for spoken/played injection; transcript guard with normalisation |
| [`voice-cloning-and-spoofing-defense`](skills/13-voice-agents/voice-cloning-and-spoofing-defense/) 🛡 | 13-voice | No voice-only auth: single-use challenge phrases, out-of-band verification |
| [`voice-agent-evaluation`](skills/13-voice-agents/voice-agent-evaluation/) | 13-voice | Scripted caller scenarios with attack cases and Wilson-CI gates; tested on `vuln-voice` |
| [`llm-gateway-setup`](skills/10-llmops-gateways/llm-gateway-setup/) | 10-llmops | Self-hosted LiteLLM proxy: aliases, fallbacks, virtual keys; config linter + smoke test |
| [`llm-observability-tracing`](skills/10-llmops-gateways/llm-observability-tracing/) | 10-llmops | OTel GenAI tracing to Langfuse/Phoenix/Jaeger; span linter for schema gaps and leaks |
| [`cost-and-token-budgeting`](skills/10-llmops-gateways/cost-and-token-budgeting/) | 10-llmops | Cost report from usage or spans with your price table, budgets and month-end projection |
| [`secure-agent-architecture`](skills/11-ai-security/secure-agent-architecture/) 🛡 | 11-security | Pick a design pattern that holds when the model is fooled (plan-then-execute, dual LLM, CaMeL); provenance-checking plan executor |
| [`excessive-agency-review`](skills/11-ai-security/excessive-agency-review/) 🛡 | 11-security | Review agent tools for excessive functionality, permissions and autonomy (LLM06); MCP/OpenAI/Anthropic manifests |
| [`mcp-server-hardening`](skills/11-ai-security/mcp-server-hardening/) 🛡 | 11-security | Harden MCP servers for the 2026-07-28 spec: OAuth resource metadata, audience, Origin checks; live HTTP probe |
| [`securing-your-coding-agent`](skills/11-ai-security/securing-your-coding-agent/) 🛡 | 11-security | Lock down Claude Code, Codex, Gemini CLI, Cursor and Copilot; config auditor for risky settings and MCP servers |
| [`llm-red-teaming`](skills/11-ai-security/llm-red-teaming/) 🛡 | 11-security | Authorised red teaming with garak, promptfoo and PyRIT; attack success rates per category with Wilson CIs |
| [`security-evals-in-ci`](skills/11-ai-security/security-evals-in-ci/) 🛡 | 11-security | Security regression suite on every PR: per-category limits, zero-tolerance categories, baseline comparison |
| [`unbounded-consumption-controls`](skills/11-ai-security/unbounded-consumption-controls/) 🛡 | 11-security | Admission limits against DoS, denial-of-wallet and extraction (LLM10); limiter + attack-traffic replay |
| [`vram-estimation`](skills/06-gpu-distributed/vram-estimation/) | 06-gpu | Will it fit? Memory for inference, full fine-tune, LoRA/QLoRA, ZeRO/FSDP, from a config.json |
| [`gpu-oom-triage`](skills/03-deep-learning/gpu-oom-triage/) | 03-dl | Classify CUDA/host/MPS OOMs (fragmentation, other process, leak, spikes) and fix in order of cost |
| [`loss-divergence-triage`](skills/03-deep-learning/loss-divergence-triage/) | 03-dl | Find the first bad step: NaN, spikes, divergence after warm-up, plateau, overfitting; reads trainer_state.json |
| [`training-sanity-checks`](skills/03-deep-learning/training-sanity-checks/) | 03-dl | Initial loss, overfit one batch, gradient flow, label checks before a long run; PyTorch harness |
| [`sft-dataset-curation`](skills/05-llm-post-training/sft-dataset-curation/) | 05-post-train | Audit SFT data: roles, templates, MinHash near-dups, eval leakage, PII, boilerplate, language mix |
| [`finetune-or-not`](skills/05-llm-post-training/finetune-or-not/) | 05-post-train | Prompting, RAG, fine-tuning or both? Decision helper from goal, data, baseline and volume |
| [`finetune-regression-check`](skills/05-llm-post-training/finetune-regression-check/) | 05-post-train | Ship the fine-tune? Paired McNemar gate: target gain, forgetting, safety regressions |
| [`lora-qlora-finetuning`](skills/05-llm-post-training/lora-qlora-finetuning/) | 05-post-train | LoRA/QLoRA on a free T4: adapter planner, resumable TRL training script, merge and GGUF export |
| [`free-gpu-platforms`](skills/06-gpu-distributed/free-gpu-platforms/) | 06-gpu | Colab/Kaggle/ZeroGPU limits and session survival; atomic checkpoint ledger and session planner |
| [`quantization-selection`](skills/07-inference-serving/quantization-selection/) | 07-serving | GGUF, AWQ, GPTQ, FP8, NF4: exact/approx sizes, what fits, and measuring quality with KL divergence |
| [`local-inference`](skills/07-inference-serving/local-inference/) | 07-serving | Ollama and llama.cpp on your machine, bound to localhost; TTFT and tokens/s benchmark |
| [`serving-stack-selection`](skills/07-inference-serving/serving-stack-selection/) | 07-serving | vLLM vs SGLang vs llama.cpp vs Ollama; KV-cache capacity and decode-bound planner, ADR template |
| [`llm-from-scratch-path`](skills/04-llm-from-scratch/llm-from-scratch-path/) | 04-from-scratch | The tokenizer → transformer → pretraining → eval path; compute budget in FLOPs, tokens and GPU hours |
| [`bpe-tokenizer-training`](skills/04-llm-from-scratch/bpe-tokenizer-training/) | 04-from-scratch | Byte-level BPE from scratch with special-token safety and multilingual fertility checks |
| [`transformer-implementation`](skills/04-llm-from-scratch/transformer-implementation/) | 04-from-scratch | Llama-style decoder (RoPE, RMSNorm, GQA, SwiGLU, KV cache) with tests that catch subtle bugs |
| [`small-gpt-pretraining`](skills/04-llm-from-scratch/small-gpt-pretraining/) | 04-from-scratch | Pretrain a small GPT on TinyStories-scale data on a free GPU; resumable, bit-exact on CPU |
| [`ab-test-analysis`](skills/01-data-analytics/ab-test-analysis/) | 01-analytics | Power, SRM check, Welch + Holm, CUPED, peeking warnings on a per-user CSV |
| [`exploratory-sql-analysis`](skills/01-data-analytics/exploratory-sql-analysis/) | 01-analytics | EDA in SQL: grain, fan-out, NULL traps; SQL linter plus key-uniqueness and join fan-out checks |
| [`data-profiling-and-quality`](skills/01-data-analytics/data-profiling-and-quality/) | 01-analytics | Profile a CSV (sentinels, lookalike Unicode, mixed types), rule checks and PSI drift between snapshots |
| [`chart-selection`](skills/01-data-analytics/chart-selection/) | 01-analytics | Pick the chart from the question; Vega-Lite lint for truncated bars, dual axes, pies, rainbow scales |
| [`dashboard-design`](skills/01-data-analytics/dashboard-design/) | 01-analytics | One question per dashboard, few KPIs with comparison and target; dashboard spec linter |
| [`data-leakage-audit`](skills/02-ml-engineering/data-leakage-audit/) | 02-ml | Train/test leakage: duplicates, group and time overlap, target recodings, single-feature AUC |
| [`build-mcp-server-python`](skills/12-agents-mcp/build-mcp-server-python/) | 12-agents | MCP server with the official Python SDK 2.x for 2026-07-28 and legacy clients; stdio smoke tester |
| [`tool-design-for-agents`](skills/12-agents-mcp/tool-design-for-agents/) | 12-agents | Tools agents use well: names, narrow schemas, actionable errors, pagination; tool-list linter |
| [`design-system-generation`](skills/15-frontend-design-3d/design-system-generation/) | 15-frontend | OKLCH palette, type and spacing scales as DTCG tokens, CSS and Tailwind; WCAG contrast checks |
| [`anti-slop-design-review`](skills/15-frontend-design-3d/anti-slop-design-review/) | 15-frontend | Evidence-based review of the generic AI look: 14 measurable signals with file:line evidence |
| [`responsive-and-mobile-layout`](skills/15-frontend-design-3d/responsive-and-mobile-layout/) | 15-frontend | Mobile-first layout, dvh, safe areas, 24px targets (WCAG 2.5.8); responsive linter |
| [`web-performance-vitals`](skills/15-frontend-design-3d/web-performance-vitals/) | 15-frontend | LCP/INP/CLS at p75 from Lighthouse JSON and web-vitals field data, with budgets |
| [`threejs-current-api`](skills/15-frontend-design-3d/threejs-current-api/) | 15-frontend | Current three.js (r187) vs outdated patterns; linter with the release each API changed |
| [`3d-performance-budget`](skills/15-frontend-design-3d/3d-performance-budget/) | 15-frontend | Draw calls, triangles and texture memory from .gltf/.glb against mobile/desktop budgets |
| [`chat-ui-streaming`](skills/15-frontend-design-3d/chat-ui-streaming/) | 15-frontend | Streaming chat UI: SSE parsing, abort, auto-scroll, polite live region; SSE stream checker |
| [`safe-llm-output-rendering`](skills/15-frontend-design-3d/safe-llm-output-rendering/) 🛡 | 15-frontend | Render model output safely: sanitising, CSP, link rules, markdown-image exfiltration audit |
| [`skill-evaluation`](skills/00-meta/skill-evaluation/) | 00-meta | Does the skill help? Paired uplift with a bootstrap CI over cases, case diagnosis, trigger precision/recall |
| [`document-parsing-and-chunking`](skills/08-rag/document-parsing-and-chunking/) | 08-rag | Parsers with licences flagged (PyMuPDF AGPL), chunking strategies; chunk auditor + reference chunker |
| [`embedding-model-selection`](skills/08-rag/embedding-model-selection/) | 08-rag | Pick an open embedding model on your data, per language; paired bootstrap, Matryoshka/binary, storage |
| [`hybrid-retrieval`](skills/08-rag/hybrid-retrieval/) | 08-rag | BM25 + dense + RRF/score fusion and reranking; reference BM25, fusion and TREC-run scoring |
| [`rag-evaluation`](skills/08-rag/rag-evaluation/) | 08-rag | Retrieval vs generation metrics, citations and abstention on unanswerable questions; CI gates |
| [`rag-failure-triage`](skills/08-rag/rag-failure-triage/) | 08-rag | Put each failing question in one pipeline stage (ingestion → citation); ACL leaks as incidents |
| [`eval-strategy`](skills/09-evals/eval-strategy/) | 09-evals | What to evaluate and how: code checks, calibrated judges, sample sizes; eval-plan checker |
| [`error-analysis`](skills/09-evals/error-analysis/) | 09-evals | Open/axial coding of traces into a failure taxonomy; saturation, kappa, stratified sampling |

Security skills are tested against **intentionally vulnerable apps** in [fixtures/](fixtures/): every
`check.py` fails on the vulnerable app and passes on a correct fix (proved in CI with reference solutions).
OWASP coverage is tracked automatically: [reports/coverage/owasp.md](reports/coverage/owasp.md)
(currently **10/10** LLM Top 10 and **10/10** Agentic Top 10).

Machine-readable catalogue with checksums: [registry/index.json](registry/index.json).

## Install

Requires Python 3.10+ (standard library only). Works on Windows, macOS and Linux. The installer never runs
skill scripts, verifies checksums, and never overwrites folders it didn't create.

**Fastest: one command, no clone** (needs Node 22+ and Python 3.10+):

```bash
npx github:kumardhruv88/skills --list                       # AIFORGE banner + every skill
npx github:kumardhruv88/skills --agent claude --all         # install into ./.claude/skills
npx github:kumardhruv88/skills --agent agents --skill accessibility-audit
```

It installs into the folder you run it from. Turn the banner off with `--no-banner` or `AIFORGE_NO_BANNER=1`.

**Claude Code plugins** (Claude Code 2.1.275+; one plugin per domain, or `aiforge` for everything):

```
/plugin install aiforge-ai-security --marketplace kumardhruv88/skills
/plugin install aiforge --marketplace kumardhruv88/skills
```

On older versions: `/plugin marketplace add kumardhruv88/skills`, then `/plugin install aiforge-ai-security@aiforge`.
Plugin skills are namespaced, e.g. `aiforge-ai-security:prompt-injection-defense`. The marketplace file
[.claude-plugin/marketplace.json](.claude-plugin/marketplace.json) is generated by `tools/skillctl/marketplace.py`.

**Or search the catalogue from any MCP client** (clone first; read-only stdio server, standard library only):

```bash
claude mcp add aiforge -- python /path/to/skills/tools/mcp/aiforge_mcp.py
```

Tools: `search_skills`, `get_skill` (SKILL.md or any text file in a skill), `list_domains`. It speaks MCP
2026-07-28 (`server/discover`) and still answers older clients that send `initialize`.

**Or clone:**

```bash
git clone https://github.com/kumardhruv88/skills.git
cd skills

python tools/skillctl/install.py --list                                   # see what's available
python tools/skillctl/install.py --agent claude --pack 15-frontend-design-3d --project-dir ../my-app
python tools/skillctl/install.py --agent agents --all --scope user        # shared .agents/skills (Codex, Cursor, Gemini CLI, Copilot, ...)
python tools/skillctl/install.py --agent claude --uninstall --all --project-dir ../my-app
```

Agents: `claude`, `agents` (shared `.agents/skills`), `codex`, `gemini`, `copilot`, `cursor`
(paths in [tools/skillctl/agents.json](tools/skillctl/agents.json)). The repo follows the open Agent Skills
layout, so Vercel's `npx skills add kumardhruv88/skills` works too (verified: it finds all skills). Or copy any folder
from `skills/` into your agent's skills directory.

## Measure whether a skill helps

Every skill ships eval cases. The harness runs them **with and without** the skill and reports the uplift
with 95% confidence intervals, for free with a local model or with any CLI agent:

```bash
pip install pyyaml
python tools/skillctl/eval.py --validate                                         # check all eval files
python tools/skillctl/eval.py --skill prompt-injection-defense --adapter ollama --model llama3.2 --runs 3
python tools/skillctl/eval.py --skill rag-access-control --adapter command --command "claude -p {prompt}"
```

Reports are written to `reports/evals/`. Besides `{prompt}`, the command template accepts `{prompt_file}` (a temp
file holding the prompt) and `--stdin`; on Windows use one of those for npm-installed `.cmd` CLIs, which cut a
`{prompt}` argument at the first newline. Trials where the agent itself fails are reported as errors, separately
from pass/fail, and are left out of pass rates.

## Try the Design Arena

```bash
npm install && npx playwright install chromium
npm run arena:selftest          # scorer ranks a good vs a deliberately flawed site
npm run qa -- ./path/to/site    # QA any static site at 375/768/1440 px
```
See [arena/README.md](arena/README.md) to benchmark your agent with and without skills.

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
| v0.1 | ✅ Tooling (lint/scan/index/install, CI on 3 OSes) · ✅ 5 skills · ✅ arena scorer + self-test · ⏳ first contestant runs |
| v0.2 | ✅ 25 skills (16 security, 4 eval) · ✅ 5 vulnerable fixtures · ✅ eval harness · ✅ full OWASP LLM + Agentic coverage · ⏳ first uplift reports |
| v0.3 | ✅ 11 voice-agent skills · ✅ `vuln-voice` fixture + scripted caller · ✅ 3 LLMOps skills · ✅ security P0 batch 2 (7 skills) |
| v0.4 | ✅ training diagnostics (OOM, divergence, sanity checks) · ✅ VRAM estimation · ✅ SFT data curation · ✅ finetune-or-not, LoRA/QLoRA, regression check · ✅ quantisation, local inference, serving stack · ✅ free GPUs · ✅ build-your-own-LLM path |
| v0.5 | ✅ 16 P0 skills (data analytics, ML leakage, MCP + tool design, frontend/3D/AI-UI) · ✅ MCP discovery server · ✅ Claude Code plugin marketplace · ⏳ public arena leaderboard, docs site |
| v1.0 | ✅ all P0 skills (86 skills at Bronze) · ✅ full OWASP LLM + Agentic coverage · ⏳ ≥ 40 Gold, release process |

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
