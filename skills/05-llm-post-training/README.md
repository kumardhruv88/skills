# 05-llm-post-training

SFT, LoRA/QLoRA, DPO, GRPO and regression checks on free GPUs.

Available (each with eval cases and a tested standard-library script):
- [sft-dataset-curation](sft-dataset-curation/SKILL.md): Audit SFT data: roles, templates, MinHash near-dups, eval leakage, PII, boilerplate, language mix.
- [finetune-or-not](finetune-or-not/SKILL.md): Prompting, RAG, fine-tuning or both, decided from a measured baseline.
- [finetune-regression-check](finetune-regression-check/SKILL.md): Paired base-vs-fine-tune gate for target gain, forgetting and safety.
- [lora-qlora-finetuning](lora-qlora-finetuning/SKILL.md): LoRA/QLoRA on a free T4: adapter planner, resumable TRL training script, merge and GGUF export.

Claude Code: `/plugin install aiforge-llm-post-training --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
