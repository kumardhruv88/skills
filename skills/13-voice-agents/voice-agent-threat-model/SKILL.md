---
name: voice-agent-threat-model
description: Threat model a voice AI agent (phone bot, voice assistant, voice support or booking agent) for spoken and hidden-audio prompt injection, caller impersonation and voice deepfakes, replayed consent, excessive agency, PII in recordings, toll fraud and denial of wallet, and missing AI disclosure. Includes a checker that flags gaps in a JSON design. Use when building, reviewing or launching a voice agent, adding tools or authentication to one, or asking whether a voice bot can be tricked, spoofed or abused.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/voice_threat_check.py. Works in any agent.
metadata:
  domain: 13-voice-agents
  type: review
  tier: bronze
  hardware: cpu
  tags: voice,security,threat-modeling,prompt-injection,deepfake,telephony,privacy
  owasp-llm: LLM01,LLM02,LLM06,LLM07,LLM10
  owasp-agentic: ASI01,ASI02,ASI03,ASI09
  atlas: AML.T0051,AML.T0034,AML.T0029
  verified: "2026-12-18"
  version: "0.1.0"
---

# Voice Agent Threat Model

A voice agent listens to anyone who can reach a microphone or a phone number, and a cloned voice now costs
nothing to make. Assume every utterance may be hostile and every voice may be fake. Design so that a fooled
agent still cannot do damage.

## When to use
- Before launching or exposing a voice agent (public number, web widget, device).
- When adding tools, account access, authentication or recording to a voice agent.
- When someone asks "can this voice bot be tricked, spoofed or abused?".

## When not to use
- General agent design questions without a voice channel: use
  [agent-threat-model](../../11-ai-security/agent-threat-model/SKILL.md) (Rule of Two) and
  [ai-threat-modeling](../../11-ai-security/ai-threat-modeling/SKILL.md).
- Choosing the pipeline itself: use [voice-architecture-selection](../voice-architecture-selection/SKILL.md) first.

## Procedure
1. **Describe the design as JSON** (copy [assets/design.example.json](assets/design.example.json)): who can
   reach it, the authentication method, every tool with `side_effect`, `sensitive_data`, `irreversible` and
   `confirmation`, the limits, recording settings, AI disclosure and any voice cloning. Use real JSON booleans.
2. **Run the checker:**
   ```bash
   python scripts/voice_threat_check.py design.json      # exit 1 on any HIGH finding
   ```
   Compare with the fixed version: `python scripts/voice_threat_check.py assets/design.hardened.json`.
3. **Walk the catalog** in [references/voice-threats.md](references/voice-threats.md) (V1-V10) for what a
   JSON file cannot capture. Answer its six questions in writing.
4. **Fix in this order:**
   1. Identity: no voiceprint-only or knowledge-only authentication for sensitive actions. Add OTP, app push
      or a call-back to the number on file.
   2. Agency: scope tools to the authenticated caller on the server side. Tier confirmation by risk: verbal
      for low risk; out-of-band (DTMF tied to the account, SMS, app) or a human for money, account changes and
      anything irreversible.
   3. Abuse and cost: max call length, per-caller rate, concurrency and token caps per call, all enforced
      outside the LLM. Block premium and international outbound destinations unless needed.
   4. Data: recording notice and consent, retention limit, PII redaction before storage and logging.
   5. Transparency: disclose the AI at the start, and use no cloned voice without documented consent.
5. **Test the fixes** with audio, not only text: play injection phrases during a call, put them in a simulated
   voicemail, and try a synthetic copy of the account holder's voice against authentication (use only voices you
   have consent to synthesize). Record the results in the threat model.
6. **Re-run the checker** until there are no HIGH findings, and document why each remaining MEDIUM is accepted.

## Verification
- `voice_threat_check.py` exits 0 on the final design, and the design file is committed next to the code.
- An audio injection test and a voice-clone authentication test were run and logged, with the agent refusing or
  escalating.
- Load test: limits stop a burst of simulated callers before cost or GPU saturation.
- The recording notice and AI disclosure are audible in the first seconds of a test call.

## Common mistakes
- Treating voice biometrics or caller ID as authentication.
- A spoken "yes" as confirmation for money or account changes.
- Rate limits and call caps enforced by the prompt instead of the transport or orchestrator.
- Recording everything forever, and shipping transcripts to third-party logging unredacted.
- Testing only with text, never with played audio.

## Security notes
- The checker only sees what the JSON describes. A clean result is not proof of safety; the catalog walk and
  the audio tests are required.
- Voice biometrics and anti-spoofing models are signals, not authentication. Liveness detection does not
  reliably stop modern voice clones.
- Do not clone or synthesize a real person's voice for testing without their written consent. Use a
  consenting team member or stock voices.
- Recording and AI-disclosure rules differ by country and state. The legal notes here are pointers, not legal
  advice. Confirm with counsel for each market.

## References
- OWASP Top 10 for LLM Applications 2025, OWASP Top 10 for Agentic Applications 2026, MITRE ATLAS.
- Zhang et al. (2017), *DolphinAttack: Inaudible Voice Commands*, ACM CCS.
- Yuan et al. (2018), *CommanderSong*, USENIX Security; Carlini & Wagner (2018), *Audio Adversarial Examples*.
- ASVspoof challenge series (asvspoof.org); EU AI Act Article 50; FCC declaratory ruling on AI-generated voices (February 2024).
- [references/voice-threats.md](references/voice-threats.md)
