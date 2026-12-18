# Skill Catalogue (Master Plan)

The complete planned catalogue: **16 domains, ~215 skills**. This is the backlog contributors pick from.

**Skill types**
- **Playbook**: step-by-step procedure to produce something
- **Diagnostic**: triage tree for a failure symptom
- **Decision**: choose between options under constraints
- **Review**: audit an existing artefact against a checklist
- **Workflow**: chains other skills end to end

**Priority**
- **P0**: core set, ships by v0.5 (the first 25 "flagship" skills for v0.1 are listed in [ROADMAP.md](ROADMAP.md))
- **P1**: v0.5–v1.0
- **P2**: after v1.0 or community-led

`🛡` marks skills with a security focus; `🌐` marks multilingual coverage.

---

## 00 · Skill engineering (meta)

| Skill | Type | Pri | Notes |
|---|---|---|---|
| `skill-authoring` | Playbook | P0 | Write a skill to this repo's standard |
| `skill-evaluation` | Playbook | P0 | Build eval cases; run with/without-skill comparisons |
| `skill-security-review` 🛡 | Review | P0 | Detect injection payloads, dangerous scripts and over-broad tools in a SKILL.md |
| `context-engineering` | Decision | P1 | What goes in system prompts, skills, memory and retrieval |
| `agent-config-hardening` 🛡 | Review | P1 | Permissions, hooks and MCP config for coding agents |

## 01 · Data analytics & dashboards

Free stack: DuckDB, Polars/pandas, SQLite/PostgreSQL, Jupyter, Evidence, Metabase OSS, Apache Superset,
Streamlit, Plotly/Vega-Lite.

| Skill | Type | Pri |
|---|---|---|
| `exploratory-sql-analysis` | Playbook | P0 |
| `data-profiling-and-quality` | Playbook | P0 |
| `metric-definition` (north-star, guardrail metrics, semantic layer) | Playbook | P1 |
| `ab-test-analysis` (power, SRM check, CUPED, peeking) | Playbook | P0 |
| `cohort-and-retention-analysis` | Playbook | P1 |
| `funnel-analysis` | Playbook | P1 |
| `time-series-baseline-forecasting` | Playbook | P1 |
| `chart-selection` | Decision | P0 |
| `dashboard-design` (KPI hierarchy, honest axes, accessibility) | Playbook | P0 |
| `dashboard-tool-selection` (Evidence vs Metabase vs Superset vs Streamlit) | Decision | P1 |
| `analysis-report-writing` | Playbook | P1 |
| `sql-query-performance` | Diagnostic | P1 |
| `text-to-sql-safety` 🛡 (read-only roles, query allowlists) | Review | P1 |
| `multilingual-data-cleaning` 🌐 (Unicode normalisation, scripts, locales) | Playbook | P2 |

## 02 · ML engineering (classical)

Free stack: scikit-learn, XGBoost/LightGBM, Optuna, MLflow, Evidently, DVC.

| Skill | Type | Pri |
|---|---|---|
| `ml-problem-framing` | Decision | P1 |
| `data-leakage-audit` | Review | P0 |
| `baseline-first-modeling` | Playbook | P1 |
| `train-validation-split-strategy` (temporal, grouped, stratified) | Decision | P1 |
| `feature-engineering` | Playbook | P2 |
| `imbalanced-classification` | Decision | P1 |
| `hyperparameter-search` (Optuna) | Playbook | P2 |
| `experiment-tracking` (MLflow) | Playbook | P1 |
| `model-error-analysis` | Diagnostic | P1 |
| `model-card` | Playbook | P1 |
| `data-and-model-drift-monitoring` (Evidently) | Playbook | P2 |
| `data-versioning` (DVC) | Playbook | P2 |

## 03 · Deep learning

Free stack: PyTorch, torchvision/timm, Hugging Face Transformers, Colab/Kaggle GPUs.

