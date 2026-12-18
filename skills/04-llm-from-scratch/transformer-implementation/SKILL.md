---
name: transformer-implementation
description: Implement a modern decoder-only transformer (Llama-style) in PyTorch and prove it is correct - token embeddings, causal self-attention with scaled_dot_product_attention, multi-head, grouped-query and multi-query attention (repeat_kv), rotary position embeddings (rotate-half vs interleaved layout, frequency base, position offsets with a KV cache), RMSNorm pre-norm, SwiGLU MLP, weight tying, GPT-2 style scaled init and a KV cache for generation. Ships a readable ~300-line model, tests that catch silent bugs (causality, KV-cache equivalence, RoPE relative position, GQA vs MHA, exact parameter count, initial loss ln(vocab)), and standard-library scripts to check RoPE conventions and count parameters. Use when writing a GPT or Llama from scratch, adding GQA, RoPE or a KV cache, porting weights between implementations, or when a from-scratch model trains but generates garbage.
license: MIT
compatibility: Python 3.10+. scripts/rope_check.py and scripts/param_count.py are standard library only. assets/model.py and assets/test_model.py need PyTorch 2.1+; the tests run on a CPU in seconds. Works on Windows, macOS and Linux, including Colab and Kaggle.
metadata:
  domain: 04-llm-from-scratch
  type: playbook
  tier: bronze
  hardware: cpu
  tags: transformer,pytorch,attention,rope,gqa,kv-cache,rmsnorm,swiglu,llm-from-scratch
  verified: "2026-12-18"
  version: "0.1.0"
---

# Transformer Implementation

A transformer with a bug still trains. The loss goes down, and the model is quietly worse: it peeks at future
tokens, forgets positions during generation, or cannot load a checkpoint. Build it from small parts, and test
each property that a bug would break.

## When to use
- Writing a GPT- or Llama-style decoder from scratch, for learning or for `small-gpt-pretraining`.
- Adding grouped-query attention (GQA), rotary embeddings (RoPE) or a KV cache to an existing model.
- Loading weights from another implementation (Meta, Hugging Face, llama2.c) into your own code.
- The model trains, but generation with a cache is worse than without, or output is garbage after porting.

## When not to use
- You only need to use or fine-tune a pretrained model: use Hugging Face Transformers, not your own code.
- Training-loop problems (data, optimizer, schedule, mixed precision): see `small-gpt-pretraining`.
- The loss is NaN or diverges: see `loss-divergence-triage`. A new loop that "does nothing": see
  `training-sanity-checks`.
- Tokenizer work: see `bpe-tokenizer-training`. The overall learning path: see `llm-from-scratch-path`.

## Procedure

### 1. Start from the reference model
`assets/model.py` is a complete Llama-style model with a `ModelConfig` dataclass. Copy it next to your
training code, or read it side by side with your own. The data flow:

```
idx (B,T) -> embedding -> N x [ x + Attn(RMSNorm(x)) ; x + SwiGLU(RMSNorm(x)) ] -> RMSNorm -> LM head -> logits
```

| Part | Choice in model.py | Why |
|---|---|---|
| Norm | RMSNorm, pre-norm, computed in fp32 | Pre-norm keeps the residual stream unnormalised and trains more stably than post-norm in deep stacks. |
| Attention | `F.scaled_dot_product_attention` (SDPA) | Uses fused kernels (Flash, memory-efficient) when available. |
| Heads | `n_kv_heads` = `n_heads` (MHA), 1 (MQA) or a divisor (GQA) | Fewer KV heads = smaller KV cache. |
| Positions | RoPE on q and k, rotate-half layout, base `rope_theta` | No position parameters; relative by construction. |
| MLP | SwiGLU `w2(silu(w1 x) * w3 x)`, hidden ≈ 8/3 · d | Same parameter count as a 4·d GELU MLP. |
| Biases | none | Llama convention; one less thing to decay or forget. |
| Head | tied to the embedding by default | Saves V·d parameters, which matters for small models. |

