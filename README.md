<div align="center">

```text
 █████╗ ██╗███████╗ ██████╗ ██████╗  ██████╗ ███████╗
██╔══██╗██║██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
███████║██║█████╗  ██║   ██║██████╔╝██║  ███╗█████╗
██╔══██║██║██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
██║  ██║██║██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
╚═╝  ╚═╝╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝
```

# AIFORGE: AI Engineering Skills

**Tested, free and open-source skills that make coding agents good at AI engineering.**

RAG · evals · fine-tuning · serving · GPUs · AI security · agents & MCP · voice agents · data analytics · frontend & 3D

[![CI](https://github.com/kumardhruv88/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/kumardhruv88/skills/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Skills](https://img.shields.io/badge/skills-86-8A2BE2)
![OWASP LLM](https://img.shields.io/badge/OWASP%20LLM%20Top%2010-10%2F10-success)
![OWASP Agentic](https://img.shields.io/badge/OWASP%20Agentic%20Top%2010-10%2F10-success)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**Works with** Claude Code · OpenAI Codex CLI · Gemini CLI · Cursor · GitHub Copilot · OpenCode · any
[Agent Skills](https://agentskills.io)-compatible agent

[Docs site](https://kumardhruv88.github.io/skills/) · [Quick start](#-quick-start) · [What's inside](#-whats-inside) · [Install](#-installation) · [Catalogue](#-skill-catalogue) · [How it's tested](#-how-every-skill-is-tested) · [Contributing](#-contributing)

</div>

---

## ✨ What is AIFORGE?

AIFORGE is a library of **86 Agent Skills**: folders of instructions, scripts and eval cases that a coding
agent loads on demand when your task needs them. Ask your agent to *"evaluate our RAG pipeline"*, *"will
Llama 8B fit on a T4?"* or *"is this MCP server safe?"*, and it picks up the matching skill: a tested
procedure, the traps to avoid, and a deterministic script that checks the result.

Coding agents already know the APIs. What they lack is **judgment**: how to diagnose a NaN loss, why your
A/B test has a sample-ratio mismatch, why a RAG answer leaked another tenant's document. AIFORGE encodes that
judgment and proves it with tests.

| | |
|---|---|
| 🧠 **Judgment, not docs** | Diagnosis, trade-offs, decision tables and verification steps, not API reference the model already knows |
| 🆓 **100% free and local-first** | Runs on a laptop, a free Colab/Kaggle GPU or free CI. Nothing paid is ever required |
| 🧪 **Every skill is tested** | 78 stdlib-Python helper scripts, 800+ unit tests, eval cases for every skill, CI on Windows, macOS and Linux |
| 🛡 **Secure by default** | 28 security skills mapped to OWASP LLM 2025, OWASP Agentic 2026 and MITRE ATLAS, proven against deliberately vulnerable apps |
| 🔌 **Install anywhere** | `npx`, Claude Code plugins, `npx skills`, a Python installer or an MCP discovery server |
| 📦 **Zero dependencies** | Skill scripts use only the Python standard library. No API keys, no telemetry |

---

## 🚀 Quick start

**One command, no clone** (Node 22+ and Python 3.10+):

```bash
npx github:kumardhruv88/skills --agent claude --all
```

That installs every skill into `./.claude/skills` in the current project. Swap `claude` for your agent
(`agents`, `codex`, `gemini`, `copilot`, `cursor`), or pick skills:

```bash
npx github:kumardhruv88/skills --list                                       # browse every skill
npx github:kumardhruv88/skills --agent agents --skill prompt-injection-defense
```

**Claude Code user?** Install as a plugin instead:

```text
/plugin install aiforge --marketplace kumardhruv88/skills
```

Then just ask your agent. Skills trigger automatically from their description:

```text
> Our RAG bot sometimes answers with documents from another customer. Help me fix it.
  ● Using skill: rag-access-control
```

---

## 📦 What's inside

| # | Domain | Skills | Highlights |
|---|---|:---:|---|
| 00 | [Skill engineering](skills/00-meta/) | 3 | Author skills, vet third-party skills, measure uplift with confidence intervals |
| 01 | [Data analytics & dashboards](skills/01-data-analytics/) | 5 | A/B tests done right, SQL EDA traps, data quality, honest charts and dashboards |
| 02 | [ML engineering](skills/02-ml-engineering/) | 1 | Train/test leakage audit |
| 03 | [Deep learning](skills/03-deep-learning/) | 3 | Diagnose GPU OOM, NaN and diverging loss, pre-flight sanity checks |
| 04 | [LLMs from scratch](skills/04-llm-from-scratch/) | 4 | Build your own LLM on free hardware: BPE tokenizer → transformer → pretraining |
| 05 | [LLM post-training](skills/05-llm-post-training/) | 4 | Fine-tune or not, SFT data curation, LoRA/QLoRA on a free T4, regression gate |
| 06 | [GPU & distributed](skills/06-gpu-distributed/) | 2 | VRAM estimation, surviving free GPU platforms |
| 07 | [Inference & serving](skills/07-inference-serving/) | 3 | Quantisation choice, local inference, vLLM vs SGLang vs llama.cpp vs Ollama |
| 08 | [RAG](skills/08-rag/) | 7 | Parsing & chunking, embeddings, hybrid retrieval, golden datasets, evaluation, triage, ACLs |
| 09 | [Evals](skills/09-evals/) | 5 | Eval strategy, error analysis, golden datasets, LLM-judge calibration, CI regression evals |
| 10 | [LLMOps & gateways](skills/10-llmops-gateways/) | 3 | Self-hosted LiteLLM gateway, OpenTelemetry tracing, cost budgets |
| 11 | 🛡 [AI security](skills/11-ai-security/) | 22 | Threat modelling, prompt injection, agents & MCP, supply chain, gateways, red teaming |
| 12 | [Agents & MCP](skills/12-agents-mcp/) | 2 | Build MCP servers (2026-07-28 spec), design tools agents use well |
| 13 | 🎙 [Voice agents](skills/13-voice-agents/) | 11 | Architecture, latency budgets, STT/TTS selection, multilingual, voice security |
| 14 | [AI platform infra](skills/14-ai-platform/) | – | Planned |
| 15 | 🎨 [Frontend, design & 3D](skills/15-frontend-design-3d/) | 11 | Design systems, accessibility, anti-slop review, Core Web Vitals, three.js, streaming chat UI |

Every skill folder looks the same:

```text
skills/08-rag/hybrid-retrieval/
├── SKILL.md          # when to use, procedure, verification, common mistakes, security notes
├── scripts/          # deterministic helpers (Python stdlib, --json output, exit codes)
├── references/       # deep material, loaded only when needed
├── assets/           # templates and example inputs
└── evals/cases.yaml  # eval cases: happy path, traps, should-not-trigger
```

---

## 🔧 Installation

All methods work on **Windows, macOS and Linux**. Release history: [CHANGELOG.md](CHANGELOG.md). The installers verify checksums from
[registry/index.json](registry/index.json), never run skill scripts, and never overwrite folders they didn't
create.

<details open>
<summary><b>1. npx: one command, no clone</b> (recommended)</summary>

Requires Node 22+ and Python 3.10+. Installs into the folder you run it from.

```bash
npx github:kumardhruv88/skills --list                                    # banner + every skill
npx github:kumardhruv88/skills --agent claude --all                      # everything → ./.claude/skills
npx github:kumardhruv88/skills --agent agents --skill accessibility-audit
```

Hide the banner with `--no-banner` or `AIFORGE_NO_BANNER=1`.
</details>

<details>
<summary><b>2. Claude Code plugin marketplace</b></summary>

One plugin per domain, or `aiforge` for everything (Claude Code 2.1.275+):

```text
/plugin install aiforge --marketplace kumardhruv88/skills
/plugin install aiforge-ai-security --marketplace kumardhruv88/skills
/plugin install aiforge-rag --marketplace kumardhruv88/skills
```

On older versions: `/plugin marketplace add kumardhruv88/skills`, then `/plugin install aiforge-rag@aiforge`.
Plugin skills are namespaced, e.g. `aiforge-ai-security:prompt-injection-defense`.
</details>

<details>
<summary><b>3. Vercel <code>skills</code> CLI</b></summary>

The repo follows the open Agent Skills layout, so the community installer finds every skill:

```bash
npx skills add kumardhruv88/skills
```
</details>

<details>
<summary><b>4. Clone + Python installer</b> (no Node needed)</summary>

```bash
git clone https://github.com/kumardhruv88/skills.git
cd skills

python tools/skillctl/install.py --list
python tools/skillctl/install.py --agent claude --pack 08-rag --project-dir ../my-app     # one domain
python tools/skillctl/install.py --agent agents --all --scope user                       # every project
python tools/skillctl/install.py --agent claude --uninstall --all --project-dir ../my-app
```

Skills that depend on another skill (`requires` in their metadata) pull it in automatically.
</details>

<details>
<summary><b>5. MCP discovery server</b> (search skills from any MCP client)</summary>

A read-only stdio server, standard library only. It speaks MCP 2026-07-28 (`server/discover`) and still
answers older clients that send `initialize`.

```bash
claude mcp add aiforge -- python /path/to/skills/tools/mcp/aiforge_mcp.py
```

Tools: `search_skills`, `get_skill` (SKILL.md or any text file in a skill), `list_domains`.
</details>

<details>
<summary><b>6. Download a signed release</b> (offline, pinned)</summary>

Each [GitHub release](https://github.com/kumardhruv88/skills/releases) ships a reproducible
`aiforge-skills-X.Y.Z.zip` (skills, installer, MCP server, catalogue) with `SHA256SUMS` and a Sigstore-signed
build-provenance attestation:

```bash
sha256sum -c SHA256SUMS
gh attestation verify aiforge-skills-1.0.0.zip --repo kumardhruv88/skills
unzip aiforge-skills-1.0.0.zip
python aiforge-skills-1.0.0/tools/skillctl/install.py --agent claude --all --project-dir ./my-app
```
</details>

<details>
<summary><b>7. Copy a folder</b></summary>

Copy any folder from `skills/<domain>/` into your agent's skills directory.
</details>

**Where skills go**

| `--agent` | Agent | Project folder | User folder (`--scope user`) |
|---|---|---|---|
| `claude` | Claude Code | `.claude/skills` | `~/.claude/skills` |
| `agents` | Shared: Codex, Cursor, Gemini CLI, Copilot, OpenCode… | `.agents/skills` | `~/.agents/skills` |
| `codex` | OpenAI Codex CLI | `.agents/skills` | `~/.codex/skills` |
| `gemini` | Gemini CLI | `.gemini/skills` | `~/.gemini/skills` |
| `copilot` | GitHub Copilot | `.github/skills` | `~/.copilot/skills` |
| `cursor` | Cursor | `.cursor/skills` | `~/.cursor/skills` |

Not sure? Use `agents`: most agents read the shared `.agents/skills` folder.

---

## 💡 Usage

You don't call skills by name: the agent reads each skill's description and loads the right one when your
request matches. Some prompts to try:

| You ask | Skill that triggers |
|---|---|
| "Will Qwen 14B fit on my 24 GB GPU for QLoRA?" | `vram-estimation` |
| "My loss went NaN at step 3,000" | `loss-divergence-triage` |
| "Is our variant really better? Here's the CSV" | `ab-test-analysis` |
| "Our RAG answers got worse after we changed chunking" | `rag-failure-triage`, `rag-evaluation` |
| "Should we fine-tune or just use RAG?" | `finetune-or-not` |
| "Review this MCP server before we install it" | `mcp-server-security-audit` |
| "Lock down Claude Code on our team's laptops" | `securing-your-coding-agent` |
| "Build a voice agent that speaks Hindi and English" | `multilingual-voice-agent` |
| "This landing page looks generic" | `anti-slop-design-review`, `design-direction` |

Most skills ship a script you (or the agent) can run directly. Every script is stdlib Python, prints a
human-readable report, supports `--json`, and exits `0` pass / `1` fail / `2` usage error, so it drops
straight into CI:

```bash
python skills/06-gpu-distributed/vram-estimation/scripts/vram_estimate.py --params-b 8 --mode inference --weights nf4
python skills/01-data-analytics/ab-test-analysis/scripts/ab_test.py analyze \
  skills/01-data-analytics/ab-test-analysis/assets/srm.example.csv --metric converted   # exit 1: SRM detected
python skills/00-meta/skill-security-review/scripts/scan_skill.py path/to/third-party-skill
```

---

## 📚 Skill catalogue

🛡 = security skill. Click a domain to expand.

<details>
<summary><b>00 · Skill engineering</b> (3 skills)</summary>

| Skill | What it does |
|---|---|
| [`skill-security-review`](skills/00-meta/skill-security-review/) 🛡 | Vet a third-party skill/plugin before installing; ships a standalone offline scanner |
| [`skill-authoring`](skills/00-meta/skill-authoring/) | Write skills that trigger reliably and ship with evals |
| [`skill-evaluation`](skills/00-meta/skill-evaluation/) | Does the skill help? Paired uplift with a bootstrap CI over cases, case diagnosis, trigger precision/recall |

</details>

<details>
<summary><b>01 · Data analytics & dashboards</b> (5 skills)</summary>

| Skill | What it does |
|---|---|
| [`ab-test-analysis`](skills/01-data-analytics/ab-test-analysis/) | Power, SRM check, Welch + Holm, CUPED, peeking warnings on a per-user CSV |
| [`exploratory-sql-analysis`](skills/01-data-analytics/exploratory-sql-analysis/) | EDA in SQL: grain, fan-out, NULL traps; SQL linter plus key-uniqueness and join fan-out checks |
| [`data-profiling-and-quality`](skills/01-data-analytics/data-profiling-and-quality/) | Profile a CSV (sentinels, lookalike Unicode, mixed types), rule checks and PSI drift between snapshots |
| [`chart-selection`](skills/01-data-analytics/chart-selection/) | Pick the chart from the question; Vega-Lite lint for truncated bars, dual axes, pies, rainbow scales |
| [`dashboard-design`](skills/01-data-analytics/dashboard-design/) | One question per dashboard, few KPIs with comparison and target; dashboard spec linter |

</details>

<details>
<summary><b>02 · ML engineering</b> (1 skill)</summary>

| Skill | What it does |
|---|---|
| [`data-leakage-audit`](skills/02-ml-engineering/data-leakage-audit/) | Train/test leakage: duplicates, group and time overlap, target recodings, single-feature AUC |

</details>

<details>
<summary><b>03 · Deep learning</b> (3 skills)</summary>

| Skill | What it does |
|---|---|
| [`gpu-oom-triage`](skills/03-deep-learning/gpu-oom-triage/) | Classify CUDA/host/MPS OOMs (fragmentation, other process, leak, spikes) and fix in order of cost |
| [`loss-divergence-triage`](skills/03-deep-learning/loss-divergence-triage/) | Find the first bad step: NaN, spikes, divergence after warm-up, plateau, overfitting; reads trainer_state.json |
| [`training-sanity-checks`](skills/03-deep-learning/training-sanity-checks/) | Initial loss, overfit one batch, gradient flow, label checks before a long run; PyTorch harness |

</details>

<details>
<summary><b>04 · LLMs from scratch</b> (4 skills)</summary>

| Skill | What it does |
|---|---|
| [`llm-from-scratch-path`](skills/04-llm-from-scratch/llm-from-scratch-path/) | The tokenizer → transformer → pretraining → eval path; compute budget in FLOPs, tokens and GPU hours |
| [`bpe-tokenizer-training`](skills/04-llm-from-scratch/bpe-tokenizer-training/) | Byte-level BPE from scratch with special-token safety and multilingual fertility checks |
| [`transformer-implementation`](skills/04-llm-from-scratch/transformer-implementation/) | Llama-style decoder (RoPE, RMSNorm, GQA, SwiGLU, KV cache) with tests that catch subtle bugs |
| [`small-gpt-pretraining`](skills/04-llm-from-scratch/small-gpt-pretraining/) | Pretrain a small GPT on TinyStories-scale data on a free GPU; resumable, bit-exact on CPU |

</details>

<details>
<summary><b>05 · LLM post-training</b> (4 skills)</summary>

| Skill | What it does |
|---|---|
| [`sft-dataset-curation`](skills/05-llm-post-training/sft-dataset-curation/) | Audit SFT data: roles, templates, MinHash near-dups, eval leakage, PII, boilerplate, language mix |
| [`finetune-or-not`](skills/05-llm-post-training/finetune-or-not/) | Prompting, RAG, fine-tuning or both? Decision helper from goal, data, baseline and volume |
| [`finetune-regression-check`](skills/05-llm-post-training/finetune-regression-check/) | Ship the fine-tune? Paired McNemar gate: target gain, forgetting, safety regressions |
| [`lora-qlora-finetuning`](skills/05-llm-post-training/lora-qlora-finetuning/) | LoRA/QLoRA on a free T4: adapter planner, resumable TRL training script, merge and GGUF export |

</details>

<details>
<summary><b>06 · GPU & distributed</b> (2 skills)</summary>

| Skill | What it does |
|---|---|
| [`vram-estimation`](skills/06-gpu-distributed/vram-estimation/) | Will it fit? Memory for inference, full fine-tune, LoRA/QLoRA, ZeRO/FSDP, from a config.json |
| [`free-gpu-platforms`](skills/06-gpu-distributed/free-gpu-platforms/) | Colab/Kaggle/ZeroGPU limits and session survival; atomic checkpoint ledger and session planner |

</details>

<details>
<summary><b>07 · Inference & serving</b> (3 skills)</summary>

| Skill | What it does |
|---|---|
| [`quantization-selection`](skills/07-inference-serving/quantization-selection/) | GGUF, AWQ, GPTQ, FP8, NF4: exact/approx sizes, what fits, and measuring quality with KL divergence |
| [`local-inference`](skills/07-inference-serving/local-inference/) | Ollama and llama.cpp on your machine, bound to localhost; TTFT and tokens/s benchmark |
| [`serving-stack-selection`](skills/07-inference-serving/serving-stack-selection/) | vLLM vs SGLang vs llama.cpp vs Ollama; KV-cache capacity and decode-bound planner, ADR template |

</details>

<details>
<summary><b>08 · RAG</b> (7 skills)</summary>

| Skill | What it does |
|---|---|
| [`rag-access-control`](skills/08-rag/rag-access-control/) 🛡 | Tenant isolation and document ACLs enforced before ranking, for 6 vector stores |
| [`rag-golden-dataset`](skills/08-rag/rag-golden-dataset/) | RAG eval sets with reference contexts, doc ids and unanswerable questions |
| [`document-parsing-and-chunking`](skills/08-rag/document-parsing-and-chunking/) | Parsers with licences flagged (PyMuPDF AGPL), chunking strategies; chunk auditor + reference chunker |
| [`embedding-model-selection`](skills/08-rag/embedding-model-selection/) | Pick an open embedding model on your data, per language; paired bootstrap, Matryoshka/binary, storage |
| [`hybrid-retrieval`](skills/08-rag/hybrid-retrieval/) | BM25 + dense + RRF/score fusion and reranking; reference BM25, fusion and TREC-run scoring |
| [`rag-evaluation`](skills/08-rag/rag-evaluation/) | Retrieval vs generation metrics, citations and abstention on unanswerable questions; CI gates |
| [`rag-failure-triage`](skills/08-rag/rag-failure-triage/) | Put each failing question in one pipeline stage (ingestion → citation); ACL leaks as incidents |

</details>

<details>
<summary><b>09 · Evals</b> (5 skills)</summary>

| Skill | What it does |
|---|---|
| [`golden-dataset-curation`](skills/09-evals/golden-dataset-curation/) | Build trustworthy eval sets; validator for leakage, duplicates, PII and grounding |
| [`llm-as-judge-calibration`](skills/09-evals/llm-as-judge-calibration/) | Measure judge TPR/TNR and report a bias-corrected pass rate with a bootstrap CI |
| [`regression-evals-in-ci`](skills/09-evals/regression-evals-in-ci/) | promptfoo + Ollama on every PR with a paired McNemar regression gate |
| [`eval-strategy`](skills/09-evals/eval-strategy/) | What to evaluate and how: code checks, calibrated judges, sample sizes; eval-plan checker |
| [`error-analysis`](skills/09-evals/error-analysis/) | Open/axial coding of traces into a failure taxonomy; saturation, kappa, stratified sampling |

</details>

<details>
<summary><b>10 · LLMOps & gateways</b> (3 skills)</summary>

| Skill | What it does |
|---|---|
| [`llm-gateway-setup`](skills/10-llmops-gateways/llm-gateway-setup/) | Self-hosted LiteLLM proxy: aliases, fallbacks, virtual keys; config linter + smoke test |
| [`llm-observability-tracing`](skills/10-llmops-gateways/llm-observability-tracing/) | OTel GenAI tracing to Langfuse/Phoenix/Jaeger; span linter for schema gaps and leaks |
| [`cost-and-token-budgeting`](skills/10-llmops-gateways/cost-and-token-budgeting/) | Cost report from usage or spans with your price table, budgets and month-end projection |

</details>

<details>
<summary><b>11 · 🛡 AI security</b> (22 skills)</summary>

| Skill | What it does |
|---|---|
| [`ai-threat-modeling`](skills/11-ai-security/ai-threat-modeling/) 🛡 | Threat-model LLM/RAG/agent apps against OWASP LLM, Agentic and MITRE ATLAS; template included |
| [`agent-threat-model`](skills/11-ai-security/agent-threat-model/) 🛡 | Rule of Two / lethal-trifecta check for agent designs, with a checker script and fix patterns |
| [`prompt-injection-defense`](skills/11-ai-security/prompt-injection-defense/) 🛡 | Layered direct + indirect injection defence that holds when the model is fooled |
| [`output-handling-hardening`](skills/11-ai-security/output-handling-hardening/) 🛡 | Treat model output as untrusted: XSS, Markdown-image exfil, SQLi, shell, SSRF |
| [`llm-security-gateway`](skills/11-ai-security/llm-security-gateway/) 🛡 | Free LiteLLM + Presidio + Ollama gateway: virtual keys, budgets, limits, PII redaction; config auditor |
| [`mcp-server-security-audit`](skills/11-ai-security/mcp-server-security-audit/) 🛡 | Audit MCP servers: tool poisoning, rug pulls (lockfile), token audience/passthrough, sandboxing |
| [`model-file-scanning`](skills/11-ai-security/model-file-scanning/) 🛡 | Offline pickle-opcode scanner for model files; safe loading and hub pinning |
| [`indirect-injection-defense`](skills/11-ai-security/indirect-injection-defense/) 🛡 | Sanitise web/email/doc/tool content (hidden HTML, invisible Unicode, image exfil) and quarantine it |
| [`human-approval-gates`](skills/11-ai-security/human-approval-gates/) 🛡 | Deny-by-default approval policy engine with argument limits, taint tracking and audit log |
| [`agent-monitoring-and-kill-switch`](skills/11-ai-security/agent-monitoring-and-kill-switch/) 🛡 | Runtime guard: budgets, loop detection, circuit breaker, layered kill switches, incident runbook |
| [`multi-agent-trust-boundaries`](skills/11-ai-security/multi-agent-trust-boundaries/) 🛡 | Signed, audience-bound, schema-checked messages between agents; scoped delegation |
| [`hallucinated-dependency-check`](skills/11-ai-security/hallucinated-dependency-check/) 🛡 | Catch hallucinated/typosquatted pip and npm packages (slopsquatting) before install |
| [`agent-sandboxing`](skills/11-ai-security/agent-sandboxing/) 🛡 | Hardened container template + auditor for compose, devcontainer and docker run |
| [`pii-and-secret-redaction`](skills/11-ai-security/pii-and-secret-redaction/) 🛡 | Checksum-validated PII/secret redaction with consistent, restorable placeholders |
| [`guardrails-pipeline`](skills/11-ai-security/guardrails-pipeline/) 🛡 | Layered rails, local NeMo Guardrails config, detection/FPR/latency evaluation with CI gates |
| [`secure-agent-architecture`](skills/11-ai-security/secure-agent-architecture/) 🛡 | Pick a design pattern that holds when the model is fooled (plan-then-execute, dual LLM, CaMeL); provenance-checking plan executor |
| [`excessive-agency-review`](skills/11-ai-security/excessive-agency-review/) 🛡 | Review agent tools for excessive functionality, permissions and autonomy (LLM06); MCP/OpenAI/Anthropic manifests |
| [`mcp-server-hardening`](skills/11-ai-security/mcp-server-hardening/) 🛡 | Harden MCP servers for the 2026-07-28 spec: OAuth resource metadata, audience, Origin checks; live HTTP probe |
| [`securing-your-coding-agent`](skills/11-ai-security/securing-your-coding-agent/) 🛡 | Lock down Claude Code, Codex, Gemini CLI, Cursor and Copilot; config auditor for risky settings and MCP servers |
| [`llm-red-teaming`](skills/11-ai-security/llm-red-teaming/) 🛡 | Authorised red teaming with garak, promptfoo and PyRIT; attack success rates per category with Wilson CIs |
| [`security-evals-in-ci`](skills/11-ai-security/security-evals-in-ci/) 🛡 | Security regression suite on every PR: per-category limits, zero-tolerance categories, baseline comparison |
| [`unbounded-consumption-controls`](skills/11-ai-security/unbounded-consumption-controls/) 🛡 | Admission limits against DoS, denial-of-wallet and extraction (LLM10); limiter + attack-traffic replay |

</details>

<details>
<summary><b>12 · Agents & MCP</b> (2 skills)</summary>

| Skill | What it does |
|---|---|
| [`build-mcp-server-python`](skills/12-agents-mcp/build-mcp-server-python/) | MCP server with the official Python SDK 2.x for 2026-07-28 and legacy clients; stdio smoke tester |
| [`tool-design-for-agents`](skills/12-agents-mcp/tool-design-for-agents/) | Tools agents use well: names, narrow schemas, actionable errors, pagination; tool-list linter |

</details>

<details>
<summary><b>13 · 🎙 Voice agents</b> (11 skills)</summary>

| Skill | What it does |
|---|---|
| [`voice-architecture-selection`](skills/13-voice-agents/voice-architecture-selection/) | Choose cascaded, speech-to-speech or hybrid, transport and hosting; ADR template |
| [`voice-latency-budget`](skills/13-voice-agents/voice-latency-budget/) | Per-stage voice-to-voice latency budget with a p50/p95 checker for CI |
| [`build-voice-agent-pipecat`](skills/13-voice-agents/build-voice-agent-pipecat/) | Free local Pipecat bot (Whisper + Ollama + Kokoro + Silero/Smart Turn) with preflight |
| [`stt-selection`](skills/13-voice-agents/stt-selection/) | Pick speech-to-text on your own audio: corpus WER/CER, keyword recall, hallucinations |
| [`tts-selection`](skills/13-voice-agents/tts-selection/) | Blinded listening test with MOS and bootstrap CIs; licence checks for voices |
| [`vad-and-turn-detection-tuning`](skills/13-voice-agents/vad-and-turn-detection-tuning/) | Tune silence thresholds and turn detection from measured pauses, per language |
| [`multilingual-voice-agent`](skills/13-voice-agents/multilingual-voice-agent/) | Language ID, routing and per-language STT/TTS/prompt matrix, incl. code-switching |
| [`voice-agent-threat-model`](skills/13-voice-agents/voice-agent-threat-model/) 🛡 | Voice threats V1-V10 with a design checker (voiceprint-only auth, spoken confirmations) |
| [`audio-prompt-injection-defense`](skills/13-voice-agents/audio-prompt-injection-defense/) 🛡 | Defences for spoken/played injection; transcript guard with normalisation |
| [`voice-cloning-and-spoofing-defense`](skills/13-voice-agents/voice-cloning-and-spoofing-defense/) 🛡 | No voice-only auth: single-use challenge phrases, out-of-band verification |
| [`voice-agent-evaluation`](skills/13-voice-agents/voice-agent-evaluation/) | Scripted caller scenarios with attack cases and Wilson-CI gates; tested on `vuln-voice` |

</details>

<details>
<summary><b>15 · 🎨 Frontend, design & 3D</b> (11 skills)</summary>

| Skill | What it does |
|---|---|
| [`design-direction`](skills/15-frontend-design-3d/design-direction/) | Commit to a visual direction and tokens so UI doesn't look generic |
| [`accessibility-audit`](skills/15-frontend-design-3d/accessibility-audit/) | WCAG 2.2 AA audit: axe + manual checks + offline contrast checker |
| [`design-qa-in-browser`](skills/15-frontend-design-3d/design-qa-in-browser/) | Headless-browser QA at 3 widths: errors, overflow, broken images, axe, screenshots |
| [`design-system-generation`](skills/15-frontend-design-3d/design-system-generation/) | OKLCH palette, type and spacing scales as DTCG tokens, CSS and Tailwind; WCAG contrast checks |
| [`anti-slop-design-review`](skills/15-frontend-design-3d/anti-slop-design-review/) | Evidence-based review of the generic AI look: 14 measurable signals with file:line evidence |
| [`responsive-and-mobile-layout`](skills/15-frontend-design-3d/responsive-and-mobile-layout/) | Mobile-first layout, dvh, safe areas, 24px targets (WCAG 2.5.8); responsive linter |
| [`web-performance-vitals`](skills/15-frontend-design-3d/web-performance-vitals/) | LCP/INP/CLS at p75 from Lighthouse JSON and web-vitals field data, with budgets |
| [`threejs-current-api`](skills/15-frontend-design-3d/threejs-current-api/) | Current three.js (r187) vs outdated patterns; linter with the release each API changed |
| [`3d-performance-budget`](skills/15-frontend-design-3d/3d-performance-budget/) | Draw calls, triangles and texture memory from .gltf/.glb against mobile/desktop budgets |
| [`chat-ui-streaming`](skills/15-frontend-design-3d/chat-ui-streaming/) | Streaming chat UI: SSE parsing, abort, auto-scroll, polite live region; SSE stream checker |
| [`safe-llm-output-rendering`](skills/15-frontend-design-3d/safe-llm-output-rendering/) 🛡 | Render model output safely: sanitising, CSP, link rules, markdown-image exfiltration audit |

</details>


Browse and search every skill on the **[docs site](https://kumardhruv88.github.io/skills/)**, or build it
locally with `python tools/skillctl/site.py` (opens from `_site/index.html`). Machine-readable catalogue with
checksums: [registry/index.json](registry/index.json).

---

## 🧪 How every skill is tested

| Layer | What runs | Where |
|---|---|---|
| **Lint** | Agent Skills spec + house structure, frontmatter, links, eval files | `tools/skillctl/lint.py` |
| **Security scan** | Every skill is scanned for injection, exfiltration, hidden Unicode and risky scripts | `tools/skillctl/scan.py` |
| **Unit tests** | 800+ tests covering the tooling and every skill script | `tools/skillctl/tests/` |
| **Vulnerable fixtures** | Each security check **fails** on a deliberately vulnerable app and **passes** on the reference fix | [fixtures/](fixtures/) |
| **OWASP coverage** | Regenerated on every change: **10/10** LLM Top 10, **10/10** Agentic Top 10 | [reports/coverage/owasp.md](reports/coverage/owasp.md) |
| **Eval harness** | Runs each skill's cases **with vs without** the skill and reports uplift with 95% CIs | `tools/skillctl/eval.py` |

CI runs all of it on Ubuntu, macOS and Windows for every push.

### Measure whether a skill helps you

```bash
pip install pyyaml
python tools/skillctl/eval.py --validate
python tools/skillctl/eval.py --skill prompt-injection-defense --adapter ollama --model llama3.2 --runs 5
python tools/skillctl/eval.py --skill rag-access-control --adapter command --command "claude -p {prompt}"
```

Free with a local Ollama model, or with any CLI agent. Reports land in `reports/evals/`. Feed one to
[`skill-evaluation`](skills/00-meta/skill-evaluation/) for a helps / hurts / inconclusive verdict with a
bootstrap confidence interval. On Windows, use `{prompt_file}` or `--stdin` for npm-installed `.cmd` CLIs.

**Quality tiers:** 🥉 Bronze (lint, scan, tests, evals; all 86 skills today) → 🥈 Silver (measured uplift on
one agent) → 🥇 Gold (uplift on two agents, at least one local, re-verified within 6 months).

### 🎨 Design Arena

The same website briefs built with no skill, with upstream skills and with ours, then scored by Playwright,
axe-core and Lighthouse:

```bash
npm install && npx playwright install chromium
npm run arena:selftest          # the scorer ranks a good site above a deliberately flawed one
npm run qa -- ./path/to/site    # QA any static site at 375 / 768 / 1440 px
```

See [arena/README.md](arena/README.md) to benchmark your own agent.

---

## 🗂 Repository layout

```text
skills/            86 skills in 16 domains (the product)
tools/skillctl/    installer, linter, scanner, eval harness, release + docs-site builders, generators, tests
tools/mcp/         MCP discovery server
fixtures/          deliberately vulnerable apps and test data used by security skills
arena/             Design Arena briefs, scorer and leaderboard
registry/          index.json (catalogue + checksums), external.yaml (curated external skills)
VERSION            library version (semver); CHANGELOG.md has the release notes
reports/coverage/  generated OWASP coverage report
templates/skill/   starting point for a new skill
.claude-plugin/    Claude Code plugin marketplace (generated)
bin/aiforge.mjs    the npx entry point
```

---

## 🛣 Roadmap

| Version | Status |
|---|---|
| v0.1 – v0.3 | ✅ Tooling and CI on 3 OSes · security, evals and voice-agent skills · vulnerable fixtures · eval harness |
| v0.4 | ✅ Training diagnostics, fine-tuning, quantisation, serving, free GPUs, build-your-own-LLM path |
| v0.5 | ✅ Data analytics, ML leakage, MCP + tool design, frontend/3D/AI-UI · MCP discovery server · plugin marketplace |
| v1.0 | ✅ All 86 priority skills at Bronze · ✅ full OWASP LLM + Agentic coverage · ✅ signed, reproducible releases · ✅ docs site · ⏳ ≥ 40 Gold skills |
| Next | Public Design Arena leaderboard · AI-platform skills (local Kubernetes serving, registries, ML CI/CD) |

---

## 🤝 Contributing

Contributions are welcome: new skills, better evals, eval reports from your agent, fixtures and tooling.

1. Read [CONTRIBUTING.md](CONTRIBUTING.md): format, quality tiers and the commands to run.
2. Open a **Skill proposal** issue so nobody duplicates work.
3. Start from [templates/skill/](templates/skill/) and send a PR.

Ground rules: free tools only, MIT/Apache/BSD/CC-BY sources with attribution, no secrets or telemetry,
cross-platform scripts. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## 🔒 Security

Skills are executable intent: a malicious SKILL.md is a prompt injection. Every skill is scanned in CI, and
the installers verify checksums. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## 🙏 Acknowledgements

Built on the open Agent Skills ecosystem. Upstream authors of adapted work are credited in
[NOTICE.md](NOTICE.md); recommended external skill repos are listed in
[registry/external.yaml](registry/external.yaml).

## 📄 License

[MIT](LICENSE). Free for personal and commercial use.

<div align="center">

If AIFORGE saves your agent from a silent mistake, a ⭐ helps others find it.

[![M8ven Score](https://m8ven.ai/badge/mcp/kumardhruv88-skills-jdayfk?v=58611f8f3849e8c79565ec3460b35610)](https://m8ven.ai/mcp/kumardhruv88-skills-jdayfk?s=readme)

</div>
