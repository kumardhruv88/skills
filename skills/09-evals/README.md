# 09-evals

Eval strategy, error analysis, judge calibration and CI regression evals.

Available:
- [eval-strategy](eval-strategy/SKILL.md): decide what to evaluate and how; sample sizes and an eval-plan checker.
- [error-analysis](error-analysis/SKILL.md): open and axial coding of traces into a failure taxonomy; saturation, kappa, stratified sampling.
- [golden-dataset-curation](golden-dataset-curation/SKILL.md): build and validate trustworthy eval sets.
- [llm-as-judge-calibration](llm-as-judge-calibration/SKILL.md): judge TPR/TNR and bias-corrected pass rates.
- [regression-evals-in-ci](regression-evals-in-ci/SKILL.md): promptfoo + Ollama on every PR with a McNemar gate.

Claude Code: `/plugin install aiforge-evals --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