| Skill | Type | Pri |
|---|---|---|
| `training-sanity-checks` (overfit one batch, init loss, gradient flow) | Playbook | P0 |
| `loss-divergence-triage` (NaN/Inf, spikes, plateaus) | Diagnostic | P0 |
| `gpu-oom-triage` | Diagnostic | P0 |
| `pytorch-training-loop` (AMP, grad clipping, accumulation, checkpointing) | Playbook | P1 |
| `dataloader-throughput` | Diagnostic | P1 |
| `learning-rate-and-schedule-selection` | Decision | P1 |
| `checkpoint-and-resume` | Playbook | P1 |
| `reproducibility` (seeds, determinism, env lock) | Playbook | P1 |
| `transfer-learning-vision` | Playbook | P2 |
| `mixed-precision-selection` (fp16 vs bf16 vs fp8) | Decision | P2 |

## 04 · LLMs from scratch

The guided path "build your own LLM" on free hardware (CPU / Colab T4 / Kaggle), inspired by the proven
curricula of rasbt/LLMs-from-scratch, karpathy/nanoGPT and nanochat (linked, not copied).

| Skill | Type | Pri |
|---|---|---|
| `llm-from-scratch-path` | Workflow | P0 |
| `bpe-tokenizer-training` 🌐 (incl. multilingual fertility checks) | Playbook | P0 |
| `transformer-implementation` (attention, RoPE, RMSNorm, GQA, KV cache) | Playbook | P0 |
| `pretraining-data-pipeline` (dedup, quality filtering, PII scrub, mixing) | Playbook | P1 |
| `small-gpt-pretraining` (TinyStories-scale on a free GPU) | Playbook | P0 |
| `compute-budget-and-scaling` (Chinchilla-style budgeting, FLOPs estimates) | Decision | P1 |
| `base-model-evaluation` (perplexity, lm-evaluation-harness) | Playbook | P1 |
| `architecture-variant-selection` (MoE, MQA/GQA, SWA, long context) | Decision | P2 |

## 05 · LLM post-training

Free stack: Hugging Face TRL, PEFT, Unsloth, Axolotl, Colab/Kaggle T4.

| Skill | Type | Pri |
|---|---|---|
| `finetune-or-not` (prompting vs RAG vs fine-tuning) | Decision | P0 |
| `sft-dataset-curation` 🌐 | Playbook | P0 |
| `lora-qlora-finetuning` (free-T4 recipe) | Playbook | P0 |
| `preference-tuning-dpo` | Playbook | P1 |
| `rl-with-verifiable-rewards` (GRPO) | Playbook | P1 |
| `finetune-regression-check` (catastrophic forgetting, safety regression) 🛡 | Review | P0 |
| `adapter-merge-and-export` (merge, GGUF, quantise) | Playbook | P1 |
| `distillation` | Playbook | P2 |
| `multilingual-finetuning` 🌐 | Playbook | P2 |

## 06 · GPU & distributed training

| Skill | Type | Pri |
|---|---|---|
| `vram-estimation` (params, optimiser state, activations, KV cache) | Decision | P0 |
| `free-gpu-platforms` (Colab, Kaggle: limits, session survival) | Playbook | P0 |
| `parallelism-strategy` (DDP vs FSDP vs ZeRO vs TP/PP) | Decision | P1 |
| `multi-gpu-with-torchrun-accelerate` (CPU/gloo-testable) | Playbook | P1 |
| `distributed-hang-triage` (NCCL, rank mismatch) | Diagnostic | P1 |
| `gpu-profiling` (torch profiler, Nsight) | Diagnostic | P1 |
| `throughput-and-mfu` | Playbook | P2 |
| `attention-kernels` (SDPA, FlashAttention: when it applies) | Decision | P2 |

## 07 · Inference & serving

Free stack: Ollama, llama.cpp, vLLM, SGLang, TGI, LiteLLM, Locust/k6.

| Skill | Type | Pri |
|---|---|---|
| `serving-stack-selection` | Decision | P0 |
| `local-inference` (Ollama/llama.cpp) | Playbook | P0 |
| `quantization-selection` (GGUF q-levels, AWQ, GPTQ, FP8) | Decision | P0 |
| `vllm-serving` (production flags, prefix caching) | Playbook | P1 |
| `structured-output` (JSON schema, grammars) | Playbook | P1 |
| `llm-load-testing` (TTFT, TPOT, p95, saturation) | Playbook | P1 |
| `latency-optimization` (batching, caching, speculative decoding) | Diagnostic | P1 |
| `model-routing-and-fallback` | Decision | P2 |

