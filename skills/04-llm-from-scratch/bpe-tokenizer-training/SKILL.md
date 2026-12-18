---
name: bpe-tokenizer-training
description: Train a byte-level BPE tokenizer for a new language model - pre-tokenisation split pattern (GPT-2/GPT-4 style), byte fallback so no text is ever unknown, special tokens, vocabulary size, training with Hugging Face tokenizers or SentencePiece on real data - and check multilingual fertility (tokens per word, per character, and parity on parallel text) so Hindi, Arabic, Chinese and other scripts do not pay a hidden "tokenizer tax". Includes a readable standard-library byte-level BPE (train, encode, decode with exact round-trip, save/load JSON) and a fertility checker that flags languages costing more than 2x the best one. Use when building a tokenizer for pretraining from scratch, deciding vocab size, adding special tokens, or checking whether a tokenizer is fair to the languages you care about.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/bpe.py. For real corpora use Hugging Face tokenizers (Apache-2.0) or SentencePiece (Apache-2.0). No GPU needed.
metadata:
  domain: 04-llm-from-scratch
  type: playbook
  tier: bronze
  hardware: cpu
  tags: tokenizer,bpe,byte-level,sentencepiece,vocabulary,multilingual,fertility,pretraining,llm-from-scratch
  verified: "2026-12-18"
  version: "0.1.0"
---

# BPE Tokenizer Training

The tokenizer is the first layer of the model and the one you cannot change later: swap it and you train
again. It decides how long every sequence is, how big the embedding table is, and how much each language
pays per sentence. A tokenizer trained mostly on English can need 2-3x more tokens for the same sentence in
Hindi or Arabic. That means less context, slower generation and higher cost for those users. Check it before
you spend GPU time.

## When to use
- Building a tokenizer for a model you will pretrain from scratch (see `llm-from-scratch-path`).
- Choosing vocabulary size, pre-tokenisation and special tokens.
- "Why does my model use so many tokens for Hindi / Arabic / Chinese?" or "is this tokenizer fair to my
  languages?"
- Learning how BPE actually works, with code small enough to read in one sitting.

## When not to use
- Fine-tuning an existing model: keep its tokenizer. Adding tokens later needs new embeddings, which start
  untrained. See `sft-dataset-curation` for the data side.
- Only counting tokens for an API's pricing: use that model's own tokenizer.

## Inputs to gather first
1. Which languages, scripts and domains (code? maths? chat?) the model must handle, and in what proportion.
2. A sample of training text that matches that mix. A tokenizer needs far less text than the model:
   a representative sample of hundreds of MB is usually enough.
3. Model size and context length: they decide how much of the parameter budget the embeddings may take.
4. The special tokens the model will need (end of text, padding, chat roles, tool calls), decided now.

## Procedure

### 1. Know what byte-level BPE does
- Text becomes UTF-8 bytes. The first 256 ids are the 256 byte values, so **every** string can be
  encoded and there is no unknown token. Byte-level BPE came with GPT-2; SentencePiece calls the same
  idea "byte fallback".
- Training repeatedly finds the most frequent adjacent pair of ids and adds it as a new id (a "merge").
  Encoding applies the learned merges in the order they were learned (Sennrich et al. 2016).
- Merges never cross pre-token boundaries (step 2), so " the" can become one token but "e t" cannot.
- Decoding joins the bytes of each id. A slice of ids can end in the middle of a multi-byte character;
  decode to bytes and only turn complete sequences into text (streaming output must buffer).

### 2. Choose the pre-tokenisation split
Before BPE, a regex splits text into chunks (words with their leading space, numbers, punctuation,
whitespace). GPT-2's pattern, from `openai/gpt-2` `encoder.py`:

```text
's|'t|'re|'ve|'m|'ll|'d| ?\p{L}+| ?\p{N}+| ?[^\s\p{L}\p{N}]+|\s+(?!\S)|\s+
```

GPT-4's `cl100k_base` (in `tiktoken`) makes contractions case-insensitive, lets a word take one leading
non-letter, splits numbers into runs of **1-3 digits**, and treats newlines separately. `o200k_base` also
keeps combining marks (`\p{M}`) inside words. That matters for Devanagari, Thai, Arabic diacritics and
decomposed accents: with GPT-2's pattern a Hindi vowel sign splits off from its word.

