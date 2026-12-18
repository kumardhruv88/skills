"""Tests for the transformer-implementation and small-gpt-pretraining skills.

Standard-library scripts are always tested. Tests that need PyTorch (and NumPy for train.py) skip when it is
missing, so CI without torch still runs everything else.
"""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import math
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TI = REPO / "skills/04-llm-from-scratch/transformer-implementation"
SG = REPO / "skills/04-llm-from-scratch/small-gpt-pretraining"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


rc_mod = load(TI / "scripts/rope_check.py", "rope_check")
pc = load(TI / "scripts/param_count.py", "param_count")
tf = load(SG / "scripts/token_file.py", "token_file")
pd = load(SG / "assets/prepare_data.py", "prepare_data")

try:
    import torch  # noqa: F401
    HAVE_TORCH = True
except ImportError:
    HAVE_TORCH = False
try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

STORY_WORDS = (["Tom", "Lily", "Sam", "Mia"], ["ball", "cat", "tree", "cake"])


def write_stories(path: Path, n: int = 300, sep: str = "\n<|endoftext|>\n") -> None:
    import random
    r = random.Random(0)
    names, things = STORY_WORDS
    docs = [f"{r.choice(names)} had a {r.choice(things)}. {r.choice(names)} liked the {r.choice(things)}. The end."
            for _ in range(n)]
    path.write_text(sep.join(docs), encoding="utf-8")


def write_raw_token_file(path: Path, tokens, vocab: int, itemsize: int = 2, eot=None, count=None) -> None:
    code = "<" + ("H" if itemsize == 2 else "I") * len(tokens)
    header = tf.pack_header(itemsize, vocab, eot, len(tokens) if count is None else count)
    path.write_bytes(header + struct.pack(code, *tokens))


class AssetSyntaxTests(unittest.TestCase):
    def test_all_python_files_parse_as_python_310(self):
        files = sorted(TI.rglob("*.py")) + sorted(SG.rglob("*.py"))
        self.assertGreaterEqual(len(files), 7)
        for f in files:
            with self.subTest(file=f.name):
                text = f.read_text(encoding="utf-8")
                ast.parse(text, filename=str(f), feature_version=(3, 10))
                self.assertNotIn("\r\n", text)

    def test_model_copy_is_identical(self):
        self.assertEqual((TI / "assets/model.py").read_bytes(), (SG / "assets/model.py").read_bytes(),
                         "small-gpt-pretraining/assets/model.py must stay an exact copy")

    def test_token_format_constants_agree(self):
        self.assertEqual(pd.MAGIC, tf.MAGIC)
        self.assertEqual(pd.HEADER.format, tf.HEADER.format)
        self.assertEqual(pd.VERSION, tf.VERSION)
        self.assertEqual(tf.HEADER.size, 32)
        tree = ast.parse((SG / "assets/train.py").read_text(encoding="utf-8"))
        consts = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name)}
        self.assertEqual(ast.literal_eval(consts["MAGIC"]), tf.MAGIC)
        self.assertEqual(ast.literal_eval(consts["VERSION"]), tf.VERSION)
        self.assertEqual(ast.literal_eval(consts["HEADER"].args[0]), tf.HEADER.format)


