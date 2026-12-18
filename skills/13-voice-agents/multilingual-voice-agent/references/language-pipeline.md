# Making every stage of a voice pipeline multilingual

A voice agent is only as multilingual as its weakest stage. Check each stage per language.

| Stage | What goes wrong | What to do |
|---|---|---|
| Language choice | Auto-detection on short utterances ("yes", "haan", a name) guesses wrong and the whole turn goes wrong | Decide the language once and keep it: from the user's explicit choice, an IVR menu, the account profile, or the first long utterance. Re-detect only on clear evidence (several long turns in another language) |
| STT | Accuracy differs a lot by language; code-switched speech (Hinglish, Spanglish, Taglish) may be transliterated, translated or mangled; outputs mix scripts | Set the STT language when you know it. Measure WER/CER per language and on a code-switching set (see stt-selection). Use a language-specific model where general models are weak |
| Script and spelling | Hindi arrives in Devanagari one turn and Latin script the next; the LLM and your tools expect one form | Pick a canonical script per language for the LLM and the tools, and convert at the boundary (transliteration tools such as indic-transliteration for Indic scripts) |
| LLM | Answers in the wrong language, mixes languages, weaker reasoning or safety in lower-resource languages | State the reply language explicitly in every request (from the session, not from guessing). Test task success and refusals per language. Choose a model with good coverage of your languages |
| Text normalization | Numbers, dates, currency and units read in the wrong language or format ("₹1,50,000", "3/4") | Normalize per language and locale before TTS. Test with real prompts containing numbers |
| TTS | No voice for the language, or a voice that mangles embedded English words | Choose a voice per language (Kokoro voice prefixes encode language). Keep each reply in one language where possible, and test common loan words |
| Turn-taking | Pause patterns differ by language and speaker. Second-language speakers pause more | Tune per language (see vad-and-turn-detection-tuning). Check which languages your semantic turn detector was trained on |
| Prompts and content | Translated prompts lose tone, legal wording or policy meaning | Have native speakers review prompts and fixed messages (disclosures, consent, recording notices) |

## Code-switching
Many users mix languages inside one sentence. Do not try to "detect the language" of such turns. Instead:
- Choose STT settings that tolerate mixing, and test on a real code-switched set.
- Keep the LLM conversation in the user's main language (or the mix they use, if your brand voice allows it).
- Make sure names, numbers and product terms survive the round trip: these break first.

## Test set per language (minimum)
- 30+ real utterances per language and channel, plus 20+ code-switched utterances where relevant.
- Native-speaker references for STT, native raters for TTS listening tests, and native review of replies.
- Task-level tests: the same scenarios run in every supported language, compared side by side.

## Disclosures and consent in every language
The AI disclosure, recording notice and consent prompt must be in the caller's language, reviewed by a native
speaker, and played before the conversation starts.
