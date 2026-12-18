# Where voice latency comes from (and what to do about each part)

"Voice-to-voice" latency is the time from when the user **stops speaking** to when they **hear** the first
bot audio. That is the only number users feel. Measure it at the edges (mic in, speaker out), not inside one
service.

## Why ~800 ms is the usual target
Across languages, the typical gap between turns in human conversation is about 200 ms (Stivers et al., 2009,
"Universals and cultural variation in turn-taking in conversation", PNAS 106(26)). A machine cannot match that
end to end. In practice, under ~800 ms feels responsive, 1-1.5 s feels slow but usable, and above ~2 s users
start repeating themselves or talking over the bot. Treat these as starting targets and set your own from user
tests. They are not standards.

## The stages, in order

| Stage | Span (events) | Typical local range | Main levers |
|---|---|---|---|
| Endpointing | user_speech_end → turn_end_detected | 200-800 ms | VAD `stop_secs`; a semantic turn detector (for example Pipecat Smart Turn) so silence can be short without cutting people off |
| STT finalize | turn_end_detected → stt_final | 50-300 ms | Streaming STT that is already partway done; smaller or distilled model; int8/float16 compute; GPU |
| LLM time to first token | stt_final → llm_first_token | 150-1000+ ms | Smaller model; short system prompt; prompt prefix caching; keep the model loaded (Ollama `keep_alive`); avoid tool calls on the first sentence |
| TTS time to first audio | llm_first_token → tts_first_audio | 80-400 ms | Stream LLM text to TTS by sentence or clause; fast local voices (Kokoro, Piper); warm the model |
| Playout | tts_first_audio → bot_audio_start | 20-150 ms | Jitter buffer size; transport (WebRTC is lower than WebSocket over TCP on lossy links); audio device buffers |

Ranges are rough figures for a single-GPU or fast-CPU local stack. Re-measure on your hardware.

## Rules of thumb
- **Endpointing is usually the biggest single term.** A fixed 800 ms silence timeout means 800 ms of latency
  before anything else starts. Current Pipecat (1.x) pairs a short VAD silence (`VADParams.stop_secs`, default
  0.2 s) with the Smart Turn v3 analyzer, which decides whether the sentence is finished. Smart Turn is the
  default stop strategy, and it waits up to its own `SmartTurnParams.stop_secs` (default 3 s) when the speaker
  sounds unfinished. Older Pipecat versions used a fixed 0.8 s VAD silence, so check your version.
- **Stream everything.** STT partials, LLM tokens, and TTS by sentence. The total becomes roughly a sum of
  *first-chunk* times, not of full durations.
- **Budget p95, not just p50.** Users remember the slow turns. A pipeline with p50 600 ms and p95 2500 ms
  feels broken.
- **Cold starts are a separate bug.** The first turn after an idle period often loads models. Warm them at
  session start, and track the first turn separately so it does not hide inside the percentiles.
- **Do not cut endpointing below what your callers need.** Short silence windows interrupt slow speakers,
  people thinking mid-sentence, and second-language speakers. Check the false-interruption rate whenever you
  tighten it.

## How to capture the timestamps
- **Pipecat:** enable pipeline metrics (`PipelineParams(enable_metrics=True)`). Services then emit TTFB and
  processing metrics as `MetricsFrame`s. Log them with an observer, or with OpenTelemetry tracing if you
  installed the tracing extra. Map them onto the event names in `assets/budget.example.json`.
- **Any stack:** log one JSON line per turn with monotonic-clock timestamps (`time.monotonic_ns() // 1_000_000`)
  at each boundary. All events of one turn must come from the same clock. The checker flags negative spans
  instead of hiding them.
- **True voice-to-voice:** record both sides of a call (for example with a loopback device or the transport's
  recording feature). Measure from the end of user speech energy to the start of bot speech energy. Use this
  to calibrate the in-process numbers once.