class RopeCheckTests(unittest.TestCase):
    def test_selftest_passes(self):
        for d in (2, 8, 64, 128):
            rc, out, _ = run(rc_mod.main, ["selftest", "--head-dim", str(d), "--json"])
            self.assertEqual(rc, 0, out)
            self.assertTrue(json.loads(out)["ok"])
        rc, out, _ = run(rc_mod.main, ["selftest", "--theta", "500000"])
        self.assertEqual(rc, 0)
        self.assertIn("PASS  permutation-maps-conventions", out)

    def test_rotate_reference_values(self):
        half = rc_mod.rotate([1.0, 0.0, 0.0, 0.0], 2, convention="half")
        inter = rc_mod.rotate([1.0, 0.0, 0.0, 0.0], 2, convention="interleaved")
        for got, want in zip(half, [math.cos(2), 0.0, math.sin(2), 0.0]):
            self.assertAlmostEqual(got, want, places=12)
        for got, want in zip(inter, [math.cos(2), math.sin(2), 0.0, 0.0]):
            self.assertAlmostEqual(got, want, places=12)
        rc, out, _ = run(rc_mod.main, ["rotate", "--vector", "[0,1]", "--position", "1"])
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(json.loads(out)[0], -math.sin(1), places=9)

    def test_relative_position_property(self):
        q, k = [0.3, -1.2, 0.5, 2.0, 0.1, -0.4], [1.0, 0.2, -0.7, 0.3, 0.9, 0.5]
        for conv in rc_mod.CONVENTIONS:
            a = rc_mod.dot(rc_mod.rotate(q, 9, convention=conv), rc_mod.rotate(k, 4, convention=conv))
            b = rc_mod.dot(rc_mod.rotate(q, 105, convention=conv), rc_mod.rotate(k, 100, convention=conv))
            self.assertAlmostEqual(a, b, places=10)

    def test_identify_convention_and_theta(self):
        vec = [0.5, -1.0, 0.25, 2.0, 1.5, -0.5, 0.75, 1.0]
        for conv, theta in (("half", 10000.0), ("interleaved", 10000.0), ("half", 500000.0)):
            out = rc_mod.rotate(vec, 1000, theta, conv)
            rc, text, _ = run(rc_mod.main, ["identify", "--vector", json.dumps(vec), "--position", "1000",
                                            "--output", json.dumps(out), "--json"])
            self.assertEqual(rc, 0, text)
            match = json.loads(text)["match"]
            self.assertEqual((match["convention"], match["theta"]), (conv, theta))
        rc, _, _ = run(rc_mod.main, ["identify", "--vector", json.dumps(vec), "--position", "1000",
                                     "--output", json.dumps(rc_mod.rotate(vec, 999, 10000.0))])
        self.assertEqual(rc, 1)   # wrong position offset: no layout matches

    def test_usage_errors(self):
        for argv in (["rotate", "--vector", "[1,2,3]", "--position", "1"],
                     ["rotate", "--vector", "not json", "--position", "1"],
                     ["rotate", "--vector", "[true, 1]", "--position", "1"],
                     ["rotate", "--vector", "[1,0]", "--position", "1", "--theta", "-5"],
                     ["selftest", "--head-dim", "7"],
                     ["identify", "--vector", "[1,0]", "--position", "1", "--output", "[1,0,0,0]"],
                     ["bogus"], []):
            with self.subTest(argv=argv):
                self.assertEqual(run(rc_mod.main, argv)[0], 2)


