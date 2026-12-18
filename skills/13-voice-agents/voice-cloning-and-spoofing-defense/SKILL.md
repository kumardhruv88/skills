---
name: voice-cloning-and-spoofing-defense
description: Protect voice agents and phone workflows against voice deepfakes, cloned voices, replayed recordings and caller ID spoofing. Covers why voice biometrics cannot be the only factor, out-of-band verification and call-backs, risk-based step-up, anti-spoofing models as signals, consent for synthetic voices, and safe spoofing tests. Includes a random challenge-phrase generator and verifier for anti-replay checks. Use when a voice bot or call center authenticates callers by voice, approves payments or account changes by phone, worries about AI voice cloning or CEO fraud, or plans voice biometrics.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/challenge_phrase.py. Works with any voice stack.
metadata:
  domain: 13-voice-agents
  type: playbook
  tier: bronze
  hardware: cpu
  tags: voice,security,deepfake,authentication,spoofing,telephony
  owasp-agentic: ASI03,ASI09
  requires: voice-agent-threat-model
  verified: "2026-12-18"
  version: "0.1.0"
---

# Voice Cloning and Spoofing Defense

A few seconds of someone's voice from a social media clip is enough to clone it, and caller ID can be set
to any number. So a phone workflow that trusts "it sounds like them, from their number" is open to anyone.
The fix is to stop treating voice as identity, and to add cheap checks that defeat the easy attacks.

## When to use
- A voice bot or call center verifies callers by voice, caller ID or knowledge questions.
- Payments, payee changes, password resets or account changes can be done by phone.
- Planning voice biometrics, or worried about cloned executive voices (CEO fraud).

## When not to use
- Threat modelling the whole voice agent: start with [voice-agent-threat-model](../voice-agent-threat-model/SKILL.md).
- Commands hidden in audio, or callers talking the bot into actions: use
  [audio-prompt-injection-defense](../audio-prompt-injection-defense/SKILL.md).

## Procedure
1. **Map every place identity is decided by phone:** bot authentication, human agents, internal approvals.
   For each, write down the factor used today (voice, caller ID, date of birth...).
2. **Remove voice-only and caller-ID-only decisions.** Use the table in
   [references/spoofing-controls.md](references/spoofing-controls.md). For sensitive actions require OTP to a
   registered device, an app push, or a call-back to the number on file. For high-value changes use a human
   with a documented second-channel check.
3. **Add a challenge-response against replay** where voice is used as a signal:
   ```bash
   python scripts/challenge_phrase.py new --kind digits --length 6 --ttl 30       # ask the caller to say it
   python scripts/challenge_phrase.py check --expected "7 2 9 4 1 3" --transcript "seven two nine four one three"
   ```
   In code, use `new_challenge()` and `verify(challenge, transcript, store=used_ids)`. Challenges are single
   use and expire. This stops recordings and pre-generated clips, not real-time voice conversion.
4. **Use anti-spoofing scores and risk signals for step-up only:** a new number, a recent SIM swap or port,
   high value, or a new payee means the strongest factor or a human.
5. **Handle your own synthetic voice responsibly:** disclose the AI, use stock or consented voices, consider
   watermarking generated audio, and never clone a real person without written consent.
6. **Test with consent:** clone a consenting tester's voice, replay a recorded verification, and spoof caller
   ID against your own test PBX. Every voice-only path must fail. Record the results.

## Verification
- No sensitive action can be completed with voice, caller ID or knowledge questions alone. The test log
  shows the clone, replay and caller-ID attempts failing.
- Challenge phrases are random (from `secrets`), single use and expire within a minute. A replayed answer
  fails.
- Staff procedures forbid approving payments or access changes based on a call alone.

## Common mistakes
- Voiceprint plus caller ID treated as two factors: both can be faked.
- Fixed passphrases, which recordings replay.
- Anti-spoofing scores used as a pass/fail gate.
- Staff approving payments on a call from a familiar voice.
- Cloning a real person's voice for tests without written consent.

## Security notes
- A challenge phrase is a replay check, not authentication. Real-time voice conversion can say any phrase.
- Anti-spoofing models miss new cloning methods. A high "genuine" score must never skip a required factor.
- Voice recordings and voiceprints are biometric data in many jurisdictions (for example GDPR special-category
  data, and Illinois BIPA). Get consent, minimize retention, and protect them like passwords.
- Only test cloning with documented consent of the person whose voice is used.

## References
- ASVspoof challenge series (asvspoof.org).
- AudioSeal (MIT): github.com/facebookresearch/audioseal.
- [references/spoofing-controls.md](references/spoofing-controls.md)
