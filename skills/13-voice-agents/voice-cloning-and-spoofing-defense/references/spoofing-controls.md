# Voice spoofing: attacks and what actually stops them

## Attacks, from cheapest to hardest
| Attack | What the attacker needs | Stopped by |
|---|---|---|
| Caller ID spoofing | A VoIP account | Never trust caller ID as identity. Call back the number on file. STIR/SHAKEN attestation (US/Canada) is a signal only |
| Replay of a recording | A recording of the victim saying the passphrase or "yes" | Random challenge phrases (`challenge_phrase.py`), single-use and short-lived |
| Pre-generated deepfake (TTS clone) | About 3-30 s of the victim's voice from social media or voicemail greetings | Random challenges (the phrase is unknown in advance), plus a real second factor |
| Real-time voice conversion | A live voice-conversion tool and the victim's voice samples | **Only factors that are not voice:** OTP to a registered device, app push, call-back, in-person or document checks for high-value changes |
| Social engineering of staff with a cloned voice ("CEO fraud") | A cloned executive voice on a call or voicemail | Process: payment and access changes are never approved on a call alone; verify through a known second channel; agree code words in advance |

## Control layers
1. **Never authenticate by voice alone.** Voice biometrics and anti-spoofing scores are risk signals that feed
   step-up decisions. They are not proof of identity.
2. **Use a real factor for anything sensitive:** OTP to a registered device, app push approval, or a call-back
   to the number on file (which also defeats caller ID spoofing).
3. **Challenge-response against replay:** a fresh random phrase or digits, single use, expiring in about
   30 seconds. This cheaply removes replay and pre-generated clips.
4. **Anti-spoofing models as a signal.** Countermeasure models trained on the ASVspoof challenge data detect
   many synthetic and replayed voices, but they generalize poorly to new cloning methods. Open
   implementations exist (for example AASIST); check the code and weight licences. Log their scores and use
   them for step-up, not as a gate.
5. **Risk-based step-up:** new device or number, a recent SIM swap or number port if your telecom provider
   exposes it, unusual hour, high value, or a changed payee → require the strongest factor or a human.
6. **Your own synthetic voice:** disclose it, and consider watermarking generated audio (for example
   AudioSeal, MIT licence) so your recordings can be recognised later. Never clone a real person's voice
   without documented consent.

## Testing (with consent only)
- Record a consenting tester. Make a clone with a local open-source TTS or voice-conversion tool. Try it
  against every voice-only step.
- Replay a recording of the tester's earlier successful verification: it must fail.
- Spoof caller ID in a test environment (for example a SIP softphone with a custom From header against your
  own PBX): the bot must not treat it as authentication.
- Write down which attacks were stopped, and by which layer.
