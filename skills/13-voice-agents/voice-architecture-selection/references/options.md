# Voice architecture options (free and self-hostable)

Licences were checked on 2026-12-18. Model **weights** can carry a different licence than the code, so always
read the model card before shipping.

## 1. Pipeline shape

| | Cascade (VAD → STT → LLM → TTS) | Speech-to-speech (one audio model) |
|---|---|---|
| Latency | Sum of first-chunk times, typically 0.6-1.5 s locally with streaming | Can be lower, because there is no text hop |
| Control and tools | Any text LLM, tool calling, structured output, prompts you can diff | Weaker or model-specific tool use |
| Guardrails | Input and output text at clear points: filter, redact, log | Few hooks; you need a separate transcript path |
| Evaluation | Score transcripts, WER per stage, replay stages | Mostly end-to-end audio evals |
| Swapping parts | Swap any stage (a new language means a new STT or TTS) | All or nothing |
| Prosody and emotion | Depends on the TTS; may sound flatter | Usually more natural |
| Open options | Many (see below) | Few. Kyutai Moshi is an open full-duplex model; check its weight licence and language coverage |

**Default: cascade.** Choose speech-to-speech only with a written reason, and keep a transcript for logs and
safety.

**Hybrid:** an audio-in, text-out model (speech understanding plus an LLM in one) followed by a normal TTS. It
keeps a text point for guardrails while removing the separate STT. It is useful when tone of voice matters
for understanding.

## 2. Framework

| | Pipecat | LiveKit Agents | Custom loop |
|---|---|---|---|
| Licence | BSD-2-Clause | Apache-2.0 (LiveKit server also Apache-2.0) | yours |
| Language | Python (client SDKs for web, iOS, Android) | Python and Node.js | any |
| Model | Pipeline of processors passing frames | Agent sessions joining WebRTC rooms | hand-written |
| Transports | SmallWebRTC (P2P), WebSocket, local audio, plus hosted options | LiveKit WebRTC rooms (self-hostable server), SIP via LiveKit SIP | whatever you build |
| Turn taking | Silero VAD plus Smart Turn (BSD-2-Clause, runs locally) | Silero VAD plus LiveKit turn-detector model (check its model licence) | you build it |
| Local services | Whisper / faster-whisper, Ollama, Kokoro, Piper and more | Plugins, including OpenAI-compatible endpoints (so Ollama works) | any |
| Best when | Single-user agents and fast iteration; you want the pipeline explicit | Multi-party rooms, scale-out workers, you already run LiveKit | One fixed device loop; minimal dependencies |

Both are mature. Pick the one whose transport model matches your channel, and do not switch without a reason.

## 3. Transport

| Channel | Transport | Free path | Notes |
|---|---|---|---|
| Browser / app, real networks | WebRTC (UDP, jitter buffer, echo cancellation in the browser) | Pipecat SmallWebRTCTransport; self-hosted LiveKit server | You need a TURN server for strict NATs: coturn is free and self-hosted |
| Server to server, LAN | WebSocket | FastAPI WebSocket transport | TCP head-of-line blocking adds latency spikes on lossy links |
| Local demo | Local mic and speaker | `pipecat-ai[local]` (PyAudio) | Use headphones, or echo will trigger barge-in |
| Phone (PSTN) | SIP trunk to a PBX, then to the agent | Self-hosted Asterisk (GPL-2.0) or FreeSWITCH (MPL-1.1) plus a softphone for testing | A PSTN number and minutes are paid. Keep that optional and document it |

## 4. Hardware reality

| Setup | What is realistic |
|---|---|
| Laptop CPU | One demo conversation: small STT (Whisper tiny/base/small int8), a 1-4B LLM, Kokoro or Piper TTS. Expect about 1-2 s voice-to-voice |
| Free cloud GPU notebook (T4-class) | Good for experiments and evals. Sessions are time-limited, so not for production hosting |
| Single consumer or datacenter GPU | Several concurrent calls with a medium STT, a 7-8B LLM and a fast TTS. Measure; never assume |
| Production at scale | Separate STT, LLM and TTS servers, autoscaled. Measure the p95 per stage under load |

## 5. Free component short list
- **VAD:** Silero VAD (MIT).
- **Turn detection:** Pipecat Smart Turn v3 (BSD-2-Clause).
- **STT:**
  - faster-whisper (MIT).
  - whisper.cpp (MIT).
  - Whisper weights (MIT).
  - Vosk (Apache-2.0), very light but less accurate.
- **LLM:** Ollama (MIT), or llama.cpp server (MIT), serving open-weight models. Check each model's licence.
- **TTS:**
  - Kokoro-82M (Apache-2.0 weights).
  - Piper: the maintained OHF-Voice/piper1-gpl is GPL-3.0; the archived rhasspy/piper was MIT. Each voice
    has its own terms.
- **Media and telephony:**
  - LiveKit server (Apache-2.0).
  - coturn (BSD-3-Clause).
  - Asterisk (GPL-2.0).
  - FreeSWITCH (MPL-1.1).

GPL components are fine to run as separate services. If you embed or redistribute them inside a closed product,
read the licence first.