`scripts/bpe.py` uses a **simplified GPT-4-style pattern written for Python's built-in `re`**, which has no
`\p{...}` classes. Letters are `[^\W\d_]`, combining marks (Unicode categories Mn/Mc/Me) are added from
`unicodedata`, numbers are split into 1-3 digits. It is close to, not identical to, tiktoken's pattern; use
the real libraries for production.

### 3. Pick the vocabulary size

| Model / data | Starting point | Why |
|---|---|---|
| Learning / TinyStories-scale (< 50M params), one language | 4k-16k | Embeddings stay a small share of parameters |
| Small GPT (100M-1B), mostly one language | 32k-50k | GPT-2 uses 50,257 |
| Multilingual or code-heavy | 64k-256k | Each script needs room; fertility checks decide |

- Embedding cost is `vocab x d_model` (twice if input and output embeddings are not tied). GPT-2 small:
  50,257 x 768 = 38.6M of its 124M parameters.
- Round the final size up to a multiple of 64 or 128 for GPU efficiency (nanoGPT pads 50,257 to 50,304).
- Larger vocabularies shorten sequences (more context per token, fewer steps) but each rare token gets
  fewer training updates. Under-trained tokens are a known failure (Land & Bartolo 2024).
- Decide with the fertility check (step 6), not by copying another model's number.

### 4. Reserve special tokens
- Add `<|endoftext|>` (document separator) at minimum, and reserve chat / tool / padding tokens now,
  even if unused, so you do not resize embeddings later.
- Special tokens are added **after** training and are never produced by merges.
- Text from users must **not** turn into special tokens. `bpe.py encode` treats special strings as plain
  text unless you pass `--allow-special`; tiktoken's `encode` raises on special text unless you allow it.

### 5. Train

**To learn, or for small experiments** (a few MB of text):

```bash
python scripts/bpe.py train assets/corpus.example.txt --vocab-size 500 --special "<|endoftext|>" --out tok.json
python scripts/bpe.py encode --tokenizer tok.json --text "Hello 👍🏽 नमस्ते"
python scripts/bpe.py decode --tokenizer tok.json --ids "72 101 108 108 111"
```

`train` stops early if no pair occurs at least `--min-frequency` times (default 2) and says so. Training is
deterministic: ties go to the smallest pair of ids. About 2 seconds for 2 MB of text and 4k vocab on a
laptop; for more, use a library.

**For real corpora: Hugging Face `tokenizers`** (Apache-2.0, Rust core). The API below is the 0.2x
series; 1.0.0 was released on 15 Dec 2026 and its Python reference docs are not complete yet, so pin a
version and check its docs before upgrading.

```python
from tokenizers import Tokenizer, models, pre_tokenizers, decoders, trainers

tok = Tokenizer(models.BPE())
tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
tok.decoder = decoders.ByteLevel()
trainer = trainers.BpeTrainer(vocab_size=32768, min_frequency=2,
                              special_tokens=["<|endoftext|>"],
                              initial_alphabet=pre_tokenizers.ByteLevel.alphabet())   # all 256 bytes
tok.train(["data/sample.txt"], trainer)        # or tok.train_from_iterator(lines, trainer=trainer)
tok.save("tokenizer.json")
```

**SentencePiece** (Apache-2.0) trains on raw text without whitespace pre-splitting, which suits languages
without spaces. Use `model_type="bpe"` and set `byte_fallback=True` (the default is false: unknown
characters would become `<unk>`):

```python
import sentencepiece as spm
spm.SentencePieceTrainer.train(input="data/sample.txt", model_prefix="tok", vocab_size=32000,
                               model_type="bpe", byte_fallback=True, character_coverage=0.9995,
                               user_defined_symbols=["<|endoftext|>"])
```

`character_coverage` defaults to 0.9995; characters outside the coverage fall back to bytes. Large inputs:
set `input_sentence_size` to sample sentences. Newer versions add `auto_character_coverage` (needs
`byte_fallback`); see the options doc.

### 6. Check multilingual fertility
Build a small **parallel** sample: the same sentences translated into every language you care about
(FLORES-200 is a common source; check its licence). Then:

```bash
python scripts/bpe.py fertility --tokenizer tok.json assets/fertility.example.tsv
```

Rows are `lang<TAB>text` (TSV) or `{"lang", "text"}` (JSONL). It reports per language:
- **tokens** for the whole sample, and the **ratio** to the cheapest language (parity, as in Petrov et al.
  2023). This is the fairest number: same meaning, different cost;
- **tokens per word** (fertility, as in Rust et al. 2021). Marked unreliable for Chinese, Japanese or Thai,
  which do not separate words with spaces;
