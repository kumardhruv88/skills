# 05 — Voice Agents Landscape (Pipelines, Orchestration, Multilingual, Security)

> Snapshot: **2026-12-18**. Voice is the next interface for AI agents, and there are almost **no agent
> skills** covering it end to end. This is a deliberate differentiator for the project.

## 1. Why voice agents are a gap

- Skill repos are text-first. Searching GitHub for voice-agent *skills* returns almost nothing beyond
  vendor SDK docs.
- Voice agents fail in ways text agents don't: latency, turn-taking, interruptions, echo, accents, noise,
  telephony codecs, code-switching between languages, and audio-borne attacks.
- The open-source stack is now production-capable (Pipecat, LiveKit Agents, Whisper-family STT, Kokoro-class
  TTS, Silero VAD). A developer can build a full voice agent **for free on a laptop**.

## 2. Architectures

| Architecture | Flow | Pros | Cons |
|---|---|---|---|
| **Cascaded** | VAD → STT → LLM → TTS | Swappable parts, any LLM, text-level guardrails and logging, multilingual control | Latency adds up across stages; loses prosody/emotion |
| **Speech-to-speech (S2S)** | Audio → audio model → audio | Lowest latency, keeps tone | Fewer open models; harder to guard, log and evaluate; text guardrails don't apply directly |
| **Hybrid** | S2S for conversation + text tool calls/guardrails on a side channel | Balance | More complex orchestration |

Open S2S and audio-LLM references: kyutai-labs/moshi, fixie-ai/ultravox *(verify current status)*.

## 3. The open-source stack (free)

| Layer | Options | Notes |
|---|---|---|
| Orchestration | **Pipecat** (BSD-2-Clause, Python frame-processor pipeline), **LiveKit Agents** (Apache-2.0; agent joins a WebRTC room; telephony support) | Pipecat favours custom transports and integration breadth; LiveKit favours WebRTC, telephony and multi-party. LiveKit's turn-detector model is licensed for use only with LiveKit Agents |
| Transport | WebRTC (LiveKit server, self-hosted), WebSockets, SIP | WebRTC handles jitter, echo and packet loss for browsers |
| Telephony | SIP via LiveKit SIP or Asterisk/FreeSWITCH (open source) | A PSTN number usually costs money. Free development path: browser/WebRTC or a local SIP softphone |
| VAD | Silero VAD | Lightweight, CPU-friendly |
| Turn detection | VAD silence thresholds → STT-based endpointing → **semantic/acoustic turn models** (e.g. pipecat-ai/smart-turn, LiveKit turn detector) | The biggest UX lever: premature cut-offs vs sluggish replies |
| STT | Whisper / **faster-whisper** / whisper.cpp (99 languages), **Qwen3-ASR** (Apache-2.0; strong Open ASR Leaderboard results in 2026), NVIDIA Parakeet (fast English on GPU), **Moonshine** (edge/on-device), sherpa-onnx (offline, many platforms) | Choose by language coverage, streaming support, hardware and licence |
| TTS | **Kokoro-82M** (Apache-2.0, small, fast), **Chatterbox** (MIT, voice cloning across 23 languages), **Qwen3-TTS** (Apache-2.0, streaming), **Piper** (fast, offline; project moved to OHF-Voice with a GPL licence; *verify*) | Note: the original Coqui company shut down. Prefer maintained forks only |
| LLM | Any local model via Ollama/llama.cpp, or any API | Small models keep time-to-first-token low |
| Alignment / evaluation | Montreal Forced Aligner, WER tooling (jiwer), Hugging Face Open ASR Leaderboard | |

## 4. Engineering concerns a skill must cover

### 4.1 Latency budget
Give every stage a share of the response gap (transport → VAD/endpointing → STT final → LLM time-to-first-token
→ TTS time-to-first-audio → playback), and track **p95/p99 per stage**, not averages. Levers include streaming
STT, streaming LLM tokens into streaming TTS, sentence-level TTS chunking, speculative or early responses, and
prompt caching.

### 4.2 Turn-taking and barge-in
- Endpointing: decide when the user has finished. Shaving latency increases the cost of a premature
  end-of-turn decision.
- Barge-in: time from the user's first interrupting syllable to agent silence. It needs echo cancellation;
  otherwise the agent hears itself and interrupts itself in a loop.
- Telephony: gate VAD during TTS playout, use a higher confidence threshold for barge-in than for normal turn
  detection, and distinguish back-channels ("mhm") from real interruptions.

### 4.3 Orchestration
State machines and flows (greeting → identify → task → confirm → close), tool calls mid-conversation with
filler speech, multi-agent handoff, context and memory across a call, transfer to a human, call recording
and consent prompts.

