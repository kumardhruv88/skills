---
name: voice-architecture-selection
description: Choose the architecture for a voice AI agent: cascaded pipeline (VAD, STT, LLM, TTS) vs speech-to-speech model, framework (Pipecat, LiveKit Agents, custom), transport (WebRTC, WebSocket, local audio, telephony) and where each model runs, using only free and self-hostable options. Produces a one-page decision record. Use when starting a voice agent, voice assistant, phone bot or talking avatar, comparing Pipecat and LiveKit, or deciding between cascade and realtime speech-to-speech.
license: MIT
compatibility: Documentation only. Works in any agent.
metadata:
  domain: 13-voice-agents
  type: decision
  tier: bronze
  hardware: cpu
  tags: voice,architecture,pipecat,livekit,webrtc,stt,tts,speech-to-speech
  verified: "2026-12-18"
  version: "0.1.0"
---

# Voice Architecture Selection

Most voice-agent failures are architecture failures made on day one: the wrong transport for the network,
a speech-to-speech model where tool calls and auditing were needed, or a demo-grade CPU stack sold as
production. This skill makes those choices explicit in about 30 minutes and records them.

## When to use
- Starting a voice agent, voice assistant, phone bot, kiosk or talking avatar.
- Choosing between Pipecat, LiveKit Agents or a custom loop.
- Deciding between a cascaded pipeline and a speech-to-speech (realtime) model.

## When not to use
- The architecture exists and only feels slow: use [voice-latency-budget](../voice-latency-budget/SKILL.md).
- Picking a specific speech-to-text or text-to-speech model: decide the architecture here first, then compare
  models with stt-selection / tts-selection (planned in this domain).

## Procedure
1. **Write down the constraints** (fill [assets/voice-adr-template.md](assets/voice-adr-template.md)):
   channel (browser, mobile app, phone line, device), languages and accents, the latency target, concurrent
   calls, the hardware actually available, data residency and recording rules, whether the agent must call
   tools or follow a script, and the budget (this library assumes free and self-hosted only).
2. **Pick the pipeline shape** with [references/options.md](references/options.md#1-pipeline-shape):
   - **Cascade (VAD → STT → LLM → TTS)** is the default. Every stage can be swapped, logged, tested and
     guarded. It works with any text LLM and tool calling, and the transcripts make auditing and evaluation
     possible.
   - **Speech-to-speech** only when natural prosody and the lowest possible latency matter more than control,
     and you accept weaker tool use, harder evaluation and fewer guardrail hooks. Even then, keep a transcript
     path for logs and safety checks.
3. **Pick the framework.** Use Pipecat (BSD-2-Clause, Python, frame pipeline, many local services) or
   LiveKit Agents (Apache-2.0, built around a self-hostable LiveKit WebRTC server, strong multi-participant
   rooms). Choose custom code only for a single-purpose device loop. Use the comparison in the reference.
4. **Pick the transport by channel and network.**
   - Browser or app on real networks: WebRTC. Use Pipecat's SmallWebRTCTransport (peer-to-peer, no media
     server) or a self-hosted LiveKit server.
   - Server-to-server or a trusted LAN: WebSocket is acceptable.
   - Local prototype: the local audio transport.
   - Phone lines (PSTN) almost always cost money. Offer a free softphone path (SIP to a self-hosted Asterisk
     or FreeSWITCH, or WebRTC in the browser), and mark paid PSTN as optional.
5. **Place each model.** Decide CPU vs GPU per stage from [references/options.md](references/options.md#4-hardware-reality).
   A laptop CPU runs a demo. Concurrent real-time calls need a GPU, or small models with a measured budget.
6. **Write the decision record.** Fill in the template, including at least one rejected alternative and why.
   Set the latency budget (step 2 of voice-latency-budget) and the threat model owner before building.

## Verification
- The record names the shape, framework, transport, every model and where it runs, and each choice cites a
  constraint from step 1.
- At least one alternative is recorded with the reason it lost.
- Every component is free and self-hostable, or is explicitly marked as an optional paid alternative.
- A spike measures voice-to-voice p50/p95 on the target hardware before more features are built.

## Common mistakes
- Choosing speech-to-speech for a tool-calling agent, then discovering there is nowhere to put guardrails or audits.
- Using WebSocket over the public internet and blaming the models for latency spikes.
- Promising PSTN phone numbers as "free".
- Sizing for one demo call on a laptop and shipping it as production.
- Not recording the rejected alternatives, so the debate restarts every month.

## Security notes
- Voice agents take untrusted input (any caller's speech, background audio, played recordings). Plan the threat
  model now: audio prompt injection, caller impersonation and voice spoofing, recording and PII retention,
  and toll fraud or denial of wallet on open phone numbers.
- Speech-to-speech models give fewer places to put input and output guardrails. If you choose one, keep a
  transcript side channel and run policy checks on it.
- Keep media servers and SIP endpoints off the public internet unless they need to be there. Require auth
  tokens for rooms or sessions, and rate-limit call setup.
- Recording calls or cloning voices can need consent under local law. Record the legal basis in the decision
  record.

## References
- Pipecat (BSD-2-Clause): github.com/pipecat-ai/pipecat, docs.pipecat.ai.
- LiveKit Agents (Apache-2.0): github.com/livekit/agents.
- [references/options.md](references/options.md), [assets/voice-adr-template.md](assets/voice-adr-template.md)
