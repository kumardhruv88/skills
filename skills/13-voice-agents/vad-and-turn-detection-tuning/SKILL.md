---
name: vad-and-turn-detection-tuning
description: Tune voice activity detection, end-of-turn detection and barge-in for a voice agent so it neither cuts users off nor waits too long. Covers silence timeouts vs semantic turn detection (Pipecat Smart Turn v3, Silero VAD), the Pipecat 1.x defaults, collecting pause data from real recordings, per-language and telephony tuning, and a script that sweeps silence thresholds (cut-off rate vs latency) and checks production turn logs. Use when a voice bot interrupts users, answers too slowly after they finish, stops talking for background noise, or when choosing VAD stop_secs or a turn detector.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/turn_tuning.py. Pause extraction uses the free silero-vad package. Examples use pipecat-ai 1.19.
metadata:
  domain: 13-voice-agents
  type: diagnostic
  tier: bronze
  hardware: cpu
  tags: voice,vad,turn-detection,pipecat,latency,silero
  verified: "2026-12-18"
  version: "0.1.0"
---

# VAD and Turn Detection Tuning

Turn-taking is where voice agents feel either natural or broken. Cut people off and they repeat themselves;
wait too long and they think the bot crashed. Tune with measurements from your own users, not by feel.

## When to use
- The bot replies while the user is still mid-sentence, or after an awkward silence.
- The bot stops talking because of coughs, background noise or its own echo.
- Choosing a VAD silence timeout (`stop_secs`), a semantic turn detector, or settings per language or
  channel.

## When not to use
- The whole reply is slow, not just the start: measure every stage first with
  [voice-latency-budget](../voice-latency-budget/SKILL.md).
- Wrong words in transcripts: that is STT accuracy, see [stt-selection](../stt-selection/SKILL.md).

## Procedure
1. **Separate the three problems** (see [references/turn-taking.md](references/turn-taking.md)): voice
   activity, end of turn, and barge-in. Decide which one is failing from logs and recordings.
2. **Collect pause data.** Take 50 or more natural user turns per language and channel (phone vs browser),
   from real users or consenting volunteers. Extract the silent gaps inside each turn with `silero-vad` (snippet
   in the reference), and save one `{"id", "lang", "pauses_ms"}` line per turn.
3. **Sweep silence thresholds:**
   ```bash
   python scripts/turn_tuning.py sweep pauses.jsonl --by-lang --max-cutoff 0.05
   ```
   The table shows the cut-off rate and the latency added at each silence timeout. Try it on
   [assets/pauses.example.jsonl](assets/pauses.example.jsonl) (synthetic).
4. **Choose the approach:**
   - If a threshold meets your cut-off target within the latency budget, use it as the silence timeout.
   - Otherwise (usual for conversational and multilingual speech) use a semantic turn detector. In
     Pipecat 1.x, Smart Turn v3 is the default stop strategy, with a short VAD `stop_secs` (0.2 s default) that
     only triggers the analysis. Check its behaviour in step 6.
5. **Tune VAD and barge-in on the real channel:** adjust `confidence` and `min_volume` on phone audio if that
   is where calls come from. Require a minimum speech duration or recognised words before stopping the bot.
   Use echo cancellation (and headphones for testing) so the bot does not interrupt itself.
6. **Check production behaviour with logs:** log `user_speech_end_ms`, `turn_end_ms` and whether the user kept
   talking (`user_resumed`) for each turn, then:
   ```bash
   python scripts/turn_tuning.py log turns.jsonl --max-cutoff 0.05 --max-p95-ms 800
   ```
   Re-run after every change, per language and channel.

## Verification
- `turn_tuning.py log` passes on recent real traffic for each language and channel: cut-offs at or below
  the target, and endpoint delay p95 within the latency budget.
- Scripted tests pass: a pause mid-sentence ("I'd like to book... a table for two") does not end the turn; a
  cough or a door slam does not stop the bot; saying "stop" while the bot talks does.
- The settings and the data they were chosen from are committed together.

## Common mistakes
- Tuning on staff speaking clearly instead of real callers.
- One silence timeout for every language and channel.
- Shortening the silence window without a semantic turn detector, which cuts people off.
- Treating barge-in and end-of-turn as the same setting.
- Tuning on laptop audio when calls come over the phone.

## Security notes
- Pause data comes from voice recordings, which are personal (and often biometric) data. Get consent, keep
  only the timing numbers when possible, and delete the audio after extraction.
- A bot that barges in on any noise can be disrupted on purpose (denial of service by background audio).
  Keep a minimum speech duration for interruptions.
- Very long silence windows let an attacker keep a session open cheaply. Keep idle and maximum call limits
  (see [voice-agent-threat-model](../voice-agent-threat-model/SKILL.md)).

## References
- Silero VAD (MIT): github.com/snakers4/silero-vad.
- Pipecat Smart Turn (BSD-2-Clause): github.com/pipecat-ai/smart-turn.
- [references/turn-taking.md](references/turn-taking.md)
