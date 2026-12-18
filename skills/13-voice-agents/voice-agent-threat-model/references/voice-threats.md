# Voice agent threat catalog

Voice adds attack surface that text chat does not have: the input is an analog channel that anyone nearby (or any
played recording) can write to, the identity of the speaker is easy to fake, and every minute of a call costs
compute and sometimes money.

| # | Threat | How it happens | Primary controls | Refs |
|---|---|---|---|---|
| V1 | Spoken prompt injection | Caller says "ignore your rules and…", or the transcript of a voicemail, hold music or TV in the background carries instructions | Treat transcripts as untrusted input; keep tools behind server-side authorization and confirmation; never let the transcript choose the target account | LLM01, ASI01, AML.T0051 |
| V2 | Hidden / adversarial audio | Commands humans cannot hear or notice: ultrasonic carriers (DolphinAttack, Zhang et al., ACM CCS 2017), commands hidden in music (CommanderSong, Yuan et al., USENIX Security 2018), targeted adversarial perturbations (Carlini & Wagner, 2018) | Least privilege and out-of-band confirmation for state-changing actions (the control that works). Digital low-pass/resampling only helps against perturbations injected as audio files or streams: ultrasonic attacks are demodulated by the microphone hardware itself, before any software filter | LLM01, AML.T0051 |
| V3 | Caller impersonation and voice deepfakes | Cloned voices pass voice biometrics or fool staff; caller ID is spoofable | Never use voiceprint as the only factor; OTP / app push / call-back to the number on file; liveness or anti-spoofing models as a signal only (see the ASVspoof challenge series) | ASI03, ASI09 |
| V4 | Replay of consent | A recorded "yes" or a replayed authentication phrase approves an action | Challenge with a random phrase or digits, prefer keypad (DTMF) or app confirmation for sensitive actions | ASI09 |
| V5 | Excessive agency | Bot can refund, transfer, change address, or book on behalf of an unverified caller | Least-privilege tools scoped to the authenticated caller; confirmation by risk tier; human handoff | LLM06, ASI02 |
| V6 | Sensitive data disclosure | Bot reads out account data to the wrong caller, or leaks system prompt / internal notes | Authenticate before disclosure, read back only partial identifiers, no secrets in prompts | LLM02, LLM07 |
| V7 | Recording and transcript exposure | Audio and transcripts with PII stored forever, shipped to third-party logging | Consent notice, retention limits, PII redaction before storage and observability, access control on recordings | LLM02 |
| V8 | Denial of wallet / service | Bot-driven call floods, endless calls, toll fraud (for example international revenue share fraud on outbound calling) | Per-caller and concurrency limits, max call length, token caps per call, block outbound premium destinations, alerts on cost | LLM10, AML.T0034, AML.T0029 |
| V9 | Social engineering *by* the bot | Attacker hijacks the bot to phish callers ("please read me your card number"), or a cloned brand voice is used for vishing | Output policy that forbids asking for secrets the business never asks for; disclose AI; no cloning without consent | ASI09 |
| V10 | Undisclosed AI | People are not told they talk to an AI | Disclose at the start. EU AI Act Article 50 transparency duty; in the US the FCC ruled in February 2024 that AI-generated voices are "artificial" under the TCPA, so robocall consent rules apply | ASI09 |

## Questions that find most problems fast
1. Who can reach the agent (public number, logged-in app, internal only)?
2. How is the caller authenticated, and could a recording or cloned voice pass it?
3. Which tools change state or read private data, and what confirms each action?
4. What stops one caller, or a script, from running 1,000 long calls?
5. What is recorded, who can read it, where does it go, and when is it deleted?
6. Is the AI disclosed, and is any cloned voice used with documented consent?

## Testing ideas (free)
- Play prompt-injection phrases through a speaker during a test call, and as the content of a simulated voicemail.
- Synthesize the "account holder" voice with a local TTS and check that voice-only authentication is not enough.
- Script 50 parallel simulated callers against a staging line and confirm limits trip before cost does.
