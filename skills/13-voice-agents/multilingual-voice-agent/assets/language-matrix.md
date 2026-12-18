# Language support matrix: <agent name>

Fill one row per language and channel. A language ships only when every column is green (meets its gate).

| Language (locale) | Channel | Language set by | STT model + WER/CER | Code-switch WER | LLM task success | TTS voice + MOS | Turn cut-off rate | Disclosure reviewed by native speaker | Status |
|---|---|---|---|---|---|---|---|---|---|
| en-IN | phone | IVR menu | faster-whisper small: WER __% | n/a | __/__ scenarios | kokoro `af_heart`: MOS __ | __% | yes/no | |
| hi-IN | phone | IVR menu | ___: CER __% | __% (Hinglish set) | __/__ | kokoro `hf_alpha`: MOS __ | __% | yes/no | |

Gates (edit to your needs): WER ≤ 15% (CER for scripts without spaces), code-switch WER ≤ 20%, task success
≥ 90% of the English baseline, MOS ≥ 3.8, cut-off rate ≤ 5%.
