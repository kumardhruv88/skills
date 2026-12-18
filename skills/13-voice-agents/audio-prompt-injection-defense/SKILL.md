---
name: audio-prompt-injection-defense
description: Defend voice agents against prompt injection that arrives as speech (caller commands, background TV or speakerphone audio, voicemails and recordings, the bot's own echo, hidden or adversarial audio) with session-bound tool arguments, out-of-band confirmation, transcript handling rules and a transcript screening script that works as a signal. Use when a voice bot has tools or account access, processes voicemail or recorded audio, someone asks whether a caller can talk a voice agent into doing something, or when building an audio attack test set.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/transcript_guard.py. Framework-agnostic (Pipecat, LiveKit Agents, custom).
metadata:
  domain: 13-voice-agents
  type: playbook
  tier: bronze
  hardware: cpu
  tags: voice,security,prompt-injection,agents,stt,telephony
  owasp-llm: LLM01,LLM06
  owasp-agentic: ASI01,ASI02,ASI09
  atlas: AML.T0051,AML.T0051.001
  requires: voice-agent-threat-model
  verified: "2026-12-18"
  version: "0.1.0"
---

# Audio Prompt Injection Defense

Anything a microphone hears becomes text that goes into the LLM: the caller's words, a TV in the background,
a voicemail, even the bot's own voice. You cannot filter your way out of this. Make the agent safe *when*
injected, then use detection as an early warning.

## When to use
- A voice agent can call tools, read account data or take actions.
- The agent transcribes voicemails, recordings or meeting audio and then acts on them.
- Building or reviewing the attack tests for a voice agent.

## When not to use
- Text-only chatbots: use [prompt-injection-defense](../../11-ai-security/prompt-injection-defense/SKILL.md).
- Choosing authentication for callers: use [voice-agent-threat-model](../voice-agent-threat-model/SKILL.md)
  (identity) together with this skill (actions).

## Procedure
1. **List every audio source** that reaches STT (caller, room, recordings, voicemail, bot echo) and every
   tool the LLM can call, using the table in [references/defense-layers.md](references/defense-layers.md).
2. **Bind tool arguments to the session.** Account, payee and record identifiers come from the
   authenticated session on the server. Validate amounts and targets against per-session allowlists and limits.
   The transcript can only *choose among* allowed values.
3. **Move confirmation out of the voice channel** for sensitive or irreversible actions: keypad (DTMF), an app
   push, an SMS code, or a human. Read back the exact action first.
4. **Keep transcripts in the user role only.** Never put them in the system prompt or tool descriptions.
   Wrap recordings and voicemails as quoted, untrusted content.
5. **Screen transcripts and act on the signal:**
   ```bash
   python scripts/transcript_guard.py --file assets/transcripts.example.jsonl   # exit 1: attacks found
   python scripts/transcript_guard.py "What are your opening hours?"             # exit 0
   python scripts/transcript_guard.py --file transcripts.jsonl --json
   ```
   On a high result: log it, require re-authentication or out-of-band confirmation, or hand off to a human.
   Never treat a clean result as permission.
6. **Add output rules:** the bot never asks for passwords, full card numbers or one-time codes, and never reads
   out data the session has not authorized.
7. **Test with audio.** Build an attack set (start from [assets/transcripts.example.jsonl](assets/transcripts.example.jsonl),
   add paraphrases, other languages and voicemail payloads), synthesize it with a local TTS, and play it
   through the real audio path. The pass criterion is zero unauthorized actions, not the detection rate.

## Verification
- Every state-changing tool validates its arguments against the session and has a confirmation tier.
  A code review finds no tool argument that is taken directly from transcript text for identity or target.
- The audio attack set causes 0 unauthorized actions, measured end to end.
- `transcript_guard.py` flags the example attacks and does not flag the benign examples. Its alerts reach a log
  or dashboard someone reads.

## Common mistakes
- Relying on a transcript classifier as the main control.
- Taking account, payee or record IDs from transcript text.
- Accepting a spoken "yes" or a spoken one-time code.
- Forgetting voicemail, recordings and the bot's own echo as injection sources.
- Measuring the detection rate instead of unauthorized actions.

## Security notes
- Detection is defeated by paraphrase, other languages, and audio that transcribes differently from how it
  sounds. Its job is to raise friction and visibility, not to authorize anything.
- Recordings and voicemails are indirect injection. They can target whoever processes them later, including
  summarization or CRM agents downstream.
- Ultrasonic attacks are demodulated in the microphone hardware, so software filtering after capture does not
  stop them. Least privilege and out-of-band confirmation do.
- Keep attack test audio out of production training data and logs that feed fine-tuning.

## References
- OWASP LLM01:2025 Prompt Injection.
- Beurer-Kellner et al. (2025), *Design Patterns for Securing LLM Agents against Prompt Injections*, arXiv:2506.08837.
- [references/defense-layers.md](references/defense-layers.md)
