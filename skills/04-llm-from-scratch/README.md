# 04-llm-from-scratch

Build your own LLM on free hardware: tokenizer to pretraining to evaluation.

Available (each with eval cases and a tested script):
- [llm-from-scratch-path](llm-from-scratch-path/SKILL.md): The tokenizer → transformer → pretraining → eval path; compute budget in FLOPs, tokens and GPU hours.
- [bpe-tokenizer-training](bpe-tokenizer-training/SKILL.md): Byte-level BPE from scratch with special-token safety and multilingual fertility checks.
- [transformer-implementation](transformer-implementation/SKILL.md): Llama-style decoder (RoPE, RMSNorm, GQA, SwiGLU, KV cache) with tests that catch subtle bugs.
- [small-gpt-pretraining](small-gpt-pretraining/SKILL.md): Pretrain a small GPT on TinyStories-scale data on a free GPU; resumable, bit-exact on CPU.

Claude Code: `/plugin install aiforge-llm-from-scratch --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
