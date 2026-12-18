"""Correctness tests for model.py. Each test targets a bug that trains without crashing.

Run (CPU is enough, ~10 s):
    python -m pytest test_model.py -q          # or: python -m unittest test_model.py
Tests skip when PyTorch is not installed.
"""

from __future__ import annotations

import importlib.util
import math
import sys
import unittest
from pathlib import Path

try:
    import torch
except ImportError:  # the file must still import so CI without torch can skip it
    torch = None


def load_model_module():
    """Load the model.py next to this file under a unique name (no clash with other model.py files)."""
    name = "transformer_impl_model"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "model.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


def tiny(M, **overrides):
    kw = dict(vocab_size=97, dim=32, n_layers=2, n_heads=4, n_kv_heads=2, max_seq_len=32)
    kw.update(overrides)
    return M.ModelConfig(**kw)


@unittest.skipIf(torch is None, "PyTorch is not installed")
class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.M = load_model_module()

    def setUp(self):
        torch.manual_seed(0)

    def build(self, **overrides):
        model = self.M.Transformer(tiny(self.M, **overrides))
        model.train(False)   # inference mode: dropout off
        return model

    def test_causality(self):
        """Changing future tokens must not change logits at earlier positions."""
        model = self.build()
        idx = torch.randint(0, 97, (2, 16))
        changed = idx.clone()
        changed[:, 10:] = torch.randint(0, 97, (2, 6))
        with torch.no_grad():
            a, _ = model(idx)
            b, _ = model(changed)
        torch.testing.assert_close(a[:, :10], b[:, :10], atol=1e-5, rtol=0)
        self.assertFalse(torch.allclose(a[:, 10:], b[:, 10:]))

    def test_kv_cache_matches_full_forward(self):
        """Prefill + chunked + one-token decoding with the cache must equal one full forward pass."""
        model = self.build()
        idx = torch.randint(0, 97, (2, 20))
        with torch.no_grad():
            full, _ = model(idx)
            cache = model.new_cache(2)
            parts = [model(idx[:, :8], cache=cache)[0],          # prefill (t == s: causal mask)
                     model(idx[:, 8:12], cache=cache)[0]]        # chunk with a cache (needs bottom-right mask)
            for i in range(12, 20):                              # one token at a time
                parts.append(model(idx[:, i:i + 1], cache=cache)[0])
        torch.testing.assert_close(torch.cat(parts, dim=1), full, atol=1e-4, rtol=1e-4)
        self.assertEqual(cache.length, 20)

    def test_cached_and_uncached_greedy_generation_agree(self):
        model = self.build()
        prompt = torch.randint(0, 97, (1, 5))
        a = model.generate(prompt, 12, temperature=0, use_cache=True)
        b = model.generate(prompt, 12, temperature=0, use_cache=False)
        self.assertTrue(torch.equal(a, b))
        self.assertEqual(a.shape, (1, 17))

    def test_rope_relative_position(self):
        """<rope(q, m), rope(k, n)> depends only on m - n."""
        M = self.M
        cos, sin = M.rope_cache(8, 64, 10000.0)
        q = torch.randn(1, 1, 1, 8, dtype=torch.float64)
        k = torch.randn(1, 1, 1, 8, dtype=torch.float64)
        cos, sin = cos.double(), sin.double()

        def score(m, n):
            return float((M.apply_rope(q, cos[m:m + 1], sin[m:m + 1])
                          * M.apply_rope(k, cos[n:n + 1], sin[n:n + 1])).sum())

        self.assertAlmostEqual(score(5, 2), score(40, 37), places=6)   # tables are fp32
        self.assertAlmostEqual(score(0, 0), float((q * k).sum()), places=9)   # position 0 = identity
        self.assertNotAlmostEqual(score(5, 2), score(5, 4), places=3)

    def test_rope_uses_rotate_half_convention(self):
        """Pins the convention used by Hugging Face Llama checkpoints: dims i and i + head_dim/2 are a pair."""
        M = self.M
        cos, sin = M.rope_cache(8, 4, 10000.0)
        x = torch.zeros(1, 1, 1, 8)
        x[..., 0] = 1.0                                          # unit vector in dim 0 (frequency 1)
        out = M.apply_rope(x, cos[2:3], sin[2:3])[0, 0, 0]       # position 2 -> angle 2 rad
        self.assertAlmostEqual(float(out[0]), math.cos(2.0), places=6)
        self.assertAlmostEqual(float(out[4]), math.sin(2.0), places=6)   # partner is dim 4, not dim 1
        self.assertAlmostEqual(float(out[1]), 0.0, places=6)

    def test_rope_preserves_norm(self):
        M = self.M
        cos, sin = M.rope_cache(16, 32, 10000.0)
        x = torch.randn(2, 3, 32, 16)
        torch.testing.assert_close(M.apply_rope(x, cos, sin).norm(dim=-1), x.norm(dim=-1))

    def test_gqa_equals_mha_with_repeated_kv_weights(self):
        """A GQA model equals an MHA model whose K/V projections repeat each KV head for its query group."""
        gqa = self.build(n_kv_heads=2)
        mha = self.build(n_kv_heads=4)
        sd = gqa.state_dict()
        hd, rep = gqa.cfg.head_dim, gqa.cfg.n_heads // gqa.cfg.n_kv_heads
        for key in list(sd):
            if key.endswith(("attn.wk.weight", "attn.wv.weight")):
                w = sd[key].view(gqa.cfg.n_kv_heads, hd, -1)
                sd[key] = w.repeat_interleave(rep, dim=0).reshape(-1, w.size(-1))
        mha.load_state_dict(sd)
        idx = torch.randint(0, 97, (2, 12))
        with torch.no_grad():
            torch.testing.assert_close(gqa(idx)[0], mha(idx)[0], atol=1e-5, rtol=1e-5)
        x = torch.randn(2, 4, 5, 8)
        self.assertIs(self.M.repeat_kv(x, 1), x)

    def test_param_count_matches_formula(self):
        for overrides in ({}, {"n_kv_heads": 1}, {"tie_embeddings": False}, {"ffn_hidden": 50}):
            model = self.build(**overrides)
            self.assertEqual(model.num_params(), self.M.expected_num_params(model.cfg), overrides)
        self.assertNotIn("rope_cos", self.build().state_dict())   # derived buffers are not saved

    def test_weight_tying(self):
        model = self.build()
        self.assertIs(model.lm_head.weight, model.tok_emb.weight)
        self.assertIsNot(self.build(tie_embeddings=False).lm_head.weight,
                         self.build(tie_embeddings=False).tok_emb.weight)

    def test_initial_loss_close_to_ln_vocab(self):
        model = self.build(vocab_size=1000, dim=64, n_heads=4, n_kv_heads=4)
        idx = torch.randint(0, 1000, (8, 32))
        with torch.no_grad():
            _, loss = model(idx[:, :-1], idx[:, 1:])
        self.assertLess(abs(float(loss) - math.log(1000)) / math.log(1000), 0.05)

    def test_scaled_residual_init(self):
        model = self.build(dim=256, n_heads=4, n_kv_heads=4, n_layers=8)
        expected = 0.02 / math.sqrt(2 * 8)
        for block in model.layers:
            self.assertAlmostEqual(float(block.attn.wo.weight.detach().std()), expected, delta=expected * 0.1)
        self.assertAlmostEqual(float(model.layers[0].attn.wq.weight.detach().std()), 0.02, delta=0.002)

    def test_overfits_one_batch(self):
        model = self.build()
        model.train()
        idx = torch.randint(0, 97, (4, 17))
        opt = torch.optim.AdamW(model.parameters(), lr=3e-3)
        first = None
        for _ in range(150):
            _, loss = model(idx[:, :-1], idx[:, 1:])
            first = first if first is not None else float(loss.detach())
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        self.assertLess(float(loss.detach()), 0.1 * first)

    def test_rejects_too_long_sequences_and_bad_config(self):
        model = self.build()
        with self.assertRaises(ValueError):
            model(torch.zeros(1, 33, dtype=torch.long))
        with self.assertRaises(ValueError):
            tiny(self.M, n_heads=4, n_kv_heads=3)
        with self.assertRaises(ValueError):
            tiny(self.M, dim=30, n_heads=4)     # dim not divisible by n_heads
        with self.assertRaises(ValueError):
            tiny(self.M, dim=36, n_heads=4)     # head_dim 9 is odd: RoPE needs pairs


if __name__ == "__main__":
    unittest.main()
