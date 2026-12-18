# Free text-to-speech candidates and licence traps

Checked 2026-12-18. The **weights and each voice** can carry a different licence from the code. Read the model
card before shipping. Several popular open TTS models are **not** licensed for commercial use.

| Option | Licence (code / weights) | Speed | Languages | Notes |
|---|---|---|---|---|
| Kokoro-82M | Apache-2.0 / Apache-2.0 | Very fast, real time on CPU | US and UK English, Spanish, French, Hindi, Italian, Japanese, Brazilian Portuguese, Mandarin. The voice-name prefix encodes the language | Pipecat `KokoroTTSService` (kokoro-onnx). A strong default for local agents |
| Piper (OHF-Voice/piper1-gpl) | GPL-3.0 / per-voice licences | Very fast, runs on a Raspberry Pi | Many languages and voices | The old rhasspy/piper repo (MIT) is archived. GPL matters if you embed or redistribute it; running it as a separate service is the usual pattern. Pipecat `PiperTTSService` runs it in-process |
| Chatterbox (Resemble AI) | MIT | Needs a GPU for real time | English first; check the multilingual release | Zero-shot voice cloning, and built-in watermarking of generated audio |
| F5-TTS | MIT code; **CC-BY-NC weights** | GPU | English, Chinese | Non-commercial weights |
| Coqui XTTS-v2 | MPL-2.0 code; **Coqui Public Model License (non-commercial)** weights | GPU | 17 languages | Non-commercial weights; Coqui the company shut down |

## What to measure
1. **Naturalness:** a blinded MOS listening test (`scripts/tts_listening_test.py`). Use 20 or more sentences from
   your real prompts and 5 or more raters who are not the developers. Run separate tests per language.
2. **Intelligibility:** a round trip. Synthesize your sentences, transcribe them with your STT, and score the
   WER with `../stt-selection/scripts/stt_score.py`. Mispronounced numbers and names show up here.
3. **Domain text:** numbers, dates, currencies, codes, names and abbreviations ("Dr.", "12B", "$1,249.50").
   Most failures are text normalization, not the voice. Normalize text before TTS and test it.
4. **Latency:** time to first audio for one sentence, and the real-time factor, on the target hardware. Confirm
   that streaming sentence by sentence works in your framework.
5. **Operations:** memory, GPU need, concurrent streams per machine, cold-start time.
6. **Licence and consent:** commercial use of the weights *and* the voice. Cloned voices only with written
   consent from the speaker.

## Listening test rules that keep results honest
- Blind it: raters must not know which system made which clip (`plan` writes opaque IDs and shuffles).
- Normalize loudness across systems before rating (for example to -16 LUFS for speech), or louder clips win.
- Same text, same sample rate, the same playback device type as your users (phone audio is 8 kHz).
- Report MOS with confidence intervals. Differences whose interval includes 0 are ties.
