# Turn-taking: VAD, silence timeouts and semantic turn detection

## Three different jobs
| Job | Question it answers | Typical tool | Fails how |
|---|---|---|---|
| Voice activity detection (VAD) | "Is someone speaking in this 30 ms frame?" | Silero VAD (MIT) | Noise counted as speech; quiet speech missed |
| Endpointing / end of turn | "Has the user finished their turn?" | Silence timeout, or a semantic model on the audio (Pipecat Smart Turn v3, BSD-2) or on the transcript | Cuts people off at pauses, or waits too long |
| Barge-in (interruption) | "Is the user talking over the bot, and should it stop?" | VAD while the bot speaks, plus a minimum speech length or words | The bot stops for a cough or its own echo; or it never stops |

Tune them separately and measure each one.

## Silence-only endpointing has a hard trade-off
People pause inside turns: while thinking, between clauses, when reading out numbers, or when switching
language. Any single silence timeout either cuts some of them off or adds that much latency to every turn.
Run `turn_tuning.py sweep` on your own speakers. If no threshold gives an acceptable cut-off rate at an
acceptable latency (common), you need a **semantic** turn detector, which decides from intonation and words
whether the sentence is finished. Then the silence timeout only triggers the analysis and acts as a fallback.

## Pipecat 1.x defaults (checked on pipecat-ai 1.19.0)
- `SileroVADAnalyzer(params=VADParams(...))`: `confidence=0.7`, `start_secs=0.2`, `stop_secs=0.2`,
  `min_volume=0.6`. It is attached to the user aggregator: `LLMUserAggregatorParams(vad_analyzer=...)`.
- The default user-turn stop strategy is Smart Turn v3 (`LocalSmartTurnAnalyzerV3`, bundled, CPU).
  `SmartTurnParams(stop_secs=3.0)` is the longest it waits for an unfinished turn.
- To change strategies, pass `user_turn_strategies=UserTurnStrategies(stop=[...])` in
  `LLMUserAggregatorParams`.

## Getting pause data from recordings (offline, free)
Use the `silero-vad` pip package on recordings of whole user turns (one file per turn, or cut by your
transcript timestamps):
```python
from silero_vad import load_silero_vad, read_audio, get_speech_timestamps

model = load_silero_vad()
wav = read_audio("turn_017.wav", sampling_rate=16000)
segs = get_speech_timestamps(wav, model, sampling_rate=16000, return_seconds=True)
pauses_ms = [round((b["start"] - a["end"]) * 1000) for a, b in zip(segs, segs[1:])]
```
Write one `{"id", "lang", "pauses_ms"}` line per turn. Recordings must come from your real users or
consenting volunteers speaking naturally. Read speech has far fewer pauses than conversation.

## Things that change the right settings
- **Language and code-switching:** speakers switching languages, or speaking a second language, pause more.
  Sweep per language (`--by-lang`).
- **Telephony:** 8 kHz audio and codec noise lower VAD confidence. Re-tune `confidence` and `min_volume` on
  phone audio, not on laptop microphones.
- **Digits and spelling:** callers reading card or order numbers pause in groups. Use a longer silence or a
  keypad (DTMF) entry for those steps.
- **Elderly users and users with speech impairments** need longer windows. Do not tune only on staff.
