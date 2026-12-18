# Architecture

## 1. Repository layout

```
skills/                                  ← this repo
├── skills/                              ← the product: one folder per skill
│   ├── 00-meta/ … 14-ai-platform/
├── workflows/                           ← chains of skills (also SKILL.md format)
├── fixtures/                            ← shared demo apps/datasets (incl. intentionally vulnerable ones)
├── tools/                               ← zero-cost tooling (Python, stdlib-first)
│   ├── skillctl/                        ← Python stdlib tools
│   │   ├── install.py                   ← cross-platform installer            (v0.1 ✅)
│   │   ├── agents.json                  ← agent → skills-directory map        (v0.1 ✅)
│   │   ├── lint.py                      ← spec + house-style validation       (v0.1 ✅)
│   │   ├── scan.py                      ← wraps the skill scanner (below)     (v0.1 ✅)
│   │   ├── index.py                     ← registry/index.json + checksums     (v0.1 ✅)
│   │   ├── eval.py                      ← with/without-skill eval harness     (v0.2 ✅)
│   │   ├── coverage.py                  ← OWASP LLM/Agentic coverage report   (v0.2 ✅)
│   │   ├── banner.py                    ← AIFORGE terminal banner             (v0.2 ✅)
│   │   └── tests/                       ← unittest suite, run on 3 OSes in CI
│   └── mcp-server/                      ← MCP server for skill discovery (search_skills, get_skill)
├── registry/
│   ├── index.json                       ← generated machine-readable index of all skills
│   └── external.yaml                    ← curated links to external skills (with licence + status)
├── reports/                             ← committed eval and coverage reports
├── templates/skill/                     ← copy-to-start template
├── docs/                                ← plans, research, ADRs, learning guides
├── .claude-plugin/marketplace.json      ← Claude Code plugin marketplace manifest
└── .github/                             ← CI, issue/PR templates
```

## 2. How a skill reaches a developer

```
            ┌──────────────── one-command install paths ────────────────┐
 developer ─┤ A. npx skills add kumardhruv88/skills  (Vercel CLI, ~40 agents)
            │ B. python tools/skillctl/install.py --agent claude --pack ai-security
            │ C. /plugin marketplace add kumardhruv88/skills   (Claude Code)
            │ D. git clone + copy/symlink a folder (always works)
            └────────────────────────────────────────────────────────────┘
                     ▼
   agent skills dir (.claude/skills, .codex/skills, .gemini/skills, .agents/skills, …)
                     ▼
   agent loads name+description at start-up → loads SKILL.md body when task matches
                     → reads references/ or runs scripts/ only if needed
```

### Installer requirements (`install.py`)
- **Pure Python standard library**, Python ≥ 3.10. Works the same on Windows, macOS and Linux.
- Detects installed agents and their skill directories (project or user scope).
- Installs by skill, pack (domain), tag or workflow. Supports `--dry-run` and `--uninstall`.
- Copies by default; `--link` symlinks for contributors (falls back to copy on Windows without the
  needed privileges).
- Never executes skill scripts during install. Prints a summary of what each installed skill can run.
- Verifies a checksum manifest (`registry/index.json`) to detect tampering.
- Verifies every requested skill before copying any, stages each copy in a hidden sibling folder and swaps it
  in, and records each skill in `.ai-eng-skills.json` as soon as it lands, so a failure never leaves unrecorded files.
- `--uninstall` works from that manifest (skills that left the index can still be removed), never expands
  `requires`, and removes `--link` installs by unlinking: the source checkout is never touched.
- OS junk (`.DS_Store`, `Thumbs.db`, `desktop.ini`, `__pycache__`, `*.pyc`, `node_modules`, `.git`) is skipped by
  both the checksum and the copy (`IGNORE` in `common.py`).

## 3. Tooling (all free)

| Tool | Runs where | What it does |
|---|---|---|
| `skillctl lint` | local + CI | Spec compliance (name = folder, lengths, YAML), house-style sections, links resolve, `evals/` present |
| `skillctl scan` | local + CI | Implementation lives in `skills/00-meta/skill-security-review/scripts/scan_skill.py` so it ships to users who vet third-party skills; `tools/skillctl/scan.py` wraps it. Flags hidden Unicode/TAG characters, instructions to exfiltrate or read secrets, `curl \| sh`, network calls in scripts, over-broad `allowed-tools`. Optionally calls external scanners (SkillSpector, agent-scan) if installed |
| `skillctl eval` | local (+ CI for deterministic cases) | Runs each case **with** and **without** the skill against a chosen agent/model; scores checks; writes `reports/<skill>.json` |
| `skillctl index` | local + CI | Regenerates `registry/index.json` with per-skill sha256 (OS-independent ordering); CI fails if it's stale |
| `skillctl catalog` | CI (v0.2) | Catalogue tables and the OWASP coverage report |
| `qa.mjs` + Design Arena | local + CI | Browser QA (Playwright + axe) in `design-qa-in-browser`; `arena/score.mjs` reuses it; CI runs the arena self-test |
| MCP discovery server | local | `search_skills(query, tags)`, `get_skill(name)`. Lets any MCP-capable agent discover skills without installing all of them |

## 4. Eval harness design

```
 cases.yaml ──► runner ──► agent adapter ──► transcript + workspace diff ──► checks ──► score
                  │          (Claude Code headless | Codex CLI | Gemini CLI |
                  │           OpenCode + Ollama | raw model + skill-in-context)
                  └── runs N times (stochastic) × {with skill, without skill}
```

- **Free default:** OpenCode or a raw-model adapter with Ollama (e.g. a Qwen 7–14B class model) on the
  contributor's machine. CI runs deterministic checks and small local-model runs on free GitHub Actions
  runners (CPU).
- **Optional:** contributors with access to frontier agents can submit reports; reports record the
  agent, model, date and N.
- **Uplift** = pass-rate(with) − pass-rate(without), with N and confidence intervals reported.

## 5. CI pipeline (GitHub Actions, free for public repos)

```
 PR opened
   ├─ lint (all changed skills)
   ├─ scan (all changed skills)            ← blocking
   ├─ deterministic evals (cases without rubric checks)
   ├─ small local-model eval (Ollama on CPU, timeboxed)  ← non-blocking at first
   ├─ catalog regenerate + diff check
   └─ link check
 merge to main
   └─ publish registry/index.json + reports/ + docs site (GitHub Pages)
```

## 6. Docs site

MkDocs Material or Astro Starlight on GitHub Pages (free): searchable catalogue, per-skill pages generated
from SKILL.md, coverage dashboards and learning guides.
