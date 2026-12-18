# 13-voice-agents

Voice pipelines, orchestration, telephony, multilingual speech and voice security.

Available (each with eval cases; `voice-agent-evaluation` is tested against `fixtures/vuln-voice`):
- [voice-architecture-selection](voice-architecture-selection/SKILL.md): Choose cascaded, speech-to-speech or hybrid, transport and hosting; ADR template.
- [voice-latency-budget](voice-latency-budget/SKILL.md): Per-stage voice-to-voice latency budget with a p50/p95 checker for CI.
- [build-voice-agent-pipecat](build-voice-agent-pipecat/SKILL.md): Free local Pipecat bot (Whisper + Ollama + Kokoro + Silero/Smart Turn) with preflight.
- [stt-selection](stt-selection/SKILL.md): Pick speech-to-text on your own audio: corpus WER/CER, keyword recall, hallucinations.
- [tts-selection](tts-selection/SKILL.md): Blinded listening test with MOS and bootstrap CIs; licence checks for voices.
- [vad-and-turn-detection-tuning](vad-and-turn-detection-tuning/SKILL.md): Tune silence thresholds and turn detection from measured pauses, per language.
- [multilingual-voice-agent](multilingual-voice-agent/SKILL.md): Language ID, routing and per-language STT/TTS/prompt matrix, incl. code-switching.
- [voice-agent-threat-model](voice-agent-threat-model/SKILL.md): Voice threats V1-V10 with a design checker (voiceprint-only auth, spoken confirmations).
- [audio-prompt-injection-defense](audio-prompt-injection-defense/SKILL.md): Defences for spoken/played injection; transcript guard with normalisation.
- [voice-cloning-and-spoofing-defense](voice-cloning-and-spoofing-defense/SKILL.md): No voice-only auth: single-use challenge phrases, out-of-band verification.
- [voice-agent-evaluation](voice-agent-evaluation/SKILL.md): Scripted caller scenarios with attack cases and Wilson-CI gates; tested on `vuln-voice`.

Design notes: [docs/domains/voice-agents.md](../../docs/domains/voice-agents.md).
Claude Code: `/plugin install aiforge-voice-agents --marketplace kumardhruv88/skills`

More planned skills and priorities: see [docs/CATALOG.md](../../docs/CATALOG.md).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