## 08 · RAG

Free stack: Chroma, Qdrant, pgvector, LanceDB, sentence-transformers, BM25 (rank_bm25 / Tantivy),
Docling/Unstructured, Ragas.

| Skill | Type | Pri |
|---|---|---|
| `document-parsing-and-chunking` | Decision | P0 |
| `embedding-model-selection` 🌐 | Decision | P0 |
| `hybrid-retrieval` (BM25 + dense + fusion) | Playbook | P0 |
| `reranking` | Playbook | P1 |
| `query-transformation` | Playbook | P2 |
| **`rag-golden-dataset`** (silver → gold, human review, versioning) | Playbook | **P0** |
| `rag-evaluation` (retrieval vs generation metrics) | Playbook | P0 |
| `rag-failure-triage` | Diagnostic | P0 |
| `rag-access-control` 🛡 (document-level ACLs, tenant isolation) | Playbook | P0 |
| `rag-freshness-and-drift` | Playbook | P1 |
| `multilingual-rag` 🌐 (cross-lingual retrieval) | Playbook | P1 |
| `graph-rag` | Decision | P2 |

## 09 · Evals

Free stack: promptfoo, DeepEval, Ragas, Inspect AI, lm-evaluation-harness, Phoenix/Langfuse (self-hosted).

| Skill | Type | Pri |
|---|---|---|
| `eval-strategy` | Decision | P0 |
| `error-analysis` (open coding → failure taxonomy) | Playbook | P0 |
| **`golden-dataset-curation`** | Playbook | **P0** |
| `llm-as-judge-calibration` (TPR/TNR vs human labels) | Playbook | P0 |
| `synthetic-test-generation` | Playbook | P1 |
| `regression-evals-in-ci` | Playbook | P0 |
| `agent-trajectory-evals` | Playbook | P1 |
| `online-evals-and-feedback` | Playbook | P2 |
| `benchmark-contamination-check` | Review | P2 |
| `multilingual-evals` 🌐 (per-language slices) | Playbook | P1 |

## 10 · LLMOps & gateways

Free stack: LiteLLM proxy, Portkey gateway (OSS), Langfuse / Phoenix / OpenLIT (self-hosted),
OpenTelemetry GenAI semantic conventions, Redis.

| Skill | Type | Pri |
|---|---|---|
| **`llm-gateway-setup`** (self-hosted LiteLLM: virtual keys, routing, fallbacks) | Playbook | **P0** |
| `llm-observability-tracing` (OTel GenAI, Langfuse/Phoenix) | Playbook | P0 |
| `cost-and-token-budgeting` | Playbook | P0 |
| `prompt-versioning-and-release` (canary, rollback) | Playbook | P1 |
| `semantic-caching` | Decision | P1 |
| `llm-incident-response` | Diagnostic | P1 |
| `rate-limit-and-retry-strategy` | Playbook | P1 |

## 11 · AI security 🛡 (flagship)

Detailed design in [domains/ai-security.md](domains/ai-security.md). ~40 skills in 9 sub-packs, each mapped to
OWASP LLM 2025 / OWASP Agentic 2026 / MITRE ATLAS IDs.

