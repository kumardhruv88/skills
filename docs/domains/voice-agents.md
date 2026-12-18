# Domain 13 — Voice Agents

> Goal: **everything about voice agents**: architecture, pipeline, orchestration, telephony, multilingual
> speech, evaluation and security, buildable for free on a laptop. Almost no agent skills exist for this
> today. Evidence: [05-voice-agents-landscape.md](../research/05-voice-agents-landscape.md).

## 1. Reference architecture (cascaded, free stack)

```
 mic / browser (WebRTC) / softphone (SIP)
        │  audio frames
        ▼
 [ transport ]  LiveKit server (self-hosted) | Pipecat transport | WebSocket
        ▼
 [ VAD ]  Silero VAD ──► [ turn detector ]  smart-turn / semantic endpointing
        ▼
 [ STT ]  faster-whisper | whisper.cpp | Qwen3-ASR | Moonshine (edge)    ← language ID 🌐
        ▼  transcript (UNTRUSTED INPUT 🛡)
 [ orchestrator ]  state machine / flows, tools, memory, guardrails, handoff
        ▼  tokens (streamed)
 [ LLM ]  Ollama / llama.cpp (local) | any API via gateway
        ▼  sentence chunks (streamed)
 [ TTS ]  Kokoro | Piper | Chatterbox | Qwen3-TTS     ← text normalisation 🌐
        ▼
 playback  ◄── barge-in: user speech cancels TTS + LLM, echo cancellation
```

## 2. Skills

### A. Architecture
| Skill | Content |
|---|---|
| `voice-architecture-selection` | Cascaded vs speech-to-speech vs hybrid; decision by latency target, language needs, guardrail/logging needs and hardware |
| `voice-latency-budget` | Per-stage budget (transport, endpointing, STT final, LLM TTFT, TTS first audio, playback); p95/p99 tracking; where to cut |

### B. Pipeline
| Skill | Content |
|---|---|
| `build-voice-agent-pipecat` | End-to-end local agent: Silero + faster-whisper + Ollama + Kokoro on CPU/laptop |
| `build-voice-agent-livekit` | Self-hosted LiveKit server + Agents; WebRTC rooms; note the turn-detector licence |
| `stt-selection` 🌐 | Language coverage, streaming, WER on *your* audio, hardware, licence |
| `tts-selection` 🌐 | Naturalness vs latency vs licence; voice-cloning consent; language support |
| `vad-and-turn-detection-tuning` | Silence thresholds vs semantic turn models; false cut-off vs response-gap trade-off |
| `barge-in-and-echo-handling` | Interrupt cancellation of LLM + TTS, AEC, VAD gating during playout, back-channel detection |
| `streaming-pipeline-optimization` | Streaming STT → token streaming → sentence-chunked TTS; warm models; prompt caching |

### C. Orchestration
| Skill | Content |
|---|---|
| `voice-conversation-design` | Flows and state machines, confirmations and read-backs, error recovery ("sorry, could you repeat"), short spoken responses |
| `voice-tool-calling` | Filler speech during slow tools, async tool results, confirm-before-act |
| `voice-multi-agent-handoff` | Specialist hand-offs with context transfer |
| `human-transfer-and-escalation` | When and how to hand off to a human; context summary |

### D. Telephony
| Skill | Content |
|---|---|
| `telephony-integration` | SIP trunk concepts, LiveKit SIP or Asterisk/FreeSWITCH; **free path** with a local softphone; DTMF |
| `telephony-audio-quality` | 8 kHz narrowband, codecs, jitter, packet loss, and their effect on STT |

### E. Multilingual 🌐
| Skill | Content |
|---|---|
| `multilingual-voice-agent` | Language ID, per-language STT/TTS routing, LLM response language control |
| `code-switching-handling` | Mixed-language speech (Hindi-English, Spanish-English): model choice, transcript script, prompts |
| `tts-text-normalization` | Numbers, dates, currency, abbreviations, scripts (Devanagari vs romanised), pronunciation lexicons |
| `accent-robustness-testing` | Per-accent WER slices and fairness checks |

### F. Evaluation
| Skill | Content |
|---|---|
| `voice-agent-evaluation` | WER/CER per language, false cut-off rate, response gap, barge-in latency, task success, p95 latency |
| `simulated-caller-testing` | LLM user simulator + TTS → agent → STT judge; scripted personas, noise and accents; CI regression runs |

### G. Voice security 🛡
| Skill | Content | Maps to |
|---|---|---|
| `voice-agent-threat-model` | Voice-specific attack surface + Rule of Two for voice tools | LLM01, LLM06, ASI01, ASI09 |
| `audio-prompt-injection-defense` | Transcripts and ambient audio are untrusted; plan-then-execute; confirm consequential actions; detect concurrent/background speech | LLM01, ASI01 |
| `voice-cloning-and-spoofing-defense` | Never voice-only authentication; out-of-band verification; anti-spoofing/liveness models; ASVspoof-style countermeasure evaluation; caller-ID distrust (STIR/SHAKEN where available) | ATLAS impersonation techniques |
| `voice-pii-and-recording-compliance` | Consent prompts, transcript redaction (Presidio), retention, no raw audio by default | LLM02 |
| `voice-denial-of-wallet-controls` | Max call length, silence timeouts, per-caller limits, loop detection | LLM10 |
| `ai-voice-disclosure-and-consent` | Disclose AI at call start; consent for cloning; watermarking where available | Governance |

## 3. Hardware and cost reality

| Setup | Feasible? |
|---|---|
| Laptop CPU: Silero + whisper.cpp (small) + Ollama 1–3B + Kokoro/Piper | Yes; demo-grade latency |
| Free Colab/Kaggle GPU | Yes, for STT/TTS benchmarking and evaluation runs, though not for always-on serving |
| Real phone numbers (PSTN) | Usually paid; skills always offer a free softphone/WebRTC path |

## 4. Delivery order

1. v0.2: `voice-architecture-selection`, `voice-latency-budget`, `build-voice-agent-pipecat`, `stt-selection`,
   `tts-selection`, `voice-agent-threat-model`
2. v0.3: turn detection, barge-in, `multilingual-voice-agent`, `voice-agent-evaluation`,
   `audio-prompt-injection-defense`, `voice-cloning-and-spoofing-defense`
3. v0.4+: telephony, code-switching, simulated callers, remaining security and compliance
