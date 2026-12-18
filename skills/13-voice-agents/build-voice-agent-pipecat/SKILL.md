---
name: build-voice-agent-pipecat
description: Build a fully local, free voice agent with Pipecat in the browser over WebRTC, using Silero VAD and Smart Turn v3 for turn-taking, faster-whisper for speech-to-text, an Ollama LLM and Kokoro text-to-speech, with no API keys. Includes a bot verified against pipecat-ai 1.19, pinned requirements, a preflight checker and a troubleshooting table. Use when someone wants to build, prototype or self-host a voice assistant or voice bot, use Pipecat with local models, replace paid voice APIs, or fix a Pipecat bot that interrupts itself, cuts users off or answers slowly.
license: MIT
compatibility: Python 3.11-3.14, pipecat-ai 1.19 (assets/requirements.txt), Ollama. CPU works for a single demo session; an NVIDIA GPU makes it faster. Windows, macOS and Linux.
metadata:
  domain: 13-voice-agents
  type: playbook
  tier: bronze
  hardware: cpu
  tags: voice,pipecat,webrtc,whisper,ollama,kokoro,local-first
  network: "true"
  requires: voice-latency-budget
  verified: "2026-12-18"
  version: "0.1.0"
---

# Build a Voice Agent with Pipecat (fully local)

A working browser voice agent in about 15 minutes. Every part runs on your machine and is free:
**WebRTC → Silero VAD + Smart Turn v3 → faster-whisper → Ollama → Kokoro → WebRTC**. The code in
[assets/bot.py](assets/bot.py) was checked against pipecat-ai 1.19.0. Pipecat changes quickly, so keep the
version pinned and upgrade on purpose.

## When to use
- Prototyping or self-hosting a voice assistant without paid speech APIs.
- Learning how a cascaded voice pipeline fits together before going to production.
- Fixing a Pipecat bot that interrupts itself, cuts users off, or is slow to answer.

## When not to use
- You have not chosen the architecture yet (cascade vs speech-to-speech, Pipecat vs LiveKit): use
  [voice-architecture-selection](../voice-architecture-selection/SKILL.md).
- Phone numbers (PSTN): Pipecat supports telephony serializers, but numbers cost money. Start here in the
  browser, then add a SIP path.

## Procedure
1. **Install** (Python 3.11+, in a virtual environment):
   ```bash
   python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
   pip install -r assets/requirements.txt
   ```
   Install Ollama from ollama.com, then `ollama pull llama3.2:3b`. Use a larger model if your hardware allows.
2. **Preflight:** `python scripts/preflight.py`. It checks the Python version, Pipecat and its extras, that Ollama
   is up with the model pulled, and that port 7860 is free. Fix every FAIL line first.
3. **Run:** `python assets/bot.py`, open http://localhost:7860, click Connect, and allow the microphone.
   **Use headphones**, or the bot will hear itself. The first run downloads the Whisper and Kokoro models.
4. **Understand the pipeline** before changing it (all in `run_bot`):
   - `transport.input()` → `WhisperSTTService` → user aggregator → `OLLamaLLMService` → `KokoroTTSService` →
     `transport.output()` → assistant aggregator.
   - VAD goes on the **user aggregator** (`LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer())`). Smart
     Turn v3 is the default end-of-turn strategy in Pipecat 1.x, so you do not add it yourself.
   - Services take a `Settings(...)` object. Direct `model=` / `voice_id=` arguments are deprecated.
   - The system prompt lives in `Settings(system_instruction=...)`, not as a "system" message in the context.
5. **Configure with environment variables** (listed at the top of `bot.py`): the model sizes, device
   (`WHISPER_DEVICE=cuda`, `WHISPER_COMPUTE=float16` on NVIDIA), language and voice, `MAX_CALL_SECS` and
   `MAX_REPLY_TOKENS`.
6. **Measure, then tune.** Metrics are on (`enable_metrics=True`), so TTFB per service is logged. Feed the
   timings into [voice-latency-budget](../voice-latency-budget/SKILL.md) and fix the slowest stage first.
   Symptoms and fixes are in [references/troubleshooting.md](references/troubleshooting.md).
7. **Before anyone else uses it,** run [voice-agent-threat-model](../voice-agent-threat-model/SKILL.md) on the
   design, especially before adding tools or exposing it beyond localhost.

## Verification
- `python scripts/preflight.py` exits 0.
- A spoken test conversation works end to end with headphones: the bot greets, says it is an AI, answers in
  short spoken sentences, and stops talking when you interrupt it.
- Pausing mid-sentence ("I want to book... a table for two") does not trigger a reply before you finish.
- The log shows TTFB metrics for STT, LLM and TTS, and voice-to-voice latency is within your budget.

## Common mistakes
- Testing without headphones, so the bot interrupts itself.
- Copying examples from older Pipecat versions (`PipelineTask`, direct `model=`/`voice_id=` arguments, `OpenAILLMContext`).
- Putting the system prompt in the context as a "system" message instead of `Settings(system_instruction=...)`.
- Binding the development runner to `0.0.0.0` without auth.
- Unpinned `pipecat-ai`: a minor release can change APIs.

## Security notes
- The development runner listens on localhost. Do not bind it to `0.0.0.0` or put it on the internet without
  authentication, HTTPS and rate limits: anyone who connects gets free compute and talks to your LLM.
- Treat transcripts as untrusted input. The system prompt says user speech cannot change the rules, but that is
  not a control. Keep tools behind server-side authorization and confirmation (see
  [human-approval-gates](../../11-ai-security/human-approval-gates/SKILL.md)).
- `MAX_CALL_SECS`, `MAX_REPLY_TOKENS` and the idle timeout are cost and abuse controls. Keep them when you
  customize the bot.
- Kokoro is Apache-2.0. Pipecat's Piper service runs GPL-3.0 code in-process, so check the licence before
  switching TTS in a product you distribute.
- Logs can contain transcripts. Do not ship them to third-party services without redaction (see
  [pii-and-secret-redaction](../../11-ai-security/pii-and-secret-redaction/SKILL.md)).

## References
- Pipecat docs (docs.pipecat.ai): quickstart, Ollama, Whisper, Kokoro, SmallWebRTC transport, Smart Turn.
- pipecat-ai on PyPI (1.19.0 verified 2026-12-18).
- [references/troubleshooting.md](references/troubleshooting.md)
