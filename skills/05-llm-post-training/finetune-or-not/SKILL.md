---
name: finetune-or-not
description: Decide between better prompting, retrieval (RAG), fine-tuning (LoRA/QLoRA) or a combination before spending time on training - fine-tuning changes behaviour, format and style, RAG supplies knowledge that changes or needs citations, and a measured prompting baseline on a real eval set comes first. Includes a decision helper that turns a short description of the problem (goal, data, baseline and target scores, volume, privacy, GPU access) into a ranked recommendation with reasons and next steps. Use when someone asks "should we fine-tune", "RAG or fine-tuning", how to teach a model company knowledge or a house style, or when a fine-tune is proposed without a baseline.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/decide.py. The guidance applies to hosted and open-weight models.
metadata:
  domain: 05-llm-post-training
  type: decision
  tier: bronze
  hardware: cpu
  tags: fine-tuning,rag,prompting,decision,lora,llm,evaluation
  verified: "2026-12-18"
  version: "0.1.0"
---

# Fine-tune or Not

Fine-tuning is often proposed for the wrong problem. It is good at teaching **behaviour**: a format, a tone,
a narrow skill, consistent outputs, or matching a large model with a smaller and cheaper one. It is poor at
adding **knowledge**, especially knowledge that changes or needs a source. Decide with measurements, not
intuition.

## When to use
- Someone proposes fine-tuning, or asks "RAG or fine-tuning?"
- The model does not know company facts, or does not follow the house format or tone.
- LLM cost or latency is too high at volume.

## When not to use
- You have already decided to fine-tune and have data: go to `sft-dataset-curation` and
  `lora-qlora-finetuning`.
- Choosing a model or serving stack: see `serving-stack-selection`.

## Procedure

### 1. Build the eval set before anything else
Take 100-300 real inputs, with the expected answer or a clear pass/fail rubric (see
`golden-dataset-curation`). Every option below is judged by its score on this set. Without it, "fine-tuning
helped" is an opinion.

### 2. Measure prompting properly
In this order, measuring each step:
1. A clear system prompt: task, format, constraints, what to do when unsure.
2. 3-10 few-shot examples covering the hard cases.
3. A stronger or newer base model with the same prompt.
4. Structured output (JSON schema / grammar) if the problem is format.

Record the best score as the baseline. Many "we need fine-tuning" cases end here.

### 3. Name the gap: knowledge or behaviour?

| Symptom | Gap | Usual answer |
|---|---|---|
| Doesn't know our products, policies, docs | knowledge | RAG |
| Facts change weekly or monthly | knowledge | RAG (a fine-tune is outdated at the next change) |
| Must cite sources or say "not found" | knowledge | RAG |
| Ignores our format/tone despite good prompts | behaviour | fine-tune |
| Needs many examples in every prompt (long, costly) | behaviour | fine-tune to remove the few-shot prefix |
| Large model works but costs too much at volume | cost/latency | fine-tune or distil into a smaller model |
| Both: our facts, in our format | both | RAG + fine-tune (train on examples that include retrieved context) |

### 4. Run the decision helper
Describe the situation in JSON (see [assets/situation.example.json](assets/situation.example.json)):

```bash
python scripts/decide.py assets/situation.example.json
```

It returns `prompting`, `rag`, `finetune`, `rag+finetune` or `measure-first`, with reasons, ordered next
steps and warnings (too few training examples, no GPU, no eval set). The rules in it are the ones in this
skill. It does not replace the measurements, it tells you which to make next.

### 5. If fine-tuning: cost it honestly
- **Data**: hundreds of high-quality examples for format or style, thousands for a task. Curation is
  usually most of the work (`sft-dataset-curation`).
- **Compute**: LoRA/QLoRA on a free T4 works for models up to about 7-8B parameters
  (`vram-estimation`, `free-gpu-platforms`, `lora-qlora-finetuning`).
- **Maintenance**: every new base model, new behaviour or data fix means retraining and re-evaluating.
  Prompts and RAG indexes are much cheaper to change.
- **Risk**: fine-tuning can reduce general ability and weaken safety behaviour. Plan
  `finetune-regression-check` before you start.

### 6. Decide, write it down, and set a review date
Record the baseline, the target, the chosen option and why, in a short ADR. Revisit it when a new base model
is released: it may close the gap without training.

## Verification
- The decision cites measured scores on the same eval set for prompting and the chosen option.
- With RAG: a retrieval eval (recall of the right documents) as well as answer quality.
- With fine-tuning: target score reached on held-out data, and `finetune-regression-check` passes.

## Common mistakes
- Fine-tuning to "teach the model our documents". It memorises poorly, hallucinates more confidently and
  cannot cite.
- Skipping the prompting baseline, so nobody knows whether training helped.
- Comparing a fine-tuned model to a weak prompt instead of the best prompt.
- Evaluating on examples that were in the training data.
- Forgetting maintenance: the fine-tune falls behind the next base model release.

## Security notes
- Fine-tuning can weaken a model's safety behaviour, even on harmless data (Qi et al. 2023). Re-run safety
  evals after every fine-tune.
- RAG brings indirect prompt injection and access-control risks: see `indirect-injection-defense` and
  `rag-access-control`.
- Training data and RAG indexes both hold your data. Apply the same privacy rules to both.

## References
- Ovadia et al. (2023), *Fine-Tuning or Retrieval? Comparing Knowledge Injection in LLMs*, arXiv:2312.05934.
- Qi et al. (2023), *Fine-tuning Aligned Language Models Compromises Safety, Even When Users Do Not Intend
  To!*, arXiv:2310.03693.
- Hu et al. (2021), *LoRA: Low-Rank Adaptation of Large Language Models*, arXiv:2106.09685.
- Lewis et al. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, NeurIPS.