class ParamCountTests(unittest.TestCase):
    def test_llama2c_15m(self):
        r = pc.count({"vocab_size": 32000, "dim": 288, "n_layers": 6, "n_heads": 6})
        self.assertEqual(r["config"]["ffn_hidden"], 768)
        self.assertEqual(r["total"], 15_191_712)
        rc, _, _ = run(pc.main, ["--vocab-size", "32000", "--dim", "288", "--n-layers", "6", "--n-heads", "6",
                                 "--expect", "15191712"])
        self.assertEqual(rc, 0)
        rc, out, _ = run(pc.main, ["--vocab-size", "32000", "--dim", "288", "--n-layers", "6", "--n-heads", "6",
                                   "--expect", "24407712"])
        self.assertEqual(rc, 1)
        self.assertIn("MISMATCH", out)
        untied = pc.count({"vocab_size": 32000, "dim": 288, "n_layers": 6, "n_heads": 6, "tie_embeddings": False})
        self.assertEqual(untied["total"], 15_191_712 + 32000 * 288)

    def test_hf_llama_config(self):
        cfg = REPO / "skills/06-gpu-distributed/vram-estimation/assets/llama-8b-style.config.json"
        rc, out, _ = run(pc.main, ["--config", str(cfg), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["total"], 8_030_261_248)   # Llama 3.1 8B

    def test_gqa_and_mqa(self):
        mha = pc.count({"vocab_size": 100, "dim": 64, "n_layers": 2, "n_heads": 8})
        mqa = pc.count({"vocab_size": 100, "dim": 64, "n_layers": 2, "n_heads": 8, "n_kv_heads": 1})
        self.assertEqual(mha["total"] - mqa["total"], 2 * 2 * 64 * (64 - 8))

    def test_invalid_configs(self):
        base = ["--vocab-size", "100", "--dim", "64", "--n-layers", "2"]
        for extra in (["--n-heads", "6"], ["--n-heads", "8", "--n-kv-heads", "3"], ["--n-heads", "64"],
                      ["--n-heads", "0"]):
            with self.subTest(extra=extra):
                self.assertEqual(run(pc.main, base + extra)[0], 2)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "c.json"
            bad.write_text(json.dumps({"vocab_size": 10, "hidden_size": 64, "num_hidden_layers": 1,
                                       "num_attention_heads": 4, "attention_bias": True}), encoding="utf-8")
            self.assertEqual(run(pc.main, ["--config", str(bad)])[0], 2)
            bad.write_text("[1, 2]", encoding="utf-8")
            self.assertEqual(run(pc.main, ["--config", str(bad)])[0], 2)
        self.assertEqual(run(pc.main, ["--config", "missing.json"])[0], 2)
        self.assertEqual(run(pc.main, ["--dim", "64"])[0], 2)


class PrepareDataTests(unittest.TestCase):
    def test_byte_tokenizer_txt_split_and_inspect(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "stories.txt"
            write_stories(src, 300)
            rc, out, err = run(pd.main, ["--input", str(src), "--out-dir", str(Path(d) / "data"),
                                         "--val-fraction", "0.1", "--json"])
            self.assertEqual(rc, 0, err)
            meta = json.loads(out)
            self.assertEqual(meta["train_docs"] + meta["val_docs"], 300)
            self.assertGreater(meta["val_docs"], 0)
            self.assertEqual((meta["vocab_size"], meta["eot_id"], meta["dtype"]), (257, 256, "uint16"))
            for split in ("train", "val"):
                r = tf.inspect_file(Path(d) / "data" / f"{split}.bin", 257)
                self.assertTrue(r["ok"], r["problems"])
                self.assertEqual(r["num_tokens"], meta[f"{split}_tokens"])
                self.assertEqual(r["eot_count"], meta[f"{split}_docs"])
            self.assertFalse(list((Path(d) / "data").glob("*.tmp")))
            # same seed -> same split
            rc, out2, _ = run(pd.main, ["--input", str(src), "--out-dir", str(Path(d) / "data2"),
                                        "--val-fraction", "0.1", "--json"])
            self.assertEqual(json.loads(out2)["val_tokens"], meta["val_tokens"])

    def test_round_trip_and_separator_across_chunks(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "a.txt"
            src.write_text("héllo wörld<|endoftext|>second story<|endoftext|>  <|endoftext|>third", encoding="utf-8")
            old = pd.READ_CHARS
            pd.READ_CHARS = 5                      # separators straddle read boundaries
            try:
                docs = list(pd.iter_documents(src, "<|endoftext|>", "text"))
            finally:
                pd.READ_CHARS = old
            self.assertEqual(docs, ["héllo wörld", "second story", "third"])
            tok = pd.ByteTokenizer()
            self.assertEqual(tok.decode(tok.encode("héllo") + [tok.eot_id]), "héllo")
            val = Path(d) / "v.txt"
            val.write_text("valid story", encoding="utf-8")
            rc, out, err = run(pd.main, ["--input", str(src), "--val-input", str(val),
                                         "--out-dir", str(Path(d) / "o"), "--json"])
            self.assertEqual(rc, 0, err)
            meta = json.loads(out)
            self.assertEqual((meta["train_docs"], meta["val_docs"]), (3, 1))
            self.assertEqual(meta["val_tokens"], len("valid story") + 1)
            raw = (Path(d) / "o/val.bin").read_bytes()[32:]
            ids = struct.unpack("<" + "H" * (len(raw) // 2), raw)
            self.assertEqual(tok.decode(ids), "valid story")
            self.assertEqual(ids[-1], 256)

    def test_jsonl_and_errors(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "c.jsonl"
            src.write_text("\n".join(json.dumps({"text": f"doc {i}"}) for i in range(50)) + "\n", encoding="utf-8")
            rc, out, _ = run(pd.main, ["--input", str(src), "--out-dir", str(Path(d) / "o"),
                                       "--val-fraction", "0.2", "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)["train_docs"] + json.loads(out)["val_docs"], 50)
            one = Path(d) / "one.txt"
            one.write_text("only one doc", encoding="utf-8")
            rc, out, _ = run(pd.main, ["--input", str(one), "--out-dir", str(Path(d) / "o2")])
            self.assertEqual(rc, 1)                 # val split is empty
            self.assertIn("val split is empty", out)
            bad = Path(d) / "bad.jsonl"
            bad.write_text('{"body": "x"}\n', encoding="utf-8")
            self.assertEqual(run(pd.main, ["--input", str(bad), "--out-dir", str(Path(d) / "o3")])[0], 2)
            self.assertEqual(run(pd.main, ["--input", str(Path(d) / "nope.txt"), "--out-dir", d])[0], 2)
            self.assertEqual(run(pd.main, ["--input", str(src), "--out-dir", d, "--val-fraction", "1.5"])[0], 2)
            self.assertEqual(run(pd.main, ["--input", str(src), "--out-dir", d, "--tokenizer", "hf"])[0], 2)
            self.assertEqual(run(pd.main, [])[0], 2)


class TokenFileTests(unittest.TestCase):
    def test_inspect_detects_problems(self):
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / "good.bin"
            write_raw_token_file(good, [1, 2, 3, 9], vocab=10, eot=9)
            rc, out, _ = run(tf.main, ["inspect", str(good), "--json"])
            self.assertEqual(rc, 0)
            r = json.loads(out)
            self.assertEqual((r["num_tokens"], r["max_token_id"], r["eot_count"]), (4, 9, 1))
            self.assertEqual(run(tf.main, ["inspect", str(good), "--vocab-size", "9"])[0], 1)
            high = Path(d) / "high.bin"
            write_raw_token_file(high, [1, 300], vocab=257)
            rc, out, _ = run(tf.main, ["inspect", str(high)])
            self.assertEqual(rc, 1)
            self.assertIn("max token id 300", out)
            trunc = Path(d) / "trunc.bin"
            write_raw_token_file(trunc, [1, 2, 3], vocab=10, count=5)
            self.assertEqual(run(tf.main, ["inspect", str(trunc)])[0], 1)
            magic = Path(d) / "magic.bin"
            magic.write_bytes(b"NOTATOKF" + good.read_bytes()[8:])
            self.assertEqual(run(tf.main, ["inspect", str(magic)])[0], 1)
            tiny = Path(d) / "tiny.bin"
            tiny.write_bytes(b"abc")
            self.assertEqual(run(tf.main, ["inspect", str(tiny)])[0], 1)
            wide = Path(d) / "wide.bin"
            write_raw_token_file(wide, [70000, 5], vocab=100000, itemsize=4)
            self.assertEqual(run(tf.main, ["inspect", str(wide)])[0], 0)
            self.assertEqual(run(tf.main, ["inspect", str(Path(d) / "missing.bin")])[0], 2)
            self.assertEqual(run(tf.main, ["inspect", str(good), "--vocab-size", "0"])[0], 2)

    def test_plan(self):
        r = tf.plan(train_tokens=1_000_000, val_tokens=10_000, params=1_000_000, batch_size=8, seq_len=128,
                    grad_accum=2, steps=500)
        self.assertEqual(r["tokens_per_step"], 2048)
        self.assertEqual(r["total_tokens"], 1_024_000)
        self.assertAlmostEqual(r["epochs"], 1.024)
        self.assertAlmostEqual(r["tokens_per_param"], 1.024)
        self.assertEqual(r["train_flops_6nd"], 6 * 1_000_000 * 1_024_000)
        self.assertTrue(r["ok"])
        rc, out, _ = run(tf.main, ["plan", "--train-tokens", "2000000", "--params", "30000000", "--batch-size", "64",
                                   "--seq-len", "256", "--steps", "50000", "--json"])
        self.assertEqual(rc, 1)                     # ~410 epochs: memorisation
        self.assertGreater(json.loads(out)["epochs"], 400)
        rc, out, _ = run(tf.main, ["plan", "--train-tokens", "500000000", "--params", "15000000", "--batch-size",
                                   "32", "--seq-len", "256", "--grad-accum", "4", "--steps", "10000",
                                   "--tokens-per-sec", "50000", "--json"])
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(json.loads(out)["hours"], 327_680_000 / 50_000 / 3600)

    def test_plan_with_files(self):
        with tempfile.TemporaryDirectory() as d:
            train, val, other = Path(d) / "t.bin", Path(d) / "v.bin", Path(d) / "o.bin"
            write_raw_token_file(train, list(range(10)) * 100, vocab=10)
            write_raw_token_file(val, [1] * 20, vocab=10)
            write_raw_token_file(other, [1] * 200, vocab=12)
            common = ["--params", "1000", "--batch-size", "2", "--seq-len", "16", "--steps", "10"]
            self.assertEqual(run(tf.main, ["plan", "--train", str(train), "--val", str(val)] + common)[0], 0)
            short = ["--params", "1000", "--batch-size", "2", "--seq-len", "64", "--steps", "1"]
            self.assertEqual(run(tf.main, ["plan", "--train", str(train), "--val", str(val)] + short)[0], 1)
            self.assertEqual(run(tf.main, ["plan", "--train", str(train), "--val", str(other)] + common)[0], 1)
            self.assertEqual(run(tf.main, ["plan", "--train", str(train)] + common[:-2])[0], 2)
            self.assertEqual(run(tf.main, ["plan", "--train", str(train), "--train-tokens", "5"] + common)[0], 2)


@unittest.skipUnless(HAVE_TORCH, "PyTorch is not installed")
class TorchModelTests(unittest.TestCase):
    def test_model_property_suite_passes(self):
        suite_mod = load(TI / "assets/test_model.py", "transformer_impl_test_model")
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(suite_mod.ModelTests)
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertTrue(result.wasSuccessful(), [str(e[1])[-500:] for e in result.failures + result.errors])
        self.assertGreaterEqual(result.testsRun, 13)

    def test_param_count_script_matches_model(self):
        M = load(TI / "assets/model.py", "transformer_impl_model")
        for kw in ({"vocab_size": 97, "dim": 64, "n_layers": 2, "n_heads": 4},
                   {"vocab_size": 300, "dim": 48, "n_layers": 3, "n_heads": 6, "n_kv_heads": 2},
                   {"vocab_size": 50, "dim": 32, "n_layers": 1, "n_heads": 2, "n_kv_heads": 1,
                    "tie_embeddings": False, "ffn_hidden": 70},
                   {"vocab_size": 1000, "dim": 96, "n_layers": 2, "n_heads": 4, "multiple_of": 64}):
            with self.subTest(cfg=kw):
                model = M.Transformer(M.ModelConfig(**kw))
                self.assertEqual(model.num_params(), pc.count(kw)["total"])
                self.assertEqual(model.num_params(), M.expected_num_params(model.cfg))


@unittest.skipUnless(HAVE_TORCH and HAVE_NUMPY, "PyTorch and NumPy are needed for train.py")
class TrainScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules.pop("model", None)              # train.py imports the model.py next to it
        cls.train = load(SG / "assets/train.py", "small_gpt_train")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        write_stories(cls.dir / "stories.txt", 400)
        rc, _, err = run(pd.main, ["--input", str(cls.dir / "stories.txt"), "--out-dir", str(cls.dir / "data"),
                                   "--val-fraction", "0.1"])
        assert rc == 0, err

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def common(self, out: str, max_steps: int):
        return ["--data-dir", str(self.dir / "data"), "--out-dir", str(self.dir / out), "--device", "cpu",
                "--dim", "32", "--n-layers", "2", "--n-heads", "4", "--seq-len", "32", "--batch-size", "8",
                "--grad-accum", "2", "--lr", "3e-3", "--warmup-steps", "5", "--lr-decay-steps", "30",
                "--eval-every", "15", "--eval-batches", "2", "--log-every", "5", "--sample-tokens", "8",
                "--max-steps", str(max_steps)]

    @staticmethod
    def log(path: Path):
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_loss_decreases_checkpoint_and_exact_resume(self):
        rc, out, err = run(self.train.main, self.common("a", 30))
        self.assertEqual(rc, 0, err)
        log_a = self.log(self.dir / "a/train_log.jsonl")
        evals = [r["eval_loss"] for r in log_a if "eval_loss" in r]
        self.assertLess(abs(evals[0] - math.log(257)), 0.1 * math.log(257))   # init loss ~ ln(vocab)
        self.assertLess(evals[-1], evals[0] - 1.0)
        import torch
        ckpt = torch.load(self.dir / "a/ckpt.pt", map_location="cpu", weights_only=True)
        self.assertEqual(ckpt["step"], 30)
        self.assertEqual(set(ckpt), {"model", "optimizer", "scaler", "step", "best_val", "model_config",
                                     "train_args", "rng"})
        self.assertTrue((self.dir / "a/best_model.pt").is_file())
        # interrupted run: 15 steps, then --resume to 30 must reproduce the same losses on CPU
        self.assertEqual(run(self.train.main, self.common("b", 15))[0], 0)
        rc, out, err = run(self.train.main, self.common("b", 30) + ["--resume"])
        self.assertEqual(rc, 0, err)
        self.assertIn("resumed from step 15", out)
        final_a = [r for r in log_a if r.get("step") == 30 and "loss" in r][0]
        final_b = [r for r in self.log(self.dir / "b/train_log.jsonl") if r.get("step") == 30 and "loss" in r][0]
        self.assertAlmostEqual(final_a["loss"], final_b["loss"], places=5)
        self.assertAlmostEqual(final_a["lr"], final_b["lr"], places=12)
        rc, out, _ = run(self.train.main, self.common("a", 30) + ["--sample-only", "--prompt", "Tom"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("Tom"))

    def test_schedule_and_decay_groups(self):
        t = self.train
        self.assertAlmostEqual(t.get_lr(0, 1.0, 0.1, 10, 100), 0.1)
        self.assertAlmostEqual(t.get_lr(9, 1.0, 0.1, 10, 100), 1.0)
        self.assertAlmostEqual(t.get_lr(55, 1.0, 0.1, 10, 100), 0.55)            # cosine midpoint
        self.assertAlmostEqual(t.get_lr(100, 1.0, 0.1, 10, 100), 0.1)
        self.assertAlmostEqual(t.get_lr(500, 1.0, 0.1, 10, 100), 0.1)
        import torch
        model = t.Transformer(t.ModelConfig(vocab_size=50, dim=32, n_layers=2, n_heads=4))
        opt, n_decay, n_no_decay = t.make_optimizer(model, 1e-3, 0.1, (0.9, 0.95), torch.device("cpu"))
        decay_ids = {id(p) for p in opt.param_groups[0]["params"]}
        self.assertNotIn(id(model.tok_emb.weight), decay_ids)                   # embedding / tied head
        self.assertNotIn(id(model.norm.weight), decay_ids)
        self.assertIn(id(model.layers[0].attn.wq.weight), decay_ids)
        self.assertEqual(n_decay, 2 * 7)                                       # 4 attention + 3 MLP per layer
        self.assertEqual(n_no_decay, 1 + 2 * 2 + 1)                            # embedding, norms
        self.assertEqual(sum(p.numel() for g in opt.param_groups for p in g["params"]), model.num_params())

    def test_bad_arguments(self):
        t = self.train
        self.assertEqual(run(t.main, ["--data-dir", str(self.dir / "nope"), "--out-dir", str(self.dir / "x")])[0], 2)
        self.assertEqual(run(t.main, self.common("c", 10) + ["--resume"])[0], 2)          # no checkpoint yet
        self.assertEqual(run(t.main, self.common("c", 10) + ["--dtype", "fp16"])[0], 2)   # fp16 needs CUDA
        self.assertEqual(run(t.main, self.common("c", 10) + ["--seq-len", "100000"])[0], 2)
        self.assertEqual(run(t.main, self.common("c", 10) + ["--n-kv-heads", "3"])[0], 2)
        self.assertEqual(run(t.main, ["--bogus"])[0], 2)


if __name__ == "__main__":
    unittest.main()
