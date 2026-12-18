# Troubleshooting the local Pipecat voice bot

| Symptom | Likely cause | Fix |
|---|---|---|
| First reply takes 10+ seconds | Models load or download on first use. Whisper weights go to the Hugging Face cache; Kokoro goes to `~/.cache/pipecat/kokoro-onnx/`; Ollama loads the model into memory | Normal once. Warm-up: run one session before demoing. Keep the LLM loaded (Ollama's `keep_alive` defaults to 5 minutes) |
| The bot keeps interrupting itself | Its own voice comes back through the microphone (echo), so VAD hears "user speech" | Use headphones. Keep browser echo cancellation on (it is on by default for WebRTC microphone capture) |
| The bot cuts the user off mid-sentence | Turn ended too early | Smart Turn v3 is the default stop strategy and should wait for unfinished sentences. Make sure the `vad_analyzer` is set on `LLMUserAggregatorParams`, and check the logs for which strategy ended the turn |
| The bot answers late after the user stops | Smart Turn judged the sentence unfinished and waited up to `SmartTurnParams.stop_secs` (3 s by default), or a slow STT/LLM | Measure the stages with [voice-latency-budget](../../voice-latency-budget/SKILL.md) before changing settings |
| Words are transcribed wrongly | STT model too small, wrong language, accent | Try a bigger `WHISPER_MODEL`, set `BOT_LANGUAGE`, and score candidates with [stt-selection](../../stt-selection/SKILL.md) |
| Text appears that nobody said | Whisper hallucination on noise | Make sure VAD runs (it gates audio to STT). Raise Whisper's `no_speech_prob` setting carefully. Test with silence clips |
| The bot reads out asterisks, lists or URLs | LLM formatting for a screen | Keep the "spoken style" rules in the system prompt. Use a model that follows instructions. Consider a text filter before TTS |
| "Connection failed" from another device | Browsers allow microphone access only on secure origins (HTTPS or localhost); NAT blocks WebRTC | Serve over HTTPS (for example a reverse proxy with a local certificate), or tunnel. Add a TURN server (coturn, free) for strict NATs |
| Ollama errors or empty replies | Ollama not running, model not pulled, wrong URL (`/v1` suffix needed for the OpenAI-compatible API) | `python scripts/preflight.py` |
| ImportError for a service | Missing extra | `pip install -r assets/requirements.txt` |
| Another language | Defaults are English | Use a multilingual Whisper (no `.en` suffix), set `BOT_LANGUAGE`, pick a Kokoro voice for that language (the voice-name prefix encodes language, for example `hf_` Hindi female, `ef_` Spanish female; see the Kokoro voice list), and an LLM that speaks it well |

## Upgrading Pipecat
`bot.py` was checked against pipecat-ai 1.19.0 (`PipelineWorker`, `WorkerRunner`, `LLMContext`,
`LLMContextAggregatorPair`, service `Settings` objects). Pipecat marks the older direct keyword arguments
(`model=`, `voice_id=`, `language=` on services) and `PipelineTask` as deprecated, with removal planned for 2.0.
After upgrading, run the bot once and read the deprecation warnings in the log before changing anything else.