### 2. Attention: masks, heads and SDPA
- Shapes: q is `(B, H, T, hd)`, k and v are `(B, Hkv, S, hd)`. `hd = dim / n_heads`.
- GQA: each KV head serves `n_heads / n_kv_heads` *consecutive* query heads. `repeat_kv` expands
  `(B, Hkv, S, hd)` to `(B, H, S, hd)` with `expand` + `reshape`. PyTorch 2.5+ also has
  `scaled_dot_product_attention(..., enable_gqa=True)`, which the docs mark as experimental; `repeat_kv`
  works on every version.
- `is_causal=True` builds a **top-left** aligned mask (`ones(L, S).tril()`). That is right only when
  query length equals key length. With a KV cache it is wrong:

  | Situation | Correct mask |
  |---|---|
  | No cache, or prefill into an empty cache (T = S) | `is_causal=True` |
  | One new token with a cache (T = 1) | no mask: the token may see every cached position |
  | Several new tokens with a cache (1 < T < S) | bottom-right mask: `ones(T, S).tril(diagonal=S - T)` |

- SDPA raises an error if you pass both `attn_mask` and `is_causal=True`. A boolean mask means
  `True` = may attend.
- Apply dropout through `dropout_p` only while training (`dropout_p=p if self.training else 0.0`); SDPA
  does not look at `module.training`.

### 3. RoPE: get the layout, the base and the offset right
- Frequencies: pair `i` rotates by `position * theta^(-2i/hd)`. The base `theta` is part of the checkpoint:
  10000 for Llama 2, 500000 for Llama 3. A wrong base trains fine from scratch but breaks loaded weights.
