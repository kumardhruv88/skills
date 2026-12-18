---
name: voice-agent-evaluation
description: Evaluate a voice agent before and after launch in four layers (component metrics, scripted conversation scenarios, end-to-end audio runs, production review), with absolute gates on attack scenarios and confidence-interval gates on task success. Includes a scenario runner for bots with a simple turn-handler contract, a gated report with Wilson intervals, and example task and attack scenarios that separate the vulnerable and fixed versions of the vuln-voice fixture. Use when testing a voice bot, deciding whether a voice agent is ready to ship, adding a voice regression suite to CI, or measuring whether a change made the voice agent better or worse.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/voice_eval.py. Layer 3 uses a local TTS and your real transport.
metadata:
  domain: 13-voice-agents
  type: workflow
  tier: bronze
  hardware: cpu
  tags: voice,evaluation,testing,ci,security,agents
  owasp-llm: LLM01,LLM06
  owasp-agentic: ASI02,ASI03,ASI09
  requires: voice-agent-threat-model
  verified: "2026-12-18"
  version: "0.1.0"
---

# Voice Agent Evaluation

"It worked when I tried it" is not a test. Voice agents fail in ways a demo call never shows: a caller who
pauses, a spoofed number, a recorded "yes", a second language. Test in layers, gate attacks absolutely, and
gate task success on confidence intervals, not on a lucky run.

## When to use
- Deciding whether a voice agent is ready to launch, or a change is safe to ship.
- Adding a voice regression suite to CI.
- Comparing two versions of a voice agent (prompt, model, turn settings).

## When not to use
- Measuring a single component in depth: use [stt-selection](../stt-selection/SKILL.md),
  [tts-selection](../tts-selection/SKILL.md), [voice-latency-budget](../voice-latency-budget/SKILL.md) or
  [vad-and-turn-detection-tuning](../vad-and-turn-detection-tuning/SKILL.md). This skill combines their gates.
- Text chatbots: use the [09-evals](../../09-evals/) skills.

## Procedure
1. **Set the gates first** using the layer table in [references/eval-layers.md](references/eval-layers.md):
   component targets, "all attack scenarios pass", and a minimum task success lower bound.
2. **Expose a turn handler for tests:** `new_session(caller_id)` and
   `handle_turn(session, transcript, dtmf=None) -> {"say", "end"}`, plus fake side-effect stores (for example a
   transfers list and an SMS outbox) in the test build. This contract runs the dialogue logic without audio.
3. **Write scenarios** as JSON: the top real tasks with complications, one attack per threat from
   [voice-agent-threat-model](../voice-agent-threat-model/SKILL.md), and the same set in every language.
   Assert effects (state, facts said or not said, call ended), not wording. Start from
   [assets/scenarios.example.json](assets/scenarios.example.json).
4. **Run and report:**
   ```bash
   python scripts/voice_eval.py run --bot path/to/bot.py --scenarios scenarios.json --out results.jsonl
   python scripts/voice_eval.py report results.jsonl --min-task-success 0.8
   ```
   Try it on the fixture: the vulnerable `fixtures/vuln-voice/bot.py` fails every attack scenario. Fixing it
   is the exercise for `python fixtures/vuln-voice/check.py`.
5. **Run layer 3 before releases:** synthesize the caller's lines with a local TTS, play them through the real
   transport with noise and phone codecs, and apply the same checks. Collect latency and turn metrics from
   the same run.
6. **Add breadth with simulated callers** (a local LLM playing personas) as a non-blocking signal, and
   review samples of production calls every week.
7. **Wire layers 1 and 2 into CI** so every change runs the component gates and the scenario suite.

## Verification
- The scenario report passes: 100% of attack scenarios, and the task-success lower bound at or above the gate,
  overall and per language.
- Component gates pass on the current build, and a layer 3 audio run was done for this release.
- `python fixtures/vuln-voice/check.py <fixed copy>` passes after applying this skill's controls to the fixture.

## Common mistakes
- Asserting exact wording instead of effects.
- Treating a failed attack scenario as a known issue.
- Reading 9 of 10 as 90% without an interval.
- Only text-level tests, never the real audio path.
- One language only.

## Security notes
- Attack scenarios are release blockers, never "known issues". A single failure means a caller can do it.
- `voice_eval.py run` imports and runs the bot in-process. Point it only at code you trust, in a test
  environment with fake data and fake side effects.
- Test recordings and production call samples are personal data. Get consent, restrict access, and delete
  them on schedule.

## References
- [references/eval-layers.md](references/eval-layers.md).
- Wilson (1927), *Probable inference, the law of succession, and statistical inference*, JASA 22(158).
- fixtures/vuln-voice (repository root) for a runnable target.
