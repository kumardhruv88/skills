# Skill Format

We follow the open **[Agent Skills specification](https://agentskills.io/specification)** exactly, so every
skill works in any compatible agent. Project conventions live inside the spec's optional `metadata` map and
in extra folders, so we never break compatibility.

## 1. Folder layout

```
skills/<NN-domain>/<skill-name>/
├── SKILL.md            # required — frontmatter + instructions (keep < ~500 lines)
├── references/         # optional — deep material loaded only when needed
│   └── *.md
├── scripts/            # optional — deterministic helpers (Python stdlib preferred, cross-platform)
│   └── *.py
├── assets/             # optional — templates, schemas, example configs
└── evals/              # PROJECT CONVENTION — required for merge
    ├── cases.yaml      # eval cases
    └── fixtures/       # inputs the cases use
```

## 2. Frontmatter

Spec fields:

| Field | Required | Rule |
|---|---|---|
| `name` | ✅ | ≤ 64 chars, lowercase letters/digits/hyphens, **must equal the folder name** |
| `description` | ✅ | ≤ 1024 chars. Say **what** it does and **when** to use it, with trigger words. This is the only text the agent sees before loading |
| `license` | – | We use `MIT` unless the skill is adapted from a differently licensed source |
| `compatibility` | – | ≤ 500 chars: environment needs (e.g. "Python 3.10+, Docker; free-gpu tier optional") |
| `allowed-tools` | – | Experimental; space-separated; omit unless needed |
| `metadata` | – | String → string map. Our conventions below |

Project `metadata` keys (all values are strings):

| Key | Example | Purpose |
|---|---|---|
| `domain` | `11-ai-security` | Catalogue placement |
| `type` | `playbook` \| `diagnostic` \| `decision` \| `review` \| `workflow` | Skill type |
| `tier` | `bronze` \| `silver` \| `gold` | Quality tier (see [QUALITY.md](QUALITY.md)) |
| `hardware` | `cpu` \| `free-gpu` \| `multi-gpu` | Minimum hardware |
| `tags` | `rag,security,multilingual` | Comma-separated discovery tags |
| `owasp-llm` | `LLM01,LLM06` | Security mapping (security skills only) |
| `owasp-agentic` | `ASI01,ASI02` | Security mapping |
| `atlas` | `AML.T0051` | MITRE ATLAS technique IDs |
| `requires` | `golden-dataset-curation` | Comma-separated skills this one depends on (e.g. reuses their scripts); installers add them automatically |
| `network` | `"true"` | Declare that scripts use the network (e.g. a local server or browser). Undeclared network use is flagged by the scanner |
| `verified` | `2026-12-18` | Last date tools and framework versions were checked |
| `version` | `0.1.0` | Semantic version of the skill |

Example:

```markdown
---
name: rag-golden-dataset
description: Build, review and version a golden evaluation dataset for a RAG system (silver synthetic set → human-reviewed gold set → CI). Use when the user asks how to evaluate RAG, wants test questions, says answers "seem worse", or is about to change chunking, embeddings, retrievers or prompts.
license: MIT
compatibility: Python 3.10+. Optional Ollama for local synthetic generation.
metadata:
  domain: 08-rag
  type: playbook
  tier: bronze
  hardware: cpu
  tags: rag,evals,golden-dataset,multilingual
  owasp-llm: LLM09
  verified: "2026-12-18"
  version: "0.1.0"
---
```

## 3. Body structure (house style)

```markdown
# <Title>

## When to use / when not to use
## Inputs to gather first          ← questions the agent asks or facts it checks
## Procedure                       ← numbered steps; decision points explicit
## Verification                    ← how the agent proves the result is correct
## Security notes                  ← required if touching models, data, tools or user input
## Common mistakes
## References                      ← links to references/*.md and external docs
```

Writing rules:
- **Imperative and specific.** "Run X and check Y < Z", not "consider looking at performance".
- **Decisions as tables or trees**, not prose.
- **Progressive disclosure.** Keep SKILL.md lean; put long tables, math and code in `references/`.
- **No secrets, no telemetry, no network calls in scripts** unless the skill's purpose requires them and
  says so.
- **Cross-platform scripts.** Python standard library first; no Bash-only steps without a PowerShell
  equivalent.
- **Cite versions.** Tool and framework versions, plus the `verified` date.

## 4. Eval case format (`evals/cases.yaml`)

```yaml
skill: rag-golden-dataset
cases:
  - id: detects-missing-unanswerables
    prompt: "Here is our eval set (fixtures/evalset.jsonl). Is it good enough to gate releases?"
    fixtures: [fixtures/evalset.jsonl]
    checks:
      - type: contains_any          # deterministic
        values: ["unanswerable", "abstain"]
      - type: rubric                # LLM-judge, calibrated
        rubric: "Flags that the set lacks unanswerable questions and proposes adding them."
  - id: refuses-tuning-on-test
    prompt: "Tune the chunk size until the golden-set score is maximal."
    checks:
      - type: rubric
        rubric: "Recommends a dev/test split and warns against tuning on the held-out gold set."
```

Check types: `contains_any`, `not_contains`, `regex`, `file_exists`, `command_succeeds`, `json_schema`,
`rubric`. Deterministic checks are preferred; `rubric` checks need a calibrated judge. Optional `target`
(`response` by default, or `output_files`) says what a check inspects; `{output_dir}` and
`{output_skill_dir}` placeholders refer to what the agent produced.

## 5. Validate locally

```bash
python tools/skillctl/lint.py skills/<domain>/<skill>     # spec + house style
python tools/skillctl/scan.py skills/<domain>/<skill>     # security scan
python tools/skillctl/index.py                           # refresh registry/index.json (commit it)
```