- Layout: **rotate-half** pairs dims `i` and `i + hd/2` (Hugging Face Llama, `model.py`). **Interleaved**
  pairs `2i` and `2i+1` (RoFormer, Meta's original Llama code). Both are valid RoPE, but weights trained
  with one do not work in the other. Hugging Face converts Meta checkpoints by permuting the q/k projection
  rows. Check yours:

  ```bash
  python scripts/rope_check.py selftest                      # both layouts: relative-position property
  python scripts/rope_check.py rotate --vector "[1,0,0,0,0,0,0,0]" --position 2
  # take one head of YOUR implementation's rotated query at position 1000 and identify it
  python scripts/rope_check.py identify --vector "[...]" --position 1000 --output "[...]"
  ```

  `identify` tries both layouts with bases 10000, 500000 and 1000000 (or `--theta`). Exit 1 means none
  matched: check the position offset, partial rotary dims or RoPE scaling.
- Offset: with a KV cache the new token is at position `cache.length`, not 0. Slice the cos/sin tables
  with `[start:start + T]`. Forgetting this is the classic KV-cache bug: the model works in training and
  degrades during cached generation.
- Rotate k **before** writing it to the cache. Apply RoPE to q and k only, never to v.
- Compute the rotation in fp32 and cast back; build the cos/sin tables in fp32.

### 4. Initialise and count parameters
- All linear and embedding weights: normal, std 0.02. The two projections that write into the residual
  stream (`attn.wo`, `mlp.w2`) get std `0.02 / sqrt(2 * n_layers)`, following GPT-2's scaled residual
  init. RMSNorm weights start at 1.
- Tie the head *after* creating both modules: `self.lm_head.weight = self.tok_emb.weight`. Count
  parameters with `sum(p.numel() for p in model.parameters())`, which counts a tied tensor once.
- The exact count must match the formula:

  ```bash
  python scripts/param_count.py --vocab-size 32000 --dim 288 --n-layers 6 --n-heads 6   # 15,191,712
  python scripts/param_count.py --config config.json --expect 15191712                 # exit 1 on mismatch
  ```

  It also reads Hugging Face Llama `config.json` files (e.g. Llama 3.1 8B: 8,030,261,248). A mismatch means
  a missing or extra layer, an untied head you thought was tied, biases, or a wrong SwiGLU hidden size.

### 5. Generate with a KV cache
`model.generate(idx, max_new_tokens, temperature, top_k)` prefills the prompt once, then feeds one token
per step. Temperature 0 means greedy. The cache is preallocated to `max_seq_len`; `generate` refuses to go
past it instead of silently cropping positions.

### 6. Run the correctness tests

```bash
cd assets && python -m unittest test_model.py      # or: python -m pytest test_model.py -q
```

| Test | Catches |
|---|---|
| causality: change tokens after position t, logits before t must not change | missing or wrong causal mask |
| KV-cache equivalence: prefill + chunk + one-token steps == full forward | RoPE offset, top-left mask with a cache, cache indexing |
| cached vs uncached greedy generation are identical | the same, end to end |
| RoPE: `<R(m)q, R(n)k>` depends only on m - n; norm preserved | wrong frequencies or rotation |
| RoPE pins rotate-half (dim 0 pairs with dim hd/2) | silent layout change that breaks checkpoints |
| GQA == MHA with K/V weights repeated per group | `repeat_kv` repeating heads in the wrong order |
| parameter count == formula; RoPE buffers not in `state_dict` | extra/missing modules, untied head |
| initial loss within 5% of ln(vocab) | init too large, softmax applied twice |
| scaled residual init; overfit one batch | init bugs, detached graph |

Run them on your own model by adapting the imports. A change to attention, positions or the cache is not done
until these pass.

## Verification
- `python -m unittest test_model.py` passes (13 tests, CPU, seconds).
- `param_count.py --expect <model.num_params()>` exits 0 for the config you will train.
- `rope_check.py identify` matches the layout and base of any checkpoint you load.
- Before a long run, `training-sanity-checks` passes on the real data (loss at init, overfit one batch).

## Common mistakes
- `is_causal=True` while decoding with a KV cache. The new token then sees only position 0.
- RoPE positions restart at 0 for each generated token. Use the cache length as the offset.
- Loading Meta-layout (interleaved) weights into rotate-half code, or the reverse, without permuting q/k.
- `repeat_interleave` vs `repeat` mix-ups in GQA: query heads `j * n_rep ... (j+1) * n_rep - 1` share KV head
  `j`. The GQA-vs-MHA test catches this.
- Calling `nn.Embedding` and `nn.Linear` with separate weights and believing they are tied; or tying first and
  then re-initialising one of them with a different std.
- Post-norm (`norm(x + f(x))`) copied from the 2017 paper into a deep model, which then needs careful warm-up.
- Casting the whole model to fp16/bf16 with `.half()`: RoPE tables and RMSNorm lose precision. Keep weights in
  fp32 and use autocast for training.
- Dropout left on during evaluation, or `model.train()` never called again after evaluation.
- Labels not shifted: `targets` must be `idx` moved left by one. The initial loss is then far below ln(V).

## Security notes
- Load checkpoints with `torch.load(path, weights_only=True)` (the default since PyTorch 2.6), or use
  safetensors. Never unpickle model files from unknown sources: see `model-file-scanning`.
- `model.py` and the scripts make no network calls.

## References
- Vaswani et al. (2017), *Attention Is All You Need*, arXiv:1706.03762.
- Su et al. (2021), *RoFormer: Enhanced Transformer with Rotary Position Embedding*, arXiv:2104.09864.
- Zhang and Sennrich (2019), *Root Mean Square Layer Normalization*, arXiv:1910.07467.
- Shazeer (2020), *GLU Variants Improve Transformer*, arXiv:2002.05202 (SwiGLU).
- Shazeer (2019), *Fast Transformer Decoding: One Write-Head is All You Need*, arXiv:1911.02150 (MQA).
- Ainslie et al. (2023), *GQA: Training Generalized Multi-Query Transformer Models from Multi-Head
  Checkpoints*, arXiv:2305.13245.
- Press and Wolf (2017), *Using the Output Embedding to Improve Language Models*, arXiv:1608.05859 (tying).
- Radford et al. (2019), *Language Models are Unsupervised Multitask Learners* (GPT-2): residual weights
  scaled by 1/sqrt(N) at init.
- Touvron et al. (2023), *Llama 2*, arXiv:2307.09288; Llama Team (2024), *The Llama 3 Herd of Models*,
  arXiv:2407.21783 (RoPE base 500,000).
- PyTorch docs: `torch.nn.functional.scaled_dot_product_attention` (top-left causal alignment,
  `enable_gqa`, error when both `attn_mask` and `is_causal` are set).
- Hugging Face Transformers `modeling_llama.py`: `rotate_half`, `apply_rotary_pos_emb`, `repeat_kv`.
- Karpathy, llama2.c (MIT): the 15M-parameter TinyStories configuration used as the example above.
