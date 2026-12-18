# 06-gpu-distributed

VRAM estimation, parallelism, profiling and free-GPU recipes.

Available (each with eval cases and a tested standard-library script):
- [vram-estimation](vram-estimation/SKILL.md): Will it fit? Memory for inference, full fine-tune, LoRA/QLoRA, ZeRO/FSDP, from a config.json.
- [free-gpu-platforms](free-gpu-platforms/SKILL.md): Colab/Kaggle/ZeroGPU limits and session survival; atomic checkpoint ledger and session planner.

Claude Code: `/plugin install aiforge-gpu-distributed --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
