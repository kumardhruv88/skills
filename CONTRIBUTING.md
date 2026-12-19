# Contributing

Thanks for helping build a tested library of AI-engineering skills. This guide covers everything from the
first idea to a merged skill: the format, the quality bar and the commands to run.

## 1. Before you start
- Check the [skill catalogue in the README](README.md#-skill-catalogue) so you don't duplicate an existing skill.
- Open a **Skill proposal** issue *before* writing. A maintainer labels it `accepted` and assigns it to you.
- Scope: AI engineering (data, ML, LLMs, RAG, evals, security, agents, voice, AI-facing frontend). Every skill
  must be completable with **free** tools.

## 2. Ways to contribute
| Contribution | Where |
|---|---|
| New skill | `skills/<NN-domain>/<skill-name>/` |
| Improve a skill (accuracy, evals, freshness) | The existing skill folder |
| Eval reports from your agent or model | `reports/` |
| Fixtures (datasets, deliberately vulnerable demo apps) | `fixtures/` |
| Tooling (installer, linter, scanner, eval harness, MCP server) | `tools/` |
| Design Arena briefs and scoring | `arena/` |
| Links to good external skills | `registry/external.yaml` |

## 3. Skill format

We follow the open [Agent Skills specification](https://agentskills.io/specification) exactly, so every skill
works in any compatible agent. Project conventions live in the spec's optional `metadata` map.

```
skills/<NN-domain>/<skill-name>/
├── SKILL.md        # required: frontmatter + instructions (keep it under ~500 lines)
├── references/     # optional: deep material, loaded only when needed
├── scripts/        # optional: deterministic helpers (Python stdlib, cross-platform)
├── assets/         # optional: templates, schemas, example inputs
└── evals/
    └── cases.yaml  # required by this project
```

### Frontmatter

| Field | Required | Rule |
|---|---|---|
| `name` | ✅ | ≤ 64 chars, lowercase letters, digits and hyphens; **must equal the folder name** |
| `description` | ✅ | ≤ 1024 chars. Say what it does and include **"Use when …"** with the words a user would type |
| `license` | – | `MIT` unless adapted from a differently licensed source |
| `compatibility` | – | ≤ 500 chars of environment needs, e.g. "Python 3.10+; Ollama optional" |
| `metadata` | – | String → string map, keys below |

| `metadata` key | Example | Purpose |
|---|---|---|
| `domain` | `11-ai-security` | Catalogue placement |
| `type` | `playbook` · `diagnostic` · `decision` · `review` · `workflow` | Skill type |
| `tier` | `bronze` · `silver` · `gold` | Quality tier (section 4) |
| `hardware` | `cpu` · `free-gpu` · `multi-gpu` | Minimum hardware |
| `tags` | `rag,security,multilingual` | Discovery tags |
| `owasp-llm` / `owasp-agentic` | `LLM01,LLM06` / `ASI01` | Security mapping (feeds `reports/coverage/owasp.md`) |
| `atlas` | `AML.T0051` | MITRE ATLAS technique IDs |
| `requires` | `golden-dataset-curation` | Skills this one depends on; installers add them automatically |
| `network` | `"true"` | Declares that scripts use the network; undeclared use is flagged by the scanner |
| `verified` | `"2026-12-18"` | Date tool and framework versions were last checked |
| `version` | `"0.1.0"` | Semantic version of the skill |

### Body (house style)

Sections, in order: **When to use** · **When not to use** · **Inputs to gather first** · **Procedure** ·
**Verification** · **Common mistakes** · **Security notes** · **References**.

- Imperative and specific: "Run X and check Y < Z", not "consider looking at performance".
- Decisions as tables or trees, not prose.
- Progressive disclosure: long tables, maths and code go in `references/`.
- Scripts: Python 3.10+ standard library, `main(argv)` returning exit code 0 (pass) / 1 (fail) / 2 (usage),
  `--json` output, and no Bash-only steps without a PowerShell equivalent.
- Cite tool and framework versions, and set `verified`.

### Eval cases (`evals/cases.yaml`)

At least 4 cases: a happy path, a trap, and a should-not-trigger case.

```yaml
skill: rag-golden-dataset
cases:
  - id: detects-missing-unanswerables
    prompt: "Here is our eval set (fixtures/evalset.jsonl). Is it good enough to gate releases?"
    checks:
      - type: contains_any
        values: ["unanswerable", "abstain"]
      - type: rubric
        rubric: "Flags that the set lacks unanswerable questions and proposes adding them."
```

Check types: `contains_any`, `not_contains`, `regex`, `file_exists`, `command_succeeds`, `json_schema`,
`rubric`. Prefer deterministic checks; `rubric` needs a calibrated judge. Security skills should point a case
at a `fixtures/vuln-*` app with a `command_succeeds` check.

## 4. Quality tiers

| Tier | Requirements |
|---|---|
| 🥉 **Bronze** (mergeable) | Passes `lint` and `scan`; house structure; ≥ 4 eval cases; ≥ 1 deterministic check; scripts have unit tests; reviewed by a maintainer |
| 🥈 **Silver** | Bronze + an eval report on ≥ 1 agent/model with N ≥ 5 runs per case and positive uplift |
| 🥇 **Gold** | Silver + uplift on ≥ 2 agents/models (at least one free/local) + a real-world usage example + re-verified in the last 6 months |

Measure uplift honestly: same prompt, fixtures, agent and model, with vs without the skill; N ≥ 5 runs per
case; report confidence intervals; publish negative results. `skills/00-meta/skill-evaluation` turns an
`eval.py` report into a verdict.

**Review checklist:** the skill encodes judgment the base model lacks · the description triggers correctly ·
claims cite sources and versions · commands work on Windows, macOS and Linux · named tools are maintained ·
`scan` is clean · no secrets, telemetry or undisclosed network calls · red-team skills contain an
authorisation gate · completes with free tools.

## 5. Writing a skill, step by step
1. Copy `templates/skill/` to `skills/<NN-domain>/<your-skill>/` and rename `SKILL.template.md` to `SKILL.md`
   (the template is named so installers don't pick it up).
2. Fill in the frontmatter and body as above.
3. Add the skill to its domain `README.md` and to the catalogue in the root `README.md`.
4. Run the gates locally (Python 3.10+; only `eval.py` needs PyYAML):
   ```bash
   python tools/skillctl/lint.py skills
   python tools/skillctl/scan.py skills --fail-on high
   python tools/skillctl/index.py          # refresh registry/index.json and commit it
   python tools/skillctl/coverage.py       # if you added owasp-* metadata
   python tools/skillctl/marketplace.py    # refresh .claude-plugin/marketplace.json
   python -m unittest discover -s tools/skillctl/tests
   pip install pyyaml && python tools/skillctl/eval.py --validate
   ```
   Optional, free with Ollama: `python tools/skillctl/eval.py --skill <name> --adapter ollama`.
5. Open a PR using the template, and fill in the provenance section if you adapted external content.

## 6. Rules that are never waived
- **Free.** No paid service may be required.
- **Licences.** Only adapt MIT, Apache-2.0, BSD or CC-BY content, with attribution in the skill's
  `references/upstream.md` and in [NOTICE.md](NOTICE.md).
- **Safety.** No offensive content against systems the user doesn't own; red-team skills include an
  authorisation and scope gate.
- **No secrets, telemetry or hidden network calls** in skills or scripts.
- **Cross-platform.** Scripts run on Windows, macOS and Linux.

## 7. Commits and PRs
- Conventional Commits: `feat(rag): add hybrid-retrieval skill`, `fix(security): …`, `docs: …`, `test(evals): …`.
- One skill per PR where possible. Skills that link to each other ship in the same PR.
- CI runs every gate above on Linux, macOS and Windows.

## 8. Releasing (maintainers)
1. Move the `## [Unreleased]` entries in [CHANGELOG.md](CHANGELOG.md) under a new `## [X.Y.Z] - YYYY-MM-DD`
   heading. MAJOR: a skill removed or renamed, or a breaking tooling change; MINOR: new skills or features;
   PATCH: fixes only.
2. Set the same version in `VERSION`, `package.json`, `package-lock.json` and `SERVER_INFO` in
   `tools/mcp/aiforge_mcp.py`, then run `python tools/skillctl/release.py check`.
3. Commit, then tag and push: `git tag vX.Y.Z && git push origin vX.Y.Z`. The Release workflow reruns every
   gate, builds a reproducible zip with `SHA256SUMS`, attests its provenance with Sigstore and publishes the
   GitHub release.

By contributing you agree that your contributions are licensed under the MIT License and that you will follow
the [Code of Conduct](CODE_OF_CONDUCT.md).
