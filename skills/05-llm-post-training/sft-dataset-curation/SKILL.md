---
name: sft-dataset-curation
description: Build and audit a supervised fine-tuning (SFT) dataset that teaches the behaviour you want - chat, prompt-completion or Alpaca format - by fixing structure (roles, final assistant turn, chat template), removing exact and near duplicates, preventing train/eval leakage, stripping PII and secrets, removing refusal boilerplate, checking language and length, and sizing the set. Includes a standard-library auditor with MinHash near-duplicate detection that scales to large JSONL files. Use when preparing data for LoRA/QLoRA or full fine-tuning with TRL, Unsloth or Axolotl, when a fine-tune learned odd habits, or before sharing or training on a dataset from outside sources.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/sft_audit.py. Output formats match Hugging Face TRL (messages, prompt/completion), Unsloth and Axolotl conventions.
metadata:
  domain: 05-llm-post-training
  type: playbook
  tier: bronze
  hardware: cpu
  tags: fine-tuning,sft,dataset,data-quality,deduplication,lora,multilingual,privacy
  verified: "2026-12-18"
  version: "0.1.0"
---

# SFT Dataset Curation

A fine-tune copies its data's habits exactly: a stray refusal phrase, an always-identical system prompt, a
duplicated example or a leaked eval question all show up in the model. A few thousand clean, varied,
correct examples beat a large noisy set. This skill makes the data match the behaviour you want, and checks
it before any GPU time is spent.

## When to use
- Preparing data for SFT (LoRA, QLoRA or full) with TRL `SFTTrainer`, Unsloth or Axolotl.
- A fine-tuned model shows odd habits: refuses too often, answers in the wrong language, repeats phrases,
  needs one exact system prompt.
- Before training on, or publishing, data collected from users, logs, the web or another model.

## When not to use
- Deciding whether to fine-tune at all: see `finetune-or-not`.
- Preference data (chosen/rejected pairs for DPO) and RL rewards: related, but they have their own checks.
- Evaluation sets: see `golden-dataset-curation`. Keep eval data separate and run the leakage check here
  against it.

## Procedure

### 1. Define the target behaviour first
Write 10-20 ideal examples by hand: tone, length, format (Markdown? JSON?), when to refuse, when to ask a
question back, which language to answer in. Every collected or generated example is judged against these.
If you cannot write them, fine-tuning will not find them for you.

### 2. Pick one format and keep it
- **chat** (preferred for assistants): `{"messages": [{"role": "system"|"user"|"assistant"|"tool", "content": "..."}]}`.
  The last message must be the assistant turn being learned.
- **prompt-completion**: `{"prompt": "...", "completion": "..."}`, for single-turn tasks.
- **alpaca**: `{"instruction", "input", "output"}`, legacy. Convert to chat when you can.

Store plain text. **Do not put chat-template tokens** (`<|im_start|>`, `[INST]`, `<|eot_id|>`) in the data:
the trainer applies the model's own template, and pre-templated text gets templated twice. Train on
completions only (mask the prompt tokens). TRL does this for prompt-completion data, and for chat data with
its assistant-only loss option. Check your trainer version's docs for the exact flag.

### 3. Collect and clean
- Sources: your own logs (with consent and redaction), expert-written examples, and model-generated data.
  Check the model's terms of use for generated data, and review a sample by hand.
- Remove: wrong answers, refusal and "As an AI language model" boilerplate (unless refusals are the
  behaviour you want, and then only for the right requests), truncated answers and broken encodings.
- Vary the system prompts and phrasing. If every example has the same system prompt, the model may only
  behave well with exactly that prompt.
- Redact PII and secrets before anything else (see `pii-and-secret-redaction`).

### 4. Audit

```bash
python scripts/sft_audit.py train.jsonl --eval eval.jsonl --max-chars 12000
```

**Errors** (exit 1):
- invalid JSON, or mixed or unknown formats;
- bad roles, or a system message that isn't first;
- no final assistant turn, or an empty one;
- **train/eval leakage**: the same prompt in both sets.

**Warnings**, which become failures with `--strict`:
- exact duplicates, and near-duplicates (MinHash over word 3-shingles, estimated Jaccard ≥
  `--near-threshold`, default 0.8);
- PII and secrets (the values are never printed);
- refusal boilerplate, and raw template tokens;
- the user writing in one script and the assistant answering in another (Latin vs Cyrillic, Devanagari,
  Han, ...);
- examples longer than your max sequence length (they would be truncated), and one system prompt for
  everything.

It also prints length percentiles, turn counts, the script mix and duplicate rates. `--json` gives
machine-readable output.

### 5. Fix, don't just filter
- Duplicates: keep one. Near-duplicates from one template are a sign of low variety: rewrite or drop them.
- Leakage: remove the item from the training set, never from the eval set. Then check that the eval set
  still covers what it should.
- Length: set the trainer's max sequence length from the p95 (in tokens, with the model's tokenizer) and
  decide what to do with longer examples: split, shorten or drop. Silent truncation cuts off the answers,
  which are exactly what the model is learning.
- Language: answers should be in the user's language unless translation is the task. Balance languages on
  purpose (see `multilingual-finetuning` when available).

### 6. Size and split
- Hundreds of high-quality examples can teach a format or style. Thousands are typical for a domain task.
  More data rarely fixes bad data.
- Hold out a fixed eval split (e.g. 5-10%, at least 100 examples) *before* any cleaning that looks at
  answers, and split by source or user, so related examples do not end up on both sides.
- Version the dataset (file hash and the audit's JSON output) with every training run.

## Verification
- `sft_audit.py train.jsonl --eval eval.jsonl` exits 0. With `--strict`, every remaining warning has been
  reviewed.
- A random sample of 50 examples, read by a person, matches the target behaviour from step 1.
- After training, the regression check (`finetune-regression-check`) shows the target behaviour improved
  and general ability and safety did not drop.

## Common mistakes
- Pre-applying a chat template, or mixing templates from different models.
- Training on the prompt tokens as well as the answer, so the model learns to imitate users.
- Leaving refusal boilerplate from generated data in place, so the fine-tune refuses more.
- Deduplicating only exact matches, so templated near-duplicates dominate.
- Building the eval set from the cleaned training pool *after* deduplication, which leaves leaked
  paraphrases on both sides.
- Ignoring length: long examples truncated in the middle of the answer.

## Security notes
- Training data can be **poisoned**: a few crafted examples can plant a trigger phrase that changes
  behaviour. Know every source. Review samples from each source, and keep the provenance of every example.
- Fine-tuned models can repeat training data word for word. Treat PII and secrets in SFT data as if they
  were published (the auditor flags emails, card numbers and common key formats; use proper redaction).
- Data from users needs consent and a lawful basis. Respect deletion requests in future training versions.

## References
- Hugging Face TRL docs: dataset formats (conversational, prompt-completion), `SFTTrainer`, completion-only
  and assistant-only loss.
- Zhou et al. (2023), *LIMA: Less Is More for Alignment*, arXiv:2305.11206 (small, curated SFT sets).
- Lee et al. (2022), *Deduplicating Training Data Makes Language Models Better*, ACL.
- Broder (1997), *On the resemblance and containment of documents* (MinHash); Li, Owen & Zhang (2012),
  *One Permutation Hashing*, NeurIPS.
- Carlini et al. (2021), *Extracting Training Data from Large Language Models*, USENIX Security.
