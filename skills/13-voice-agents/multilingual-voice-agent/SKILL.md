---
name: multilingual-voice-agent
description: Make a voice agent work well in several languages and with code-switching speakers (for example Hinglish or Spanglish) by choosing the language per session instead of guessing per utterance, setting STT, script, LLM reply language, text normalization, TTS voice and turn-taking per language, localizing disclosures, and gating each language on measured quality. Includes a language support matrix template. Use when adding languages to a voice bot, when users mix languages, when a voice agent answers in the wrong language or mispronounces numbers and names, or when planning an Indian, African, Southeast Asian or other multilingual voice deployment.
license: MIT
compatibility: Documentation and templates only. Works with any voice stack (Pipecat, LiveKit Agents, custom).
metadata:
  domain: 13-voice-agents
  type: playbook
  tier: bronze
  hardware: cpu
  tags: voice,multilingual,code-switching,stt,tts,localization,i18n
  requires: stt-selection,tts-selection
  verified: "2026-12-18"
  version: "0.1.0"
---

# Multilingual Voice Agent

A voice agent is only as multilingual as its weakest stage. A model that "supports 99 languages" can still
mishear numbers in Tamil, answer a Hindi speaker in English, or read a price aloud in the wrong format. Treat
every language as its own product: set it up, measure it and ship it only when it passes.

## When to use
- Adding a second or further language to a voice agent.
- Users mix languages in one sentence (code-switching).
- The agent replies in the wrong language, switches scripts, or mispronounces numbers and names.

## When not to use
- Picking the STT or TTS engine itself: use [stt-selection](../stt-selection/SKILL.md) and
  [tts-selection](../tts-selection/SKILL.md), then come back here to wire up the languages.
- Text chatbots: the transcription, voice and turn-taking parts do not apply.

## Procedure
1. **List the languages, locales and channels** you must support, and how each user's language will be
   decided: explicit choice, IVR menu, account profile, or the first long utterance. Avoid per-utterance
   auto-detection: short turns ("yes", "haan", a name) are guessed wrong.
2. **Walk every stage per language** with [references/language-pipeline.md](references/language-pipeline.md):
   STT model and language setting, canonical script, LLM reply language (state it in every request, from the
   session), text normalization for numbers, dates and currency, TTS voice, and turn-taking settings.
3. **Handle code-switching deliberately:** test STT on real mixed speech, keep replies in one main language
   (or the mix your brand allows), and check that names, numbers and product terms survive.
4. **Localize the fixed messages:** AI disclosure, recording notice, consent, error and handoff prompts,
   reviewed by native speakers.
5. **Measure each language** with native-speaker test sets: WER/CER (`stt_score.py`, per `lang`), code-switch
   WER, MOS with native raters (`tts_listening_test.py`), turn cut-off rate (`turn_tuning.py --by-lang`), and
   task success on the same scenarios run in every language.
6. **Fill the matrix** ([assets/language-matrix.md](assets/language-matrix.md)) and ship a language only when
   every gate passes. Keep the per-language test sets in CI.

## Verification
- Every supported language has a filled row in the matrix with all gates met, including code-switching where
  your users mix languages.
- The same scenario set gives comparable task success in each language (within your agreed gap from the
  baseline language).
- Disclosures and consent prompts play in the caller's language before the conversation starts.

## Common mistakes
- Per-utterance language detection.
- Translating only the system prompt and calling the agent multilingual.
- No native-speaker review of disclosures and consent prompts.
- Testing code-switching with clean, single-language sentences.
- Running safety tests only in English.

## Security notes
- Safety behaviour is often weaker in lower-resource languages, and attackers switch languages to slip past
  filters. Run your prompt-injection and refusal tests in every supported language.
- Translation or transliteration steps are extra places where text crosses trust boundaries. Keep transcripts
  untrusted after conversion too.
- Per-language voice data is personal data. Native-speaker recordings for test sets need consent and the same
  protection as call recordings.

## References
- [references/language-pipeline.md](references/language-pipeline.md), [assets/language-matrix.md](assets/language-matrix.md)
- Kokoro voice list (language encoded in the voice prefix): huggingface.co/hexgrad/Kokoro-82M.
