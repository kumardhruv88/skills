---
name: voice-latency-budget
description: Set, measure and enforce a voice-to-voice latency budget for a voice agent (VAD/turn detection, STT, LLM time to first token, TTS time to first audio, playout), find the stage that blows it, and fix it. Includes a checker that turns per-turn timestamps into p50/p95 per stage and fails CI when a budget is exceeded. Use when a voice bot feels slow, users talk over it, someone asks how fast a voice agent must be, or before shipping a voice pipeline (Pipecat, LiveKit Agents or custom).
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/latency_budget.py. Works with any voice stack that can log timestamps.
metadata:
  domain: 13-voice-agents
  type: diagnostic
  tier: bronze
  hardware: cpu
  tags: voice,latency,performance,pipecat,livekit,turn-detection,observability
  verified: "2026-12-18"
  version: "0.1.0"
---

# Voice Latency Budget

Users judge a voice agent by one number: how long after they stop talking they hear the reply. This skill
splits that number into stages, gives each stage a budget, measures real turns, and points at the stage to
fix. Fix the biggest measured stage first.

## When to use
- A voice agent "feels laggy", or users interrupt or repeat themselves.
- Before launch, to set targets and add a latency gate to CI.
- After changing a model, a voice, the VAD or turn-detection settings, or the hosting hardware.

## When not to use
- Choosing a speech-to-text or text-to-speech engine in the first place: use stt-selection or tts-selection
  (planned in this domain). Come back here to verify the choice.
- Text-only chat latency: the stages differ. Use LLM observability tooling instead.

## Procedure
1. **Agree on the metric.** Voice-to-voice = user stops speaking → user hears first bot audio. Report p50 and
   p95 over at least 20 real or simulated turns, with the first (cold) turn tracked separately.
2. **Set the budget** by copying [assets/budget.example.json](assets/budget.example.json). Start from a total of
   about p50 ≤ 800 ms and p95 ≤ 1300 ms, then split it across stages. The reasoning and typical ranges are in
   [references/latency-sources.md](references/latency-sources.md).
3. **Instrument the turn boundaries.** Log one JSON line per turn with timestamps in milliseconds from one
   monotonic clock: `user_speech_end`, `turn_end_detected`, `stt_final`, `llm_first_token`, `tts_first_audio`,
   `bot_audio_start`. In Pipecat, set `PipelineParams(enable_metrics=True)` and map the emitted metrics onto
   these events. Never use wall-clock time from different machines without synchronising them.
4. **Run the checker:**
   ```bash
   python scripts/latency_budget.py turns.jsonl --budget budget.json --min-turns 20
   # exit 0 = within budget, 1 = over budget / too few turns / negative spans, 2 = bad input
   ```
   Try it on the bundled sample: `python scripts/latency_budget.py assets/turns.example.jsonl --budget assets/budget.example.json`.
5. **Fix the worst stage first** (largest p95 overshoot), using the levers in the reference table:
   - Endpointing: shorten the VAD silence window *only together with* a semantic turn detector, and check the
     false-interruption rate.
   - STT: stream, use a smaller or quantized model, keep it warm.
   - LLM: smaller model, shorter prompt, keep the model loaded, and produce the first sentence before any tool call.
   - TTS: stream sentence by sentence, warm the voice at session start.
   - Playout: shrink jitter and device buffers; prefer WebRTC over WebSocket for real networks.
6. **Re-measure with the same script and budget.** Commit the budget file, and add the checker to CI against
   a recorded or simulated set of turns so regressions fail the build.

## Verification
- The checker exits 0 on at least 20 turns for every stage and for TOTAL, with no `missing` or negative-span
  problems.
- The p95 voice-to-voice number in the report matches a recording-based spot check within about 100 ms.
- Interruption tests still pass after endpointing changes: the bot does not cut off a speaker who pauses
  mid-sentence.

## Common mistakes
- Measuring inside one service (LLM time only) instead of voice-to-voice at the edges.
- Reporting averages: p50 looks fine while p95 is what users remember.
- Hiding the cold first turn inside the percentiles instead of tracking it separately.
- Cutting the VAD silence window to win latency and creating cut-offs instead.
- Mixing timestamps from different machines' wall clocks.

## Security notes
- Timing logs can contain turn transcripts if you add them. Keep only timestamps and IDs in latency logs, and
  apply the same retention as call recordings.
- A latency gate is also a denial-of-wallet signal: a sudden rise in LLM time to first token can mean very long
  injected inputs or runaway tool loops. Alert on it, not only on errors.
- Do not "fix" latency by turning off safety steps such as input filtering or PII redaction. Run them in
  parallel or on the streaming path, and budget them as their own stage.

## References
- Stivers et al. (2009), *Universals and cultural variation in turn-taking in conversation*, PNAS 106(26).
- Pipecat docs: metrics and `PipelineParams(enable_metrics=True)` (docs.pipecat.ai).
- [references/latency-sources.md](references/latency-sources.md)