| Sub-pack | Skills (priority) |
|---|---|
| **A. Threat modelling & governance** | `ai-threat-modeling` (P0), `agent-threat-model` (Rule of Two / lethal trifecta) (P0), `ai-attack-surface-inventory` (P1), `ai-risk-register` (P1), `ai-governance-mapping` (NIST AI RMF/600-1, ISO 42001, EU AI Act; not legal advice) (P2) |
| **B. Input & prompt security** | `prompt-injection-defense` (P0), `indirect-injection-defense` (documents/web/email/tools) (P0), `system-prompt-hardening` (P1), `jailbreak-resistance-testing` (P1), `cross-lingual-attack-testing` 🌐 (P2) |
| **C. Output security** | `output-handling-hardening` (XSS/SQLi/RCE via LLM output) (P0), `hallucinated-dependency-check` (slopsquatting) (P1), `pii-and-secret-redaction` (Presidio) (P0) |
| **D. Agents, tools & MCP** | `secure-agent-architecture` (design patterns, CaMeL) (P0), `excessive-agency-review` (P0), `mcp-server-security-audit` (P0), `mcp-server-hardening` (auth, audience, confused deputy) (P0), `tool-permission-design` (P1), `agent-sandboxing` (containers, egress allowlist, secret injection) (P0), `human-approval-gates` (P1), `memory-poisoning-defense` (P1), `multi-agent-trust-boundaries` (P2) |
| **E. RAG & data security** | `rag-access-control` (shared with 08) (P0), `vector-store-security` (P1), `data-poisoning-detection` (P1), `training-data-privacy` (P2) |
| **F. Supply chain** | `model-file-scanning` (modelscan/picklescan, safetensors) (P0), `ai-bom` (CycloneDX ML-BOM) (P1), `model-signing` (Sigstore) (P2), `skill-and-plugin-vetting` (P0) |
| **G. LLM security gateway** | **`llm-security-gateway`** (authn, quotas, PII filter, guardrail chain at the edge) (**P0**), `guardrails-pipeline` (NeMo Guardrails, Llama Guard/Prompt Guard) (P0), `unbounded-consumption-controls` (P0) |
| **H. Testing & red teaming** (authorised only) | `llm-red-teaming` (garak, PyRIT, promptfoo) (P0), `agent-red-teaming` (AgentDojo-style) (P1), `security-evals-in-ci` (P0), `adversarial-ml-classic` (ART) (P2) |
| **I. Coding-agent & incident security** | `securing-your-coding-agent` (P0), `ai-generated-code-security-review` (P1), `ai-incident-response` (P1) |

## 12 · Agents & MCP

| Skill | Type | Pri |
|---|---|---|
| `build-mcp-server-python` | Playbook | P0 |
| `build-mcp-server-typescript` | Playbook | P1 |
| `tool-design-for-agents` | Playbook | P0 |
| `agent-memory-patterns` | Decision | P1 |
| `multi-agent-orchestration` | Decision | P1 |
| `agent-reliability` (retries, idempotency, timeouts, loop guards) | Playbook | P1 |
| `agent-framework-selection` | Decision | P2 |

## 13 · Voice agents 🎙 (new to the industry)

Detailed design in [domains/voice-agents.md](domains/voice-agents.md). Free stack: Pipecat, LiveKit Agents,
Silero VAD, faster-whisper/whisper.cpp, Qwen3-ASR, Kokoro, Piper, Chatterbox, sherpa-onnx, Ollama.

| Sub-pack | Skills (priority) |
|---|---|
| **A. Architecture** | `voice-architecture-selection` (cascaded vs speech-to-speech vs hybrid) (P0), `voice-latency-budget` (P0) |
| **B. Pipeline** | `build-voice-agent-pipecat` (P0), `build-voice-agent-livekit` (P1), `stt-selection` 🌐 (P0), `tts-selection` 🌐 (P0), `vad-and-turn-detection-tuning` (P0), `barge-in-and-echo-handling` (P1), `streaming-pipeline-optimization` (P1) |
| **C. Orchestration** | `voice-conversation-design` (flows, confirmations, read-back) (P1), `voice-tool-calling` (filler speech, async tools) (P1), `voice-multi-agent-handoff` (P2), `human-transfer-and-escalation` (P1) |
| **D. Telephony** | `telephony-integration` (SIP, LiveKit SIP / Asterisk; free softphone path) (P1), `telephony-audio-quality` (codecs, 8 kHz, jitter) (P2) |
| **E. Multilingual** 🌐 | `multilingual-voice-agent` (language ID, routing) (P0), `code-switching-handling` (e.g. Hinglish) (P1), `tts-text-normalization` (numbers, dates, currency, scripts) (P1), `accent-robustness-testing` (P2) |
| **F. Evaluation** | `voice-agent-evaluation` (WER, turn metrics, task success, latency p95) (P0), `simulated-caller-testing` (P1) |
| **G. Voice security** 🛡 | `voice-agent-threat-model` (P0), `audio-prompt-injection-defense` (P0), `voice-cloning-and-spoofing-defense` (no voice-only auth, liveness, anti-spoofing) (P0), `voice-pii-and-recording-compliance` (P1), `voice-denial-of-wallet-controls` (P1), `ai-voice-disclosure-and-consent` (P1) |

