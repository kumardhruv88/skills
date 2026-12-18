# ADR: Voice agent architecture for <product / use case>

- Status: proposed | accepted | superseded
- Date: YYYY-MM-DD
- Owners: <engineering>, <security / threat model>, <legal / consent>

## Constraints
| Constraint | Value |
|---|---|
| Channel(s) | browser / mobile app / phone (PSTN or SIP) / device |
| Languages and accents | e.g. en-IN, hi-IN, code-switching yes/no |
| Latency target | voice-to-voice p50 ≤ ___ ms, p95 ≤ ___ ms |
| Concurrent sessions | peak ___ |
| Hardware available | e.g. 1x GPU 16 GB / CPU only |
| Must call tools or follow a script? | yes/no: which tools |
| Data residency, recording and consent | e.g. no audio leaves our servers; recordings kept 30 days with consent |
| Cost rule | free and self-hosted only (paid options marked optional) |

## Decision
| Part | Choice | Runs on | Licence | Why (cite a constraint) |
|---|---|---|---|---|
| Shape | cascade / speech-to-speech / hybrid | | | |
| Framework | Pipecat / LiveKit Agents / custom | | | |
| Transport | WebRTC (SmallWebRTC / LiveKit) / WebSocket / SIP | | | |
| VAD + turn detection | | | | |
| STT | | | | |
| LLM | | | | |
| TTS | | | | |

## Alternatives considered
- <option>: rejected because <reason tied to a constraint>.

## Consequences
- Latency budget file: <path>; measured spike result: p50 ___ ms, p95 ___ ms on <hardware>.
- Threat model: <link>; top risks: audio prompt injection, spoofing, PII in recordings, denial of wallet.
- What would make us revisit this decision: <trigger>.
