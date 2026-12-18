# 03-deep-learning

Training diagnostics and PyTorch best practices.

Available (each with eval cases and a tested standard-library script):
- [gpu-oom-triage](gpu-oom-triage/SKILL.md): Classify CUDA/host/MPS OOMs (fragmentation, other process, leak, spikes) and fix in order of cost.
- [loss-divergence-triage](loss-divergence-triage/SKILL.md): Find the first bad step: NaN, spikes, divergence after warm-up, plateau, overfitting; reads trainer_state.json.
- [training-sanity-checks](training-sanity-checks/SKILL.md): Initial loss, overfit one batch, gradient flow, label checks before a long run; PyTorch harness.

Claude Code: `/plugin install aiforge-deep-learning --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
