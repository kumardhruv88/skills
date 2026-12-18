# Contributing

Thanks for helping build the single, tested library of AI-engineering skills. This guide gets you from idea
to merged skill.

## 1. Before you start
- Read [docs/VISION.md](docs/VISION.md), [docs/SCOPE.md](docs/SCOPE.md) and [docs/QUALITY.md](docs/QUALITY.md).
- Pick a skill from [docs/CATALOG.md](docs/CATALOG.md) (P0 first) or propose a new one.
- Open a **Skill proposal** issue *before* writing, so nobody duplicates work. A maintainer will label it
  `accepted` and assign you.

## 2. Ways to contribute
| Contribution | Where |
|---|---|
| New skill | `skills/<domain>/<skill-name>/` |
| Improve a skill (accuracy, evals, freshness) | Existing skill folder |
| Eval reports from your agent/model | `reports/` |
| Fixtures (datasets, vulnerable demo apps) | `fixtures/` |
| Tooling (installer, linter, scanner, harness) | `tools/` |
| Arena briefs and scoring | `arena/` |
| Docs, translations 🌐 | `docs/` |
| External skill links | `registry/external.yaml` |

## 3. Writing a skill
1. Copy the template: `templates/skill/` → `skills/<NN-domain>/<your-skill>/`, then rename
   `SKILL.template.md` to `SKILL.md` (the template is named so installers don't pick it up as a real skill).
2. Fill in the frontmatter per [docs/SKILL-FORMAT.md](docs/SKILL-FORMAT.md). `name` must equal the folder name.
3. Write the body using the house structure (When to use → Inputs → Procedure → Verification → Security notes
   → Common mistakes → References).
4. Add ≥ 3 eval cases in `evals/cases.yaml`: a happy path, a trap, and a should-not-trigger case.
5. Run locally (Python 3.10+, no installs):
   ```bash
   python tools/skillctl/lint.py skills/<domain>/<skill>
   python tools/skillctl/scan.py skills/<domain>/<skill>
   python tools/skillctl/index.py                      # refresh registry/index.json and commit it
   python tools/skillctl/coverage.py                   # if you added owasp-llm / owasp-agentic metadata
   python -m unittest discover -s tools/skillctl/tests # if you changed tools or skill scripts
   pip install pyyaml && python tools/skillctl/eval.py --validate   # eval cases parse and fixtures exist
   ```
   Measure uplift (optional, free with Ollama): `python tools/skillctl/eval.py --skill <name> --adapter ollama`.
   Security skills should point their eval cases at a `fixtures/vuln-*` app with a `command_succeeds` check.
   Frontend skills can be exercised now with the Design Arena (`arena/README.md`).
6. Open a PR using the template. Fill in the provenance section if you adapted external content.

## 4. Rules that are never waived
- **Free.** No paid service may be required.
- **Licences.** Only adapt MIT/Apache/BSD/CC-BY content, with attribution ([ADR-0005](docs/adr/0005-consolidation-and-attribution.md)).
- **Safety.** No offensive content against systems the user doesn't own; red-team skills include an
  authorisation gate.
- **No secrets, telemetry or hidden network calls** in skills or scripts.
- **Cross-platform.** Scripts run on Windows, macOS and Linux (Python stdlib preferred).

## 5. Commit and PR conventions
- Conventional Commits: `feat(rag): add hybrid-retrieval skill`, `fix(security): …`, `docs: …`, `test(evals): …`.
- One skill per PR where possible.
- Expect review from a maintainer and, for security-relevant skills, the security maintainer.

## 6. Recognition
Contributors are listed in the README. Skill authors are credited in each skill's `metadata.author` (optional)
and in release notes.

By contributing you agree your contributions are licensed under the MIT License, and you agree to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).
