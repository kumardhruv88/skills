# Free speech-to-text candidates and how to test them

Checked 2026-12-18. Code and weights can have different licences, so read each model card before shipping.

## Engines and models

| Option | Licence | Streaming | Runs on | Good for | Watch out for |
|---|---|---|---|---|---|
| faster-whisper (CTranslate2 reimplementation of Whisper) | MIT, Whisper weights MIT | Segment-based (VAD-chunked) | CPU (int8), NVIDIA GPU (float16/int8) | Accuracy across about 99 languages; the default for a Python stack | Hallucinates on silence or noise. Use `vad_filter=True` and `condition_on_previous_text=False` |
| whisper.cpp | MIT | Segment-based; has a streaming example | CPU, Apple Metal, CUDA, Vulkan; quantized ggml models | Laptops, Apple Silicon, edge, no Python | Same Whisper failure modes |
| Whisper model sizes | MIT | n/a | | Trade speed for accuracy: tiny < base < small < medium < large-v3; `large-v3-turbo` is much faster with a small accuracy cost | `.en` models are English only. Distil-Whisper checkpoints are mostly English |
| Vosk (Kaldi based) | Apache-2.0 | True streaming with partials | CPU, small (about 50 MB) models, Raspberry Pi | Lowest resources, command grammars | Clearly lower accuracy on open vocabulary |
| NVIDIA Parakeet (NeMo) | CC-BY-4.0 weights (attribution required) | Chunked | GPU recommended | Very strong English accuracy and speed | Check the language list of each version. Needs NeMo |
| Moonshine | Check the model card (English models are permissive) | Designed for live, short segments | CPU, edge | Low-latency English on small devices | Fewer languages |
| Language-specific models (for example AI4Bharat for Indian languages) | Varies per model | Varies | Varies | Languages where Whisper is weak | Verify the licence and the test set yourself |

## How to test (what the published leaderboards will not tell you)
Public WER numbers come from clean read speech. Your callers are not clean read speech. Build a test set of
**your** audio:

1. **Collect 30-60 minutes** of real target audio. If you have no users yet, record volunteers who give
   consent. Cover each language and accent, phone codecs (8 kHz narrowband audio, resampled to 16 kHz for
   Whisper), background noise, far-field microphones, and fast or hesitant speakers.
2. **Transcribe the references by hand** using one written convention: how numbers, dates, filler words and
   spelling are written. Normalization cannot fix an inconsistent reference.
3. **Add 10+ silence and noise clips** with an empty reference. They measure hallucination.
4. **Mark keywords**: the things the agent must not get wrong, such as numbers, names, product codes and dates.
   A system with a low WER that garbles phone numbers is the wrong choice.
5. **Run every candidate** on the same audio and settings. Record the outputs into one JSONL file
   (`hyps.{system}`), and record the **real-time factor** (processing time / audio duration) and the time from
   end of speech to the final transcript on the target hardware.
6. **Score with `scripts/stt_score.py`.** Compare WER per language, keyword recall and hallucinations together,
   not WER alone.

## faster-whisper settings worth knowing
```python
from faster_whisper import WhisperModel

model = WhisperModel("small", device="cpu", compute_type="int8")   # GPU: device="cuda", compute_type="float16"
segments, info = model.transcribe(
    "clip.wav",
    language="en",                      # set it when you know it: detection on short clips is error-prone
    beam_size=5,
    vad_filter=True,                    # Silero VAD removes silence that triggers hallucinations
    condition_on_previous_text=False,   # reduces repetition loops on long audio
)
text = " ".join(s.text.strip() for s in segments)   # segments is a generator: transcription runs here
```

## Reading the numbers
- **WER differences under about 1-2 points on a small test set are noise.** Look at the error types (S/D/I)
  and keyword recall before switching engines over a small gap.
- **Many deletions** usually mean endpointing cuts speech off, or audio is clipped. Check the VAD, not the model.
- **Many insertions on silence clips** mean hallucination. Fix it with VAD and thresholds.
- **Languages written without spaces** (Chinese, Japanese, Thai): WER depends on how the text is split into
  words, so judge by CER. For Indic and other scripts, check that normalization keeps vowel signs (this
  scorer does).