### 4.4 Multilingual
Language identification, code-switching (e.g. Hindi-English, Spanish-English), per-language STT/TTS
routing, number/date/currency normalisation for TTS, script handling (Devanagari vs romanised text),
accent robustness, and evaluating WER per language and per accent rather than in aggregate.

### 4.5 Evaluation
WER/CER per language, turn-taking metrics (false cut-offs, response gap), task success, latency percentiles,
interruption handling, and **simulated callers** (an LLM user simulator plus TTS) for regression tests.

## 5. Voice-agent security (new attack surface)

| Threat | Description | Controls |
|---|---|---|
| **Audio prompt injection** | Instructions hidden in speech, ambient audio or background media hijack the agent. 2026 research shows *stealthy concurrent* audio injections against multimodal agents (AudioAgentSecurity benchmark: 8 scenarios, 10 attack patterns) | Treat transcripts as untrusted input; apply the same agent-security patterns (Rule of Two, plan-then-execute); confirm before consequential actions |
| **Voice cloning / deepfake impersonation** | Voices can be cloned from seconds of audio, which defeats voice-only authentication | Never use voice as the sole auth factor; add out-of-band verification (OTP, app push); deploy anti-spoofing/liveness models; ASVspoof-style countermeasure evaluation |
| **Caller-ID spoofing** | Fake caller identity in telephony | STIR/SHAKEN attestation where available; don't trust caller ID for authorisation |
| **Social engineering over many turns** | Users gradually wear down guardrails | Per-turn policy checks, conversation-level risk scoring, escalation to a human |
| **PII in audio and transcripts** | Recordings contain card numbers, health data and identities | Redact transcripts (Presidio), avoid storing raw audio unless needed, set retention policies, get recording consent |
| **Tool abuse via voice** | Spoken requests trigger refunds, bookings or data access | Least-privilege tools, confirmation read-back, limits, human approval for high-impact actions |
| **Denial of wallet** | Long or idle calls and loops burn STT/LLM/TTS minutes | Max call duration, silence timeouts, per-caller rate limits |
| **Transport security** | Unencrypted SIP/RTP | SRTP/TLS for SIP, encrypted WebRTC, no secrets in logs |
| **Synthetic voice misuse (our own TTS)** | Agent voice used for fraud; disclosure obligations | AI disclosure at call start, watermarking where available, consent for any voice cloning |

## 6. What this means for the catalogue

A new domain, **`voice-agents`** (see [CATALOG.md](../CATALOG.md)), with skills for architecture choice,
pipeline building (Pipecat/LiveKit), STT/TTS selection, latency budgeting, turn-taking tuning, telephony,
multilingual voice, evaluation and simulated callers, and a dedicated **voice-agent security** sub-pack.
Multilingual skills are also cross-cutting: they appear in RAG (multilingual retrieval), evals
(per-language metrics) and security (cross-lingual jailbreaks).

## Sources

- Orchestration frameworks — https://www.assemblyai.com/blog/orchestration-tools-ai-voice-agents ,
  https://www.forasoft.com/blog/article/pipecat-vs-livekit-agents ,
  https://www.vaquill.ai/blog/open-source-voice-ai-agent-frameworks ,
  https://celloip.com/blog/livekit-vs-pipecat/ , https://micdrop.dev/blog/open-source-voice-agent-frameworks
- Latency and turn-taking — https://picovoice.ai/guide/voice-agents/voice-ux-latency-turn-taking/ ,
  https://docs.livekit.io/agents/logic/turns/tuning/ ,
  https://aaif.io/blog/where-voice-agents-fail-in-production-part-1-latency-turns-and-interruptions ,
  https://dev.to/lenajhoffmann/barge-in-vad-and-the-latency-budget-engineering-realtime-voice-3i1b ,
  https://hackernoon.com/your-voice-agent-is-slow-because-it-waits-its-turn
- STT / TTS — https://www.assemblyai.com/blog/top-open-source-stt-options-for-voice-applications ,
  https://micdrop.dev/blog/top-open-source-speech-to-text-models , https://www.cekura.ai/blogs/open-source-tts ,
  https://arxiv.org/pdf/2606.18466 (forced alignment)
- Voice security — https://arxiv.org/pdf/2607.28165 (concurrent audio prompt injection) ,
  https://arxiv.org/pdf/2610.15390 (audio-LLM agent security survey) , https://arxiv.org/pdf/2611.29465 ,
  https://www.famulor.io/blog/ai-voice-agent-security-in-2026-the-complete-playbook ,
  https://heyhaigh.ai/thoughts/securing-voice-ai (vendor sources; treat claims as indicative)
