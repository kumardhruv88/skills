"""Tests for scripts in the v0.4 LLM-from-scratch path skills (bpe-tokenizer-training, llm-from-scratch-path)."""

from __future__ import annotations

import importlib.util
import io
import json
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


BPE = REPO / "skills/04-llm-from-scratch/bpe-tokenizer-training"
bpe = load("skills/04-llm-from-scratch/bpe-tokenizer-training/scripts/bpe.py", "bpe_tokenizer")
CORPUS = BPE / "assets/corpus.example.txt"
SAMPLES = BPE / "assets/fertility.example.tsv"
cb = load("skills/04-llm-from-scratch/llm-from-scratch-path/scripts/compute_budget.py", "compute_budget")
GPT2_SHAPE = ["--layers", "12", "--d-model", "768", "--vocab", "50257", "--context", "1024"]

FIXED = [
    "", " ", "   ", "\t\t", "\n", "\r\n", "a", "hello world", "Hello,  world!!  ", "don't you'll WE'RE",
    "naïve café résumé Ångström", "e\u0301 (decomposed accent)", "यह एक हिंदी वाक्य है।", "क्षत्रिय्",
    "مرحبا بالعالم", "这是中文，没有空格。", "日本語のテキスト", "🙂", "👍🏽", "👨‍👩‍👧‍👦 family", "🇮🇳🇺🇸",
    "x" * 300, "1234567890 3.14159", "tabs\tand\nnewlines\n\n\n", "    leading and trailing    ",
    "<|endoftext|>", "mixed: abc १२३ ١٢٣ 一二三 😀\u200b\u00a0end", "_under_score__", "\x00\x01\x7f",
]
ALPHABETS = ["abcdefghij ABC '", "àéîõüñç ", "कखगघ अआइ ािीुे्ं।", "ابتثجحخ ", "的一是不了人我在",
             "🙂👍🏽🚀\u200d🇮 ", " \t\n\r", "0123456789.,!?_-"]


class BpeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = CORPUS.read_text(encoding="utf-8")
        cls.tok = bpe.Tokenizer.train(cls.text, 500, ["<|endoftext|>"])

    def assertRoundTrip(self, tok, s):
        ids = tok.encode(s)
        self.assertEqual(tok.decode(ids), s)
        self.assertEqual(tok.decode_bytes(ids), s.encode("utf-8"))

    def test_round_trip_fixed_strings(self):
        for s in FIXED:
            with self.subTest(s=s):
                self.assertRoundTrip(self.tok, s)
                self.assertRoundTrip(bpe.Tokenizer([]), s)            # no merges: pure bytes

    def test_round_trip_random_strings(self):
        rng = random.Random(1234)
        for _ in range(300):
            alpha = "".join(rng.sample(ALPHABETS, rng.randint(1, 3)))
            s = "".join(rng.choice(alpha) for _ in range(rng.randint(0, 40)))
            with self.subTest(s=s):
                self.assertRoundTrip(self.tok, s)

    def test_split_ids_keep_exact_bytes(self):
        s = "café 👍🏽 नमस्ते"
        ids = self.tok.encode(s)
        for k in range(len(ids) + 1):
            self.assertEqual(self.tok.decode_bytes(ids[:k]) + self.tok.decode_bytes(ids[k:]), s.encode("utf-8"))
        emoji = bpe.Tokenizer([]).encode("🙂")                   # 4 byte tokens
        self.assertEqual(len(emoji), 4)
        self.assertIn("\ufffd", bpe.Tokenizer([]).decode(emoji[:2]))

    def test_lone_surrogate_rejected(self):
        with self.assertRaises(bpe.InputError):
            self.tok.encode("bad \ud800 text")

    def test_pretokenizer_keeps_marks_and_splits_digits(self):
        self.assertEqual(bpe.pretokenize("हिंदी"), ["हिंदी"])
        self.assertEqual(bpe.pretokenize("1234567"), ["123", "456", "7"])
        self.assertEqual(bpe.pretokenize("I'm here  now"), ["I", "'m", " here", " ", " now"])
        self.assertEqual("".join(bpe.pretokenize(self.text)), self.text)

    def test_merges_reduce_tokens_and_are_deterministic(self):
        n_bytes = len(self.text.encode("utf-8"))
        n_tokens = len(self.tok.encode(self.text))
        self.assertLess(n_tokens, n_bytes * 0.5)
        again = bpe.Tokenizer.train(self.text, 500, ["<|endoftext|>"])
        self.assertEqual(again.merges, self.tok.merges)
        self.assertEqual(self.tok.vocab_size, 256 + len(self.tok.merges) + 1)
        self.assertLessEqual(self.tok.vocab_size, 500)

    def test_tie_break_and_min_frequency(self):
        tok = bpe.Tokenizer.train("ab cd", 300, min_frequency=1)
        self.assertEqual(tok.merges[0], (32, 99))                 # all pairs count 1: smallest ids first
        self.assertEqual(bpe.Tokenizer.train("ab cd", 300).merges, [])   # default min frequency 2
        tok = bpe.Tokenizer.train("aaaa aaaa aaaa", 258, min_frequency=1)
        self.assertEqual(tok.merges, [(97, 97), (256, 256)])
        self.assertEqual(tok.encode("aaaa"), [257])

    def test_special_tokens(self):
        s = "end<|endoftext|>start"
        self.assertNotIn(self.tok.special_ids["<|endoftext|>"], self.tok.encode(s))     # default: plain text
        ids = self.tok.encode(s, allow_special=True)
        self.assertIn(self.tok.special_ids["<|endoftext|>"], ids)
        self.assertEqual(self.tok.decode(ids), s)
        for a, b in self.tok.merges:                               # never merged into the byte vocabulary
            self.assertNotIn(b"<|endoftext|>", self.tok.vocab[a] + self.tok.vocab[b])
        with self.assertRaises(bpe.InputError):
            bpe.Tokenizer([], ["dup", "dup"])
        with self.assertRaises(bpe.InputError):
            self.tok.decode([self.tok.vocab_size])

    def test_save_load_equality_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tok.json"
            self.tok.save(path)
            self.assertNotIn(b"\r\n", path.read_bytes())
            loaded = bpe.Tokenizer.load(path)
            self.assertEqual(loaded.to_dict(), self.tok.to_dict())
            for s in FIXED:
                self.assertEqual(loaded.encode(s), self.tok.encode(s))
            data = self.tok.to_dict()
            for bad in ({**data, "pattern": "(a+)+$"}, {**data, "merges": [[256, 97]]},
                        {**data, "merges": [[97, 98], [97, 98]]}, {**data, "merges": [[97, True]]},
                        {**data, "format": "other"}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(bpe.InputError):
                    bpe.Tokenizer.load(path)

    def test_fertility_exact_numbers(self):
        rows = [("en", "ab cd"), ("hi", "नमस्ते")]
        res = bpe.fertility(bpe.Tokenizer([]), rows)               # byte tokens: tokens == UTF-8 bytes
        en, hi = res["languages"]["en"], res["languages"]["hi"]
        self.assertEqual((en["tokens"], en["words"], en["chars"]), (5, 2, 4))
        self.assertEqual((hi["tokens"], hi["words"], hi["chars"]), (18, 1, 6))
        self.assertAlmostEqual(en["tokens_per_word"], 2.5)
        self.assertAlmostEqual(hi["tokens_per_char"], 3.0)
        self.assertAlmostEqual(hi["ratio"], 3.6)
        self.assertEqual((res["best_language"], res["flagged"]), ("en", ["hi"]))
        with self.assertRaises(bpe.InputError):                     # parity needs parallel rows
            bpe.fertility(bpe.Tokenizer([]), rows + [("en", "x")])
        res = bpe.fertility(bpe.Tokenizer([]), rows + [("en", "x")], metric="tokens-per-word")
        self.assertAlmostEqual(res["languages"]["en"]["tokens_per_word"], 2.0)

    def test_cli_train_encode_decode_fertility(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "tok.json")
            rc, o, e = run(bpe.main, ["train", str(CORPUS), "--vocab-size", "500", "--out", out,
                                      "--special", "<|endoftext|>", "--json"])
            self.assertEqual(rc, 0, e)
            self.assertEqual(json.loads(o)["vocab_size"], 500)
            rc, o, _ = run(bpe.main, ["encode", "--tokenizer", out, "--text", "héllo 🙂", "--json"])
            self.assertEqual(rc, 0)
            ids = json.loads(o)["ids"]
            rc, o, _ = run(bpe.main, ["decode", "--tokenizer", out, "--ids", " ".join(map(str, ids)), "--json"])
            self.assertEqual((rc, json.loads(o)["text"]), (0, "héllo 🙂"))
            rc, o, _ = run(bpe.main, ["decode", "--tokenizer", out, "--ids", "240 159", "--json"])
            self.assertEqual((rc, json.loads(o)["valid_utf8"]), (1, False))
            rc, o, _ = run(bpe.main, ["fertility", "--tokenizer", out, str(SAMPLES), "--json"])
            res = json.loads(o)
            self.assertEqual(rc, 1)
            self.assertEqual(res["best_language"], "en")
            self.assertIn("hi", res["flagged"])
            self.assertTrue(res["languages"]["zh"]["words_unreliable"])
            rc, _, _ = run(bpe.main, ["fertility", "--tokenizer", out, str(SAMPLES), "--threshold", "100"])
            self.assertEqual(rc, 0)

    def test_cli_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.txt"
            bad.write_bytes(b"ok \xff\xfe broken")
            out = str(Path(d) / "t.json")
            self.assertEqual(run(bpe.main, ["train", str(bad), "--vocab-size", "300", "--out", out])[0], 2)
            self.assertEqual(run(bpe.main, ["train", str(CORPUS), "--vocab-size", "100", "--out", out])[0], 2)
            self.assertEqual(run(bpe.main, ["train", str(CORPUS), "--vocab-size", "300", "--out", out,
                                            "--max-bytes", "10"])[0], 2)
            self.assertEqual(run(bpe.main, ["train", str(CORPUS)])[0], 2)
            self.assertEqual(run(bpe.main, ["train", str(CORPUS), "--vocab-size", "300", "--out", out])[0], 0)
            samples = Path(d) / "s.tsv"
            for content in ("en hello\n", "e n\thello\n", "en\t \n", "lang\ttext\n"):
                samples.write_text(content, encoding="utf-8")
                self.assertEqual(run(bpe.main, ["fertility", "--tokenizer", out, str(samples)])[0], 2, content)
            jl = Path(d) / "s.jsonl"
            jl.write_text('{"lang": "en", "text": "hi"}\n{"lang": "fr"}\n', encoding="utf-8")
            self.assertEqual(run(bpe.main, ["fertility", "--tokenizer", out, str(jl)])[0], 2)
            self.assertEqual(run(bpe.main, ["decode", "--tokenizer", out, "--ids", "1 x"])[0], 2)
            self.assertEqual(run(bpe.main, ["decode", "--tokenizer", out, "--ids", "999999"])[0], 2)
            self.assertEqual(run(bpe.main, ["fertility", "--tokenizer", out, str(SAMPLES),
                                            "--threshold", "nan"])[0], 2)


class ComputeBudgetTests(unittest.TestCase):
    def budget(self, *argv):
        rc, out, err = run(cb.main, list(argv) + ["--json"])
        self.assertIn(rc, (0, 1), err)
        return rc, json.loads(out)

    def test_gpt2_small_exact_params(self):
        p = cb.gpt_params(12, 768, 50257, 1024)
        self.assertEqual(p["total"], 124_439_808)
        self.assertEqual(p["token_embedding"] + p["position_embedding"], 50257 * 768 + 1024 * 768)
        self.assertEqual(p["non_embedding"], 85_056_000)
        self.assertEqual(cb.gpt_params(12, 768, 50257, 1024, tied=False)["total"], 124_439_808 + 50257 * 768)
        self.assertEqual(cb.gpt_params(12, 768, 50257, 1024, learned_pos=False)["total"], 124_439_808 - 1024 * 768)
        self.assertEqual(cb.gpt_params(24, 1024, 50257, 1024)["total"], 354_823_168)   # GPT-2 medium
        # matches the repo's VRAM estimator on the same config
        ve = load("skills/06-gpu-distributed/vram-estimation/scripts/vram_estimate.py", "vram_estimate_v04")
        cfg = json.loads((REPO / "skills/06-gpu-distributed/vram-estimation/assets/gpt2-small.config.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(ve.arch_from_config(cfg, None).total_params(), p["total"])

    def test_flops_chinchilla_and_hours(self):
        _, r = self.budget(*GPT2_SHAPE, "--gpu-tflops", "65", "--mfu", "0.3")
        n = 124_439_808
        self.assertEqual(r["params"], n)
        self.assertAlmostEqual(r["chinchilla_tokens"], 20 * n)
        self.assertEqual(r["tokens_source"], "chinchilla")
        self.assertAlmostEqual(r["flops_simple_6ND"], 6 * n * 20 * n, delta=1e6)
        per_token = 6 * (n - 1024 * 768) + 12 * 12 * 768 * 1024
        self.assertAlmostEqual(r["flops_per_token"], per_token)
        self.assertAlmostEqual(r["flops_detailed"] / (per_token * 20 * n), 1.0, places=12)
        self.assertAlmostEqual(r["hours"], per_token * 20 * n / (65e12 * 0.3) / 3600, places=6)
        _, r = self.budget("--params", "1B", "--tokens", "20B", "--gpu-tflops", "100", "--mfu", "0.5",
                           "--num-gpus", "4")
        self.assertAlmostEqual(r["flops_simple_6ND"], 1.2e20, delta=1e6)
        self.assertAlmostEqual(r["hours"], 1.2e20 / (4 * 100e12 * 0.5) / 3600, places=6)
        self.assertAlmostEqual(r["tokens_per_param"], 20.0)

    def test_measured_throughput_and_budget(self):
        _, r = self.budget("--params", "10M", "--tokens", "360M", "--gpu-tflops", "60",
                           "--measured-tokens-per-sec", "100000")
        self.assertAlmostEqual(r["hours_at_measured"], 1.0)
        self.assertAlmostEqual(r["measured_mfu"], 100000 * 6 * 10e6 / 60e12)
        rc, r = self.budget("--params", "10M", "--tokens", "360M", "--measured-tokens-per-sec", "100000",
                            "--budget-hours", "0.5")
        self.assertEqual((rc, r["within_budget"]), (1, False))
        self.assertAlmostEqual(r["tokens_within_budget"], 180e6)
        rc, r = self.budget("--params", "10M", "--tokens", "360M", "--measured-tokens-per-sec", "100000",
                            "--budget-hours", "2")
        self.assertEqual((rc, r["within_budget"]), (0, True))
        rc, out, _ = run(cb.main, GPT2_SHAPE)
        self.assertEqual(rc, 0)
        self.assertIn("124,439,808", out)

    def test_parse_count_and_errors(self):
        self.assertEqual(cb.parse_count("124M", "x"), 124e6)
        self.assertEqual(cb.parse_count("2.5b", "x"), 2.5e9)
        self.assertEqual(cb.parse_count("3e9", "x"), 3e9)
        for bad_argv in (["--params", "abc"], ["--params", "-5M"], ["--params", "0"], [],
                         ["--params", "1M", "--layers", "2"], ["--layers", "2", "--d-model", "64"],
                         ["--params", "1M", "--mfu", "0"], ["--params", "1M", "--mfu", "1.5"],
                         ["--params", "1M", "--gpu-tflops", "nan"], ["--params", "1M", "--num-gpus", "0"],
                         ["--params", "1M", "--rope"], ["--params", "1e14"], ["--params", "1M", "--tokens", "1e17"],
                         ["--params", "1M", "--budget-hours", "-1"], ["--bogus"]):
            with self.subTest(argv=bad_argv):
                self.assertEqual(run(cb.main, bad_argv)[0], 2)


if __name__ == "__main__":
    unittest.main()
