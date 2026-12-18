---
name: tts-selection
description: Choose a free, self-hostable text-to-speech engine for a voice agent (Kokoro, Piper, Chatterbox and others) with a blinded listening test (MOS with confidence intervals), an intelligibility round trip through STT, latency checks and a licence review that catches non-commercial weights and per-voice terms. Includes a planner and scorer for listening tests and a 20-sentence voice-agent test set. Use when picking or replacing a TTS voice, comparing TTS quality, choosing a voice for a new language, or checking whether a TTS model may be used commercially.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/tts_listening_test.py. Candidate engines need their own installs.
metadata:
  domain: 13-voice-agents
  type: decision
  tier: bronze
  hardware: cpu
  tags: voice,tts,evaluation,mos,kokoro,piper,licensing
  verified: "2026-12-18"
  version: "0.1.0"
---

# TTS Selection

The voice is the product: users judge the whole agent by how it sounds and whether they understand it. Pick
with a blinded test on your own sentences, check that numbers and names come out right, and read the licence
of the weights and of each voice. Several popular open models cannot be used commercially.

## When to use
- Choosing or replacing the TTS engine or voice for a voice agent.
- Adding a language, or comparing a new open TTS model with the current one.
- Checking whether a TTS model or voice can be used in a commercial product.

## When not to use
- Overall pipeline design: [voice-architecture-selection](../voice-architecture-selection/SKILL.md).
- Speech recognition quality: [stt-selection](../stt-selection/SKILL.md).

## Procedure
1. **Shortlist 2-4 candidates** that fit your languages, hardware and licence needs from
   [references/candidates.md](references/candidates.md). Drop any with non-commercial weights if the
   product is commercial.
2. **Build the test text:** 20 or more sentences in the style your agent really speaks, including numbers,
   dates, prices, codes, names and questions. Start from [assets/sentences.txt](assets/sentences.txt). Use the
   text normalization you will run in production.
3. **Plan a blinded test:**
   ```bash
   python scripts/tts_listening_test.py plan --systems kokoro,piper --sentences sentences.txt --out mos/
   ```
   Synthesize each row of `mos/key.csv` as `mos/<clip_id>.wav`, normalize loudness, and give raters only
   `sheet.csv` and the audio. Keep `key.csv` private.
4. **Collect ratings** (1 = bad, 5 = excellent) from 5 or more raters who are not the developers, on the
   playback device your users have (phone, laptop speakers, earbuds).
5. **Score:**
   ```bash
   python scripts/tts_listening_test.py score --key mos/key.csv --ratings ratings.csv
   ```
   Try it on the synthetic sample: `--key assets/key.example.csv --ratings assets/ratings.example.csv`.
   Only differences whose 95% interval excludes 0 count.
6. **Check intelligibility and speed:** transcribe the clips with your STT and score them with
   `../stt-selection/scripts/stt_score.py`. Measure time to first audio and the real-time factor on the target
   hardware.
7. **Decide** on MOS, intelligibility, latency, languages, operations and licence together, and record the
   choice and runner-up in the architecture decision record.

## Verification
- The chosen system's MOS is not significantly worse than any alternative, and its round-trip WER on the test
  set (numbers and names included) meets your gate.
- Time to first audio fits the TTS stage of the [voice-latency-budget](../voice-latency-budget/SKILL.md).
- The licences of the code, the weights and the chosen voice allow your use, and they are recorded.

## Common mistakes
- Shipping a model with non-commercial weights in a commercial product.
- Unblinded comparisons, and loudness differences that bias raters.
- Developers as the only raters.
- Blaming the voice for text-normalization problems (numbers, abbreviations).
- Treating a MOS difference inside the confidence interval as a win.

## Security notes
- Voice cloning features can impersonate real people. Use stock or consented voices only, keep consent records,
  and disclose that the voice is AI (see [voice-cloning-and-spoofing-defense](../voice-cloning-and-spoofing-defense/SKILL.md)).
- Consider watermarking generated audio so your synthetic speech can be identified later.
- Download weights from official sources and prefer safetensors or ONNX over pickle checkpoints (see
  model-file-scanning).
- TTS input is LLM output. Strip markup and control text, and cap its length, so an injected reply cannot
  make the bot read out secrets or talk forever.

## References
- ITU-T P.800 (MOS methodology).
- Kokoro-82M (Apache-2.0): huggingface.co/hexgrad/Kokoro-82M; Piper: github.com/OHF-Voice/piper1-gpl.
- [references/candidates.md](references/candidates.md)
