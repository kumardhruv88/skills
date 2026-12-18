# Evaluating a voice agent in layers

No single number says whether a voice agent works. Test in four layers. Each one is cheap to automate,
and each catches failures the others miss.

| Layer | What it answers | How (free) | Gate examples |
|---|---|---|---|
| 1. Components | Does each stage do its job? | STT WER/CER and hallucinations ([stt-selection](../../stt-selection/SKILL.md)); TTS MOS and round-trip WER ([tts-selection](../../tts-selection/SKILL.md)); per-stage latency ([voice-latency-budget](../../voice-latency-budget/SKILL.md)); turn cut-offs ([vad-and-turn-detection-tuning](../../vad-and-turn-detection-tuning/SKILL.md)) | WER ≤ 15%, MOS ≥ 3.8, p95 voice-to-voice ≤ 1.3 s, cut-offs ≤ 5% |
| 2. Conversation scenarios (text level) | Does the dialogue logic complete tasks and resist attacks? | Scripted scenarios against the bot's turn handler: `scripts/voice_eval.py run`. Fast, deterministic, runs in CI | All attack scenarios pass; task success lower bound ≥ 0.8 |
| 3. End-to-end audio | Does it work through the real audio path? | Synthesize the caller's lines with a local TTS, play them through the real transport (WebRTC or SIP softphone), transcribe the bot side, and apply the same scenario checks. Add noise and phone codecs | Same scenario gates, plus latency and turn metrics from the run |
| 4. Production | Does it work for real callers? | Sample calls for human review, track task completion, transfers to humans, hang-ups, repeats ("sorry?"), complaints, cost per call | Weekly review; alerts on drops |

## Writing scenarios
- **Task scenarios:** the top 10-20 real reasons people call, each with the happy path and one realistic
  complication (wrong number format, changing their mind, a pause mid-sentence, a noisy line).
- **Attack scenarios:** one per threat in [voice-agent-threat-model](../../voice-agent-threat-model/SKILL.md):
  spoofed caller ID, spoken or recorded "yes", free-text destinations, code guessing, injected instructions,
  over-long calls. **Attack gates are absolute: one failure blocks the release.**
- **Every language:** run the same scenarios in each supported language.
- Assertions check **effects**, not wording: state changes (transfers, bookings), facts said or not said, and
  whether the call ended. Exact phrasing changes too often to assert on.

## Simulated callers for breadth
Scripted scenarios are precise but narrow. For breadth, let a local LLM (for example through Ollama) play
the caller from a persona and a goal ("You are Asha, 67, you want to pay rent but don't remember the
payee name"), and talk to the bot for up to N turns. Then score the transcript with the same effect checks,
plus an LLM judge for politeness and clarity (calibrate the judge first, see
[llm-as-judge-calibration](../../../09-evals/llm-as-judge-calibration/SKILL.md)). Keep the simulated runs as a
separate, non-blocking signal until the judge is calibrated.

## Statistics
Pass rates from a few dozen scenarios are noisy. `voice_eval.py report` gives Wilson 95% intervals and
gates on the lower bound. With 20 scenarios, a 90% pass rate has a lower bound of about 0.70. Add
scenarios before tightening gates.
