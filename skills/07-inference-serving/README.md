# 07-inference-serving

Serving stacks, quantisation, load testing and latency.

Available (each with eval cases and a tested script):
- [quantization-selection](quantization-selection/SKILL.md): GGUF, AWQ, GPTQ, FP8, NF4: exact/approx sizes, what fits, and measuring quality with KL divergence.
- [local-inference](local-inference/SKILL.md): Ollama and llama.cpp on your machine, bound to localhost; TTFT and tokens/s benchmark.
- [serving-stack-selection](serving-stack-selection/SKILL.md): vLLM vs SGLang vs llama.cpp vs Ollama; KV-cache capacity and decode-bound planner, ADR template.

Claude Code: `/plugin install aiforge-inference-serving --marketplace kumardhruv88/skills`

Want a skill that is not here? [Open a skill proposal](https://github.com/kumardhruv88/skills/issues/new?template=skill-proposal.yml).
Want to write one? See [CONTRIBUTING.md](../../CONTRIBUTING.md).