- **tokens per character** and **bytes per token** (compression).

Languages with a ratio above `--threshold` (default 2.0) are flagged and the exit code is 1. For
non-parallel text use `--metric tokens-per-word`. The example fixture, trained on the mostly-English
example corpus, flags Hindi: that is the tokenizer tax.

| Finding | Fix |
|---|---|
| A target language > 2x the best | Add more of that language to the tokenizer's training sample (upsample), then retrain |
| Many languages high, vocab small | Raise vocab size, then re-check embedding share |
| Digits or code inflate counts | Check the split pattern (digit runs, whitespace runs for indentation) |
| Fine after retraining, but the model mix differs | Keep the tokenizer sample's language mix close to the pretraining mix |

### 7. Freeze and record
Save the tokenizer file next to the model, with the training sample's hash and language mix, the vocab size,
the special tokens and their ids. Run the checks under Verification on held-out text. The tokenizer
is now part of the model.

## Verification
- Round trip: `decode(encode(x)) == x` for held-out text in every language, emoji, whitespace runs, code
  and empty strings. The test suite for `bpe.py` checks this with fixed and random strings.
- No unknown tokens (byte-level or `byte_fallback=True`): encode text in a script absent from training.
- Fertility: every target language within your threshold (2x is a reasonable default) on a parallel
  sample, or a written reason why not.
- Special tokens: user text containing `<|endoftext|>` does not encode to the special id; the trainer
  places it where you meant.
- Compression on held-out text in your main language is close to the training text's bytes per token
  (much worse means the sample was not representative).

## Common mistakes
- Training the tokenizer on English-heavy text, then pretraining a multilingual model with it.
- Comparing tokens per word for Chinese or Thai, which do not use spaces between words. Use parity on
  parallel text instead.
- A pre-tokeniser that splits combining marks from their letters, so Devanagari or Arabic words never merge.
- Forgetting byte fallback in SentencePiece, so rare characters become `<unk>` and are lost.
- Adding special tokens after pretraining has started, or letting user text produce them.
- Decoding a partial stream of ids straight to text and printing replacement characters for split emoji.
- Copying a large vocab size into a tiny model, where the embedding table becomes most of the parameters.

## Security notes
- **Special-token injection**: if user text can produce control tokens (end of text, chat roles), users can
  end a turn or fake a system message. Encode untrusted text with special tokens disabled. See
  `prompt-injection-defense`.
- Tokenizer files can contain code paths in some formats (custom pre-tokenisers, remote code). Load
  tokenizers from trusted sources; `bpe.py` accepts only its own JSON format with a fixed, built-in regex,
  never a regex from the file (no ReDoS from untrusted files).
- The vocabulary is learned from data: emails, keys or names that repeat in the sample can become tokens
  and leak what the sample contained. Redact PII and secrets before training (see `pii-and-secret-redaction`).
- Inputs are size-capped (`--max-bytes`, 20 MB for fertility samples) to avoid runaway memory use.

## References
- Sennrich, Haddow & Birch (2016), *Neural Machine Translation of Rare Words with Subword Units*, ACL
  (arXiv:1508.07909). BPE for subwords.
- Radford et al. (2019), *Language Models are Unsupervised Multitask Learners* (GPT-2), byte-level BPE;
  split pattern in https://github.com/openai/gpt-2/blob/master/src/encoder.py
- tiktoken split patterns (`r50k_base`, `cl100k_base`, `o200k_base`):
  https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py
- Hugging Face tokenizers (Apache-2.0): https://github.com/huggingface/tokenizers
- SentencePiece (Apache-2.0) and its training options:
  https://github.com/google/sentencepiece/blob/master/doc/options.md
- Petrov et al. (2023), *Language Model Tokenizers Introduce Unfairness Between Languages*, NeurIPS
  (arXiv:2305.15425). Tokenization parity across languages.
- Rust et al. (2021), *How Good is Your Tokenizer? On the Monolingual Performance of Multilingual Language
  Models*, ACL (arXiv:2012.15613). Fertility.
- Land & Bartolo (2024), *Fishing for Magikarp: Automatically Detecting Under-trained Tokens in Large
  Language Models*, EMNLP (arXiv:2405.05417).
- Learn-by-building: rasbt/LLMs-from-scratch, chapter 2 bonus "BPE from scratch" (Apache-2.0),
  https://github.com/rasbt/LLMs-from-scratch
