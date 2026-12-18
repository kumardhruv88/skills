---
name: stt-selection
description: Choose and validate a free, self-hostable speech-to-text engine for a voice agent (faster-whisper, whisper.cpp, Vosk, Parakeet, Moonshine and others) by testing candidates on your own audio. Includes a scorer for WER and CER per system and language, error types, keyword recall for numbers and names, and hallucinations on silence, with a CI gate. Use when picking or replacing an STT or ASR model, when transcripts are wrong for some accents or languages, when Whisper outputs text during silence, or when comparing STT accuracy against speed.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/stt_score.py. Candidate engines need their own installs (pip install faster-whisper, etc.).
metadata:
  domain: 13-voice-agents
  type: decision
  tier: bronze
  hardware: cpu
  tags: voice,stt,asr,whisper,faster-whisper,evaluation,wer,multilingual
  verified: "2026-12-18"
  version: "0.1.0"
---

# STT Selection

The speech-to-text stage sets the ceiling for the whole voice agent. If the transcript is wrong, the best LLM
answers the wrong question. Leaderboard WER on clean read speech will not predict how an engine handles your
callers, so test on your own audio and judge more than WER.

## When to use
- Choosing an STT/ASR engine for a new voice agent, or replacing one.
- Transcripts fail for some accents, languages, phone audio or noise.
- Whisper "hears" phrases in silence, or repeats itself.
- Deciding whether a bigger or smaller model is worth its latency.

## When not to use
- Overall architecture (cascade vs speech-to-speech, framework): use
  [voice-architecture-selection](../voice-architecture-selection/SKILL.md) first.
- Latency only, with accuracy already fine: use [voice-latency-budget](../voice-latency-budget/SKILL.md).

## Procedure
1. **Shortlist 2-4 candidates** that fit your languages, hardware and licence needs, from
   [references/candidates.md](references/candidates.md). For a Python stack with a GPU, start with
   faster-whisper (`small` or `large-v3-turbo`). For CPU or edge, try whisper.cpp quantized models and Vosk.
2. **Build a test set from your own audio:** 30-60 minutes covering every language, accent, phone codec and
   noise condition you expect, plus 10 or more silence/noise clips with an empty reference. Transcribe the
   references with one written convention (numbers, fillers, spelling). Mark the keywords that must be exact,
   such as numbers, names and IDs.
3. **Run each candidate** on the same audio with production-like settings (for faster-whisper:
   `vad_filter=True`, `condition_on_previous_text=False`, a fixed `language` when known). Save all outputs
   into one JSONL file (format: the docstring of `scripts/stt_score.py`, sample at
   [assets/results.example.jsonl](assets/results.example.jsonl)). Record the real-time factor and the time to
   final transcript on the target hardware.
4. **Score:**
   ```bash
   python scripts/stt_score.py results.jsonl                      # WER, CER, S/D/I, keyword recall, hallucinations
   python scripts/stt_score.py results.jsonl --system faster-whisper-small-int8 --max-wer 0.15   # CI gate
   ```
5. **Decide with the whole table,** not WER alone: per-language WER (or CER for scripts without spaces),
   keyword recall, hallucinations on silence, real-time factor and latency, memory, and licence. Record the
   choice and the runner-up in the architecture decision record.
6. **Lock it in:** keep the test set and gate in CI so a model or setting change cannot silently lower
   accuracy. Re-run it when you add a language or a new audio channel.

## Verification
- Every candidate was scored on the same test set, including silence clips and keywords.
- The chosen system meets the WER gate on every target language (not just overall), keeps hallucinations on
  silence near zero, and meets the STT stage budget from voice-latency-budget.
- Normalization conventions are documented. The sample shows why: "4521" vs "four five two one" counts as
  errors until the references and the expected formatting agree.

## Common mistakes
- Choosing by leaderboard WER on clean read speech.
- Averaging per-utterance WER instead of corpus WER.
- Ignoring hallucinations on silence because WER does not count them.
- Comparing systems with different number and spelling conventions in the references.
- Letting language auto-detection run on short utterances.

## Security notes
- Test audio is personal data. Get consent, store it with access control, and do not upload it to third-party
  transcription services when testing "free local" options.
- Transcripts are untrusted input to the LLM. A better STT also transcribes injected instructions more
  faithfully. Keep the prompt-injection controls from the threat model regardless of the engine.
- Hallucinated text on silence can trigger actions nobody asked for. Treat a non-zero hallucination count as a
  safety bug, not only an accuracy problem.
- Download model weights from the official repository, pin the revision, and prefer safetensors or
  CTranslate2/ggml formats over pickle-based checkpoints (see model-file-scanning).

## References
- faster-whisper (MIT): github.com/SYSTRAN/faster-whisper; whisper.cpp (MIT): github.com/ggml-org/whisper.cpp.
- Vosk (Apache-2.0): alphacephei.com/vosk.
- [references/candidates.md](references/candidates.md)