## 14 · AI platform infrastructure

Free stack: Docker, kind/k3d (local Kubernetes), KServe/plain Deployments, MLflow registry, Feast,
Prefect/Dagster OSS, GitHub Actions, Grafana/Prometheus.

| Skill | Type | Pri |
|---|---|---|
| `containerize-model-service` | Playbook | P1 |
| `k8s-model-serving-local` (kind) | Playbook | P1 |
| `gpu-on-kubernetes` (device plugin, scheduling, MIG/time-slicing concepts) | Decision | P2 |
| `model-registry-and-promotion` | Playbook | P1 |
| `ml-pipeline-orchestration` | Decision | P2 |
| `feature-store` (Feast) | Playbook | P2 |
| `vector-db-operations` (backups, reindexing, scaling) | Playbook | P2 |
| `ci-cd-for-ml` | Playbook | P1 |
| `ai-infra-monitoring` (GPU util, queue depth, cost) | Playbook | P2 |

## 15 · Frontend design & 3D (consolidated + measured)

Detailed design in [domains/frontend-and-3d.md](domains/frontend-and-3d.md). Consolidated from the most-starred
MIT/Apache frontend skill repos (with attribution) and validated in the **Design Arena**.

| Sub-pack | Skills (priority) |
|---|---|
| **A. Design direction** | `design-direction` (P0), `design-system-generation` (P0), `anti-slop-design-review` (P0), `typography-and-color` (P1), `layout-and-spacing` (P1), `ui-copywriting` (P1), `platform-design-review` (P2) |
| **B. Engineering quality** | `accessibility-audit` (P0), `web-performance-vitals` (P0), `responsive-and-mobile-layout` (P0), `motion-and-scroll-animation` (P1), `react-performance` (link-only) (P2) |
| **C. 3D web** | `threejs-current-api` (P0), `3d-performance-budget` (P0), `react-three-fiber-scenes` (P1), `gltf-asset-pipeline` (P1), `3d-accessibility-and-fallbacks` (P1) |
| **D. AI-product UI** | `chat-ui-streaming` (P0), `safe-llm-output-rendering` 🛡 (P0), `rag-citations-ui` (P1), `agent-approval-ui` 🛡 (P1), `voice-agent-ui` (P1), `eval-and-observability-dashboards` (P2) |
| **E. Design QA** | `design-qa-in-browser` (P0), `visual-regression-testing` (P1) |

---

## Workflows (chains of skills)

| Workflow | Chain |
|---|---|
| `ship-a-rag-app` | parsing → embeddings → hybrid retrieval → golden dataset → rag-evaluation → rag-access-control → llm-security-gateway → observability |
| `finetune-a-model-for-free` | finetune-or-not → vram-estimation → sft-dataset-curation → lora-qlora → finetune-regression-check → adapter-merge-and-export → local-inference |
| `build-your-own-llm` | llm-from-scratch-path (tokenizer → transformer → pretraining → evaluation) |
| `secure-an-agent` | agent-threat-model → secure-agent-architecture → excessive-agency-review → agent-sandboxing → llm-red-teaming → security-evals-in-ci |
| `ship-a-voice-agent` | voice-architecture-selection → stt/tts-selection → build-voice-agent-pipecat → turn-detection tuning → voice-agent-threat-model → voice-agent-evaluation |
| `analytics-to-dashboard` | data-profiling → exploratory-sql → metric-definition → chart-selection → dashboard-design |
| `ship-a-website` | design-direction → design-system-generation → responsive layout → accessibility-audit → web-performance-vitals → design-qa-in-browser |
| `ship-an-ai-chat-ui` | chat-ui-streaming → safe-llm-output-rendering → rag-citations-ui → design-qa-in-browser |

## Counts

| Priority | Approx. skills |
|---|---|
| P0 | ~84 |
| P1 | ~94 |
| P2 | ~37 |
| **Total** | **~215** |
