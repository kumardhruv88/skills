# Quality Bar

**Quality is the product.** A small number of skills that are proven to help beats thousands of
unverified instructions.

## 1. Tiers

| Tier | Requirements | Badge |
|---|---|---|
| **Bronze** (mergeable) | Passes `lint` + `scan`; follows the house structure; ≥ 3 eval cases; ≥ 1 deterministic check; reviewed by 1 maintainer | 🥉 |
| **Silver** | Bronze + scripts have unit tests (if any) + eval report on ≥ 1 agent/model with N ≥ 5 runs per case + positive uplift + reviewed by a domain maintainer | 🥈 |
| **Gold** | Silver + uplift shown on ≥ 2 different agents/models (at least one free/local) + a real-world usage example + security notes reviewed by the security maintainer (if applicable) + re-verified within the last 6 months | 🥇 |

Skills lose a tier automatically if `verified` is older than **6 months** (12 months for non-security skills)
or if a referenced tool is archived.

## 2. Review checklist (maintainers)

**Usefulness**
- [ ] Encodes judgment the base model lacks (shown by the without-skill baseline)
- [ ] Clear *when to use / when not to use*
- [ ] Description triggers correctly: it is specific and contains the user's likely words

**Correctness**
- [ ] Technical claims are accurate and cite sources/versions
- [ ] Commands run on Windows, macOS and Linux (or alternatives are given)
- [ ] Tools named are maintained (not archived) as of `verified`

**Safety and security**
- [ ] `skillctl scan` is clean
- [ ] No secrets, telemetry or undisclosed network calls
- [ ] Security notes section is present when the skill touches models, data, tools or user input
- [ ] Red-team skills contain the authorisation/scope gate

**Free**
- [ ] Completes with free tools; paid options are clearly optional

**Evals**
- [ ] Cases cover the happy path, at least one trap, and at least one "should not trigger" case
- [ ] Deterministic checks wherever possible

## 3. Measuring uplift (honestly)

- Same prompt, same fixtures, same agent and model: with vs without the skill.
- N ≥ 5 runs per case per condition; report the pass rate with a confidence interval.
- Publish negative results too. A skill that doesn't help gets reworked or removed.
- Record agent, model, version, date, hardware and harness commit in every report.
- LLM-judge (`rubric`) checks require a judge calibrated against human labels (see
  `skills/09-evals/llm-as-judge-calibration`).

## 4. Security of the library itself

- Every PR is scanned. Skills are treated as **executable intent**, because a malicious SKILL.md is a prompt
  injection.
- Scripts are reviewed line by line; no obfuscation, no remote code fetches at run time.
- The registry includes checksums; the installer verifies them.
- See [SECURITY.md](../SECURITY.md) for vulnerability reporting.
