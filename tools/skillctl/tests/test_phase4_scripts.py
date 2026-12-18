"""Tests for scripts in the v0.4 training/GPU/serving skills."""

from __future__ import annotations

import importlib.util
import io
import json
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


VR = REPO / "skills/06-gpu-distributed/vram-estimation"
ve = load("skills/06-gpu-distributed/vram-estimation/scripts/vram_estimate.py", "vram_estimate")
LLAMA = str(VR / "assets/llama-8b-style.config.json")
GPT2 = str(VR / "assets/gpt2-small.config.json")
GIB = 1024 ** 3
sc = load("skills/03-deep-learning/training-sanity-checks/scripts/sanity_checks.py", "sanity_checks")
SFT = REPO / "skills/05-llm-post-training/sft-dataset-curation"
sa = load("skills/05-llm-post-training/sft-dataset-curation/scripts/sft_audit.py", "sft_audit")
LD = REPO / "skills/03-deep-learning/loss-divergence-triage"
lt = load("skills/03-deep-learning/loss-divergence-triage/scripts/loss_triage.py", "loss_triage")
OOM = REPO / "skills/03-deep-learning/gpu-oom-triage"
ot = load("skills/03-deep-learning/gpu-oom-triage/scripts/oom_triage.py", "oom_triage")


def est(*argv):
    rc, out, err = run(ve.main, list(argv) + ["--json"])
    assert rc in (0, 1), err
    return rc, json.loads(out)


class VramEstimateTests(unittest.TestCase):
    def test_exact_parameter_counts(self):
        llama = ve.arch_from_config(json.loads(Path(LLAMA).read_text(encoding="utf-8")), None)
        self.assertEqual(llama.total_params(), 8_030_261_248)          # Llama 3.1 8B
        gpt2 = ve.arch_from_config(json.loads(Path(GPT2).read_text(encoding="utf-8")), None)
        self.assertEqual(gpt2.total_params(), 124_439_808)              # GPT-2 small (tied head)
        self.assertTrue(llama.gated)
        self.assertFalse(gpt2.gated)

    def test_full_finetune_is_16_bytes_per_param(self):
        _, r = est("--params-b", "1", "--mode", "full", "--overhead-gib", "0", "--margin", "0")
        p = r["per_gpu_gib"]
        self.assertAlmostEqual((p["weights"] + p["gradients"] + p["optimizer"]) * GIB / 1e9, 16.0, places=6)
        _, r = est("--params-b", "1", "--mode", "full", "--optimizer", "adamw-8bit",
                   "--overhead-gib", "0", "--margin", "0")
        self.assertAlmostEqual(r["total_gib"] * GIB / 1e9, 10.0, places=6)   # 2 + 2 + 4 + 2

    def test_kv_cache_per_token(self):
        _, r = est("--config", LLAMA, "--mode", "inference", "--seq-len", "1", "--batch-size", "1")
        self.assertAlmostEqual(r["per_gpu_gib"]["kv_cache"] * GIB, 128 * 1024)
        _, r8 = est("--config", LLAMA, "--mode", "inference", "--seq-len", "1", "--kv-dtype", "fp8")
        self.assertAlmostEqual(r8["per_gpu_gib"]["kv_cache"] * GIB, 64 * 1024)

    def test_qlora_keeps_embeddings_16bit_and_counts_lora(self):
        _, r = est("--config", LLAMA, "--mode", "qlora", "--lora-rank", "16")
        self.assertEqual(r["trainable_params"], 41_943_040)
        arch = ve.arch_from_config(json.loads(Path(LLAMA).read_text(encoding="utf-8")), None)
        expected = arch.linear_params() * 4.127 / 8 + arch.other_params() * 2
        self.assertAlmostEqual(r["per_gpu_gib"]["weights"] * GIB, expected, delta=1)
        _, ra = est("--config", LLAMA, "--mode", "qlora", "--lora-rank", "16", "--lora-targets", "attention")
        self.assertEqual(ra["trainable_params"], 13_631_488)

    def test_checkpointing_and_flash_reduce_activations(self):
        base = ["--config", LLAMA, "--mode", "lora", "--seq-len", "4096"]
        _, plain = est(*base)
        _, ckpt = est(*base, "--gradient-checkpointing")
        _, both = est(*base, "--gradient-checkpointing", "--flash-attention")
        self.assertGreater(plain["per_gpu_gib"]["activations"], ckpt["per_gpu_gib"]["activations"])
        self.assertGreater(ckpt["per_gpu_gib"]["activations"], both["per_gpu_gib"]["activations"])

    def test_zero_stages_shard_progressively(self):
        base = ["--params-b", "7", "--mode", "full", "--num-gpus", "8"]
        totals = [est(*base, "--zero-stage", str(s))[1]["total_gib"] for s in (1, 2, 3)]
        single = est("--params-b", "7", "--mode", "full")[1]["total_gib"]
        self.assertGreater(single, totals[0])
        self.assertGreater(totals[0], totals[1])
        self.assertGreater(totals[1], totals[2])

    def test_fit_exit_codes_and_suggestions(self):
        rc, r = est("--config", LLAMA, "--mode", "full", "--gpu-gib", "79")
        self.assertEqual(rc, 1)
        self.assertFalse(r["fits"])
        self.assertTrue(r["suggestions"])
        rc, r = est("--config", LLAMA, "--mode", "qlora", "--gradient-checkpointing", "--flash-attention",
                    "--gpu-gib", "15")
        self.assertEqual(rc, 0)
        self.assertTrue(r["fits"])

    def test_moe_counts_all_experts(self):
        cfg = {"model_type": "mixtral", "hidden_size": 64, "intermediate_size": 128, "num_attention_heads": 4,
               "num_hidden_layers": 2, "num_key_value_heads": 2, "vocab_size": 100, "num_local_experts": 4}
        moe = ve.arch_from_config(cfg, None)
        dense = ve.arch_from_config({k: v for k, v in cfg.items() if k != "num_local_experts"}, None)
        self.assertEqual(moe.mlp_linear(), 4 * dense.mlp_linear() + 64 * 4)

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "c.json"
            for cfg in ({"hidden_size": 64}, {"hidden_size": True, "num_attention_heads": 4},
                        {"hidden_size": 64, "num_attention_heads": 4, "num_hidden_layers": 2,
                         "num_key_value_heads": 3, "intermediate_size": 8, "vocab_size": 10}, [1, 2]):
                bad.write_text(json.dumps(cfg), encoding="utf-8")
                with self.subTest(cfg=cfg):
                    self.assertEqual(run(ve.main, ["--config", str(bad), "--mode", "inference"])[0], 2)
            bad.write_text("{not json", encoding="utf-8")
            self.assertEqual(run(ve.main, ["--config", str(bad), "--mode", "inference"])[0], 2)
        for argv in (["--params-b", "0", "--mode", "inference"], ["--params-b", "nan", "--mode", "inference"],
                     ["--params-b", "1", "--mode", "lora"], ["--params-b", "1", "--mode", "full", "--zero-stage", "3"],
                     ["--params-b", "1", "--mode", "inference", "--seq-len", "0"],
                     ["--params-b", "1", "--mode", "inference", "--gpu-gib", "-1"],
                     ["--config", LLAMA, "--params-b", "1", "--mode", "inference"], ["--mode", "inference"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(ve.main, argv)[0], 2)


class OomTriageTests(unittest.TestCase):
    def cause(self, name):
        rc, out, _ = run(ot.main, ["error", str(OOM / "assets" / name), "--json"])
        self.assertEqual(rc, 0, out)
        return json.loads(out)

    def test_example_errors(self):
        self.assertIn("fragmentation", self.cause("oom-fragmentation.log")["cause"])
        other = self.cause("oom-other-process.log")
        self.assertIn("other processes", other["cause"])
        self.assertEqual(set(other["numbers_gib"]["processes_gib"]), {"4121", "5530"})
        self.assertIn("does not fit", self.cause("oom-does-not-fit.log")["cause"])

    def test_giant_allocation_and_legacy_message(self):
        d = ot.diagnose_error("CUDA out of memory. Tried to allocate 7.81 GiB. GPU 0 has a total capacity of "
                              "15.77 GiB of which 6.00 GiB is free. Of the allocated memory 9.10 GiB is allocated "
                              "by PyTorch, and 120.00 MiB is reserved by PyTorch but unallocated.")
        self.assertIn("one very large allocation", d.cause)
        legacy = ot.diagnose_error("RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB (GPU 0; 15.78 GiB "
                                   "total capacity; 9.00 GiB already allocated; 1.50 GiB free; 12.00 GiB reserved "
                                   "in total by PyTorch)")
        self.assertIn("fragmentation", legacy.cause)
        self.assertAlmostEqual(legacy.numbers_gib["legacy_reserved"], 12.0)

    def test_host_shm_mps_and_none(self):
        self.assertEqual(ot.diagnose_error("Last State: Terminated  Reason: OOMKilled  Exit Code: 137").memory, "host")
        self.assertIn("DataLoader", ot.diagnose_error(
            "RuntimeError: DataLoader worker (pid 99) is killed by signal: Killed.").cause)
        self.assertEqual(ot.diagnose_error("RuntimeError: MPS backend out of memory (MPS allocated: 17 GB)").memory, "mps")
        self.assertIsNone(ot.diagnose_error("loss is nan at step 10"))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.log"
            f.write_text("all good", encoding="utf-8")
            self.assertEqual(run(ot.main, ["error", str(f)])[0], 1)

    def test_trend_examples(self):
        rc, out, _ = run(ot.main, ["trend", str(OOM / "assets/memory-leak.jsonl"), "--json"])
        self.assertEqual(rc, 1)
        leak = json.loads(out)
        self.assertEqual(leak["verdict"], "leak")
        self.assertAlmostEqual(leak["slope_gib_per_1k_steps"], 0.4, delta=0.02)
        rc, out, _ = run(ot.main, ["trend", str(OOM / "assets/memory-spikes.jsonl"), "--json"])
        self.assertEqual(rc, 0)
        spikes = json.loads(out)
        self.assertEqual(spikes["verdict"], "spikes")
        self.assertGreater(spikes["seq_len_r2"], 0.9)

    def test_trend_stable_bytes_and_order(self):
        lines = [json.dumps({"step": s, "allocated_bytes": int(10 * GIB + (s % 3) * 1e6)}) for s in range(20, 0, -1)]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "m.jsonl"
            f.write_text("\n".join(lines), encoding="utf-8")
            rc, out, _ = run(ot.main, ["trend", str(f), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["verdict"], "stable")

    def test_trend_input_errors(self):
        bad_sets = [
            ["{\"step\": 1}"] * 10,
            [json.dumps({"step": True, "allocated_gib": 1})] * 10,
            [json.dumps({"step": 1, "allocated_gib": -1})] * 10,
            [json.dumps({"step": 1, "allocated_gib": float("inf")}).replace("Infinity", "1e999")] * 10,
            [json.dumps({"step": i, "allocated_gib": 1}) for i in range(3)],
            ["not json"],
        ]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "m.jsonl"
            for lines in bad_sets:
                f.write_text("\n".join(lines), encoding="utf-8")
                with self.subTest(lines=lines[:1]):
                    self.assertEqual(run(ot.main, ["trend", str(f)])[0], 2)
        self.assertEqual(run(ot.main, ["trend", str(OOM / "missing.jsonl")])[0], 2)
        self.assertEqual(run(ot.main, [])[0], 2)

    def test_regex_time_bounded(self):
        import time
        hostile = "CUDA out of memory. " + "Tried to allocate 1" * 20000 + " Process 1 has " * 20000
        start = time.perf_counter()
        ot.diagnose_error(hostile)
        self.assertLess(time.perf_counter() - start, 5.0)


class LossTriageTests(unittest.TestCase):
    def kinds(self, name, *extra):
        rc, out, err = run(lt.main, [str(LD / "assets" / name), "--json", *extra])
        self.assertIn(rc, (0, 1), err)
        data = json.loads(out)
        return rc, [f["kind"] for f in data["findings"]], data

    def write(self, points):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        f = d / "log.jsonl"
        f.write_text("\n".join(json.dumps(x) for x in points), encoding="utf-8")
        return str(f)

    def test_healthy_run_only_warns_on_recovered_spike(self):
        rc, kinds, data = self.kinds("healthy.jsonl")
        self.assertEqual(rc, 0)
        self.assertEqual(kinds, ["spike"])
        self.assertEqual(data["findings"][0]["step"], 900)

    def test_nan_run(self):
        rc, kinds, data = self.kinds("nan-run.jsonl")
        self.assertEqual(rc, 1)
        self.assertEqual(kinds[0], "nonfinite")
        self.assertEqual(data["findings"][0]["step"], 1240)
        self.assertIn("explosion", data["findings"][0]["detail"])

    def test_trainer_state_divergence(self):
        rc, kinds, data = self.kinds("trainer_state.diverging.json")
        self.assertEqual(rc, 1)
        self.assertEqual(kinds, ["divergence"])
        self.assertEqual(data["findings"][0]["step"], 300)
        self.assertIn("learning-rate peak", data["findings"][0]["detail"])
        self.assertEqual(data["summary"]["points"], 80)          # eval rows and the summary row excluded

    def test_uniform_guess_and_plateau(self):
        import math
        pts = [{"step": s, "loss": math.log(50000) + (0.01 if s % 20 else -0.01)} for s in range(0, 600, 10)]
        rc, out, _ = run(lt.main, [self.write(pts), "--vocab-size", "50000", "--json"])
        kinds = [f["kind"] for f in json.loads(out)["findings"]]
        self.assertEqual(rc, 1)
        self.assertIn("uniform-guess", kinds)
        self.assertIn("plateau", kinds)

    def test_overfitting(self):
        pts = [{"step": s, "loss": 3.0 - s / 1000} for s in range(0, 1000, 10)]
        pts += [{"step": s, "eval_loss": e} for s, e in ((200, 2.9), (400, 2.7), (600, 2.8), (800, 3.0), (990, 3.2))]
        rc, out, _ = run(lt.main, [self.write(pts), "--json"])
        self.assertEqual(rc, 0)
        f = [x for x in json.loads(out)["findings"] if x["kind"] == "overfitting"]
        self.assertEqual(f[0]["step"], 400)

    def test_string_and_json_nan_tokens(self):
        pts = "\n".join(['{"step": %d, "loss": %s}' % (s, "2.0") for s in range(10)] + ['{"step": 10, "loss": NaN}'])
        f = self.write([])
        Path(f).write_text(pts, encoding="utf-8")
        rc, out, _ = run(lt.main, [f, "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["findings"][0]["step"], 10)

    def test_input_errors(self):
        for pts in ([{"step": 1, "loss": 1.0}] * 3, [{"step": True, "loss": 1.0}] * 6,
                    [{"step": 1, "loss": "abc"}] * 6, [{"step": -1, "loss": 1.0}] * 6, [[1, 2]]):
            with self.subTest(pts=pts[:1]):
                self.assertEqual(run(lt.main, [self.write(pts)])[0], 2)
        good = self.write([{"step": s, "loss": 1.0} for s in range(10)])
        for extra in (["--window", "2"], ["--spike-z", "0"], ["--vocab-size", "1"]):
            self.assertEqual(run(lt.main, [good, *extra])[0], 2)
        self.assertEqual(run(lt.main, [str(LD / "missing.jsonl")])[0], 2)


class SanityCheckTests(unittest.TestCase):
    def test_init_loss(self):
        import math
        self.assertTrue(sc.check_init_loss(math.log(10) + 0.1, 10).ok)
        high = sc.check_init_loss(25.0, 10)
        self.assertFalse(high.ok)
        self.assertIn("logits", high.hints[0])
        low = sc.check_init_loss(0.4, 32000)
        self.assertFalse(low.ok)
        self.assertIn("shifted", low.hints[0])
        self.assertFalse(sc.check_init_loss(float("nan"), 10).ok)

    def test_overfit_patterns(self):
        good = [2.3 * 0.97 ** i for i in range(200)]
        self.assertTrue(sc.check_overfit(good).ok)
        flat = [2.31 - i * 1e-4 for i in range(300)]
        r = sc.check_overfit(flat)
        self.assertFalse(r.ok)
        self.assertIn("frozen", r.hints[0])
        rebound = [2.3 * 0.9 ** i for i in range(60)] + [0.01 + i * 0.05 for i in range(40)]
        self.assertIn("too high", sc.check_overfit(rebound).hints[0])
        self.assertFalse(sc.check_overfit([1.0] * 5).ok)
        self.assertIn("non-finite", sc.check_overfit([1.0] * 10 + [float("inf")]).detail)

    def test_grads(self):
        ok = sc.check_grads({"a.weight": 0.1, "b.weight": 0.2, "b.bias": 0.05})
        self.assertTrue(ok.ok)
        bad = sc.check_grads({"a": 0.1, "b": 0.2, "head": None, "dead": 0.0, "nan": float("nan"), "huge": 1e6})
        self.assertFalse(bad.ok)
        for word in ("without a gradient", "all-zero", "NaN/Inf", "median"):
            self.assertIn(word, bad.detail)
        self.assertFalse(sc.check_grads({}).ok)

    def test_cli(self):
        self.assertEqual(run(sc.main, ["init-loss", "--loss", "10.9", "--classes", "50257"])[0], 0)
        self.assertEqual(run(sc.main, ["init-loss", "--loss", "1.0", "--classes", "50257"])[0], 1)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "l.json"
            f.write_text(json.dumps([2.3 * 0.95 ** i for i in range(150)]), encoding="utf-8")
            rc, out, _ = run(sc.main, ["overfit", "--losses", str(f), "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out)["ok"])
            g = Path(d) / "g.json"
            g.write_text(json.dumps({"w": 0.1, "head": None}), encoding="utf-8")
            self.assertEqual(run(sc.main, ["grads", "--grads", str(g)])[0], 1)
            for bad in ('{"a": 1}', '[1, true]', 'nope'):
                f.write_text(bad, encoding="utf-8")
                self.assertEqual(run(sc.main, ["overfit", "--losses", str(f)])[0], 2)
            g.write_text('{"w": "x"}', encoding="utf-8")
            self.assertEqual(run(sc.main, ["grads", "--grads", str(g)])[0], 2)
        self.assertEqual(run(sc.main, ["init-loss", "--loss", "1", "--classes", "1"])[0], 2)
        self.assertEqual(run(sc.main, [])[0], 2)

    def test_torch_harness(self):
        try:
            import torch
        except ImportError:
            self.skipTest("PyTorch not installed")
        torch.manual_seed(0)
        model = torch.nn.Sequential(torch.nn.Linear(8, 32), torch.nn.ReLU(), torch.nn.Linear(32, 5))
        x, y = torch.randn(8, 8), torch.randint(0, 5, (8,))
        loss_fn = lambda m, i, l: torch.nn.functional.cross_entropy(m(i), l)
        checks = sc.run_torch_checks(model, (x, y), loss_fn, lambda p: torch.optim.Adam(p, lr=1e-2),
                                     num_classes=5, overfit_steps=300)
        self.assertTrue(all(c.ok for c in checks), [(c.name, c.detail) for c in checks])
        class WithUnusedHead(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.body = torch.nn.Sequential(torch.nn.Linear(8, 32), torch.nn.ReLU(), torch.nn.Linear(32, 5))
                self.unused = torch.nn.Linear(3, 3)          # never called in forward

            def forward(self, inp):
                return self.body(inp)

        bad = {c.name: c for c in sc.run_torch_checks(WithUnusedHead(), (x, y), loss_fn,
                                                      lambda p: torch.optim.Adam(p, lr=1e-2), num_classes=5)}
        self.assertFalse(bad["gradient-flow"].ok)
        self.assertIn("unused", bad["gradient-flow"].detail)


class SftAuditTests(unittest.TestCase):
    def audit(self, rows, *extra, eval_rows=None):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        f = d / "train.jsonl"
        f.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8")
        argv = [str(f), "--json", *extra]
        if eval_rows is not None:
            e = d / "eval.jsonl"
            e.write_text("\n".join(json.dumps(r) for r in eval_rows), encoding="utf-8")
            argv += ["--eval", str(e)]
        rc, out, err = run(sa.main, argv)
        return rc, (json.loads(out) if out else None), err

    @staticmethod
    def chat(u, a, system=None):
        msgs = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": u}, {"role": "assistant", "content": a}]
        return {"messages": msgs}

    def test_example_assets(self):
        rc, out, _ = run(sa.main, [str(SFT / "assets/train.example.jsonl"), "--eval",
                                   str(SFT / "assets/eval.example.jsonl"), "--json"])
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertEqual(data["summary"]["examples"], 19)
        self.assertEqual(data["summary"]["eval_leaks"], 1)
        self.assertEqual(data["summary"]["exact_duplicates"], 1)
        self.assertEqual(data["summary"]["near_duplicate_pairs"], 1)
        kinds = set(data["summary"]["warnings_by_kind"])
        for k in ("boilerplate", "pii", "secret", "template-tokens", "script-mismatch", "near-duplicate"):
            self.assertIn(k, kinds)
        self.assertEqual(len(data["errors"]), 5)
        self.assertNotIn("FAKEFAKE", out)
        self.assertNotIn("4111", out)

    def test_clean_formats_pass(self):
        rows = [self.chat(f"Question number {i} about topic {i * 7}?", f"Answer {i}: distinct content {i * 13}.")
                for i in range(20)]
        rc, out, _ = self.audit(rows, "--strict")
        self.assertEqual(rc, 0, out)
        rc, out, _ = self.audit([{"prompt": "Hi there", "completion": "Hello."},
                                 {"prompt": "Bye now", "completion": "Goodbye."}])
        self.assertEqual((rc, out["summary"]["format"]), (0, "prompt-completion"))
        rc, out, _ = self.audit([{"instruction": "Add", "input": "2 and 2", "output": "4"}])
        self.assertEqual((rc, out["summary"]["format"]), (0, "alpaca"))

    def test_content_parts_and_structure_errors(self):
        parts = {"messages": [{"role": "user", "content": [{"type": "text", "text": "Hi"}]},
                              {"role": "assistant", "content": [{"type": "text", "text": "Hello"}]}]}
        self.assertEqual(self.audit([parts])[0], 0)
        bad = [{"messages": [{"role": "robot", "content": "x"}]},
               {"messages": []},
               {"messages": [{"role": "user", "content": 5}, {"role": "assistant", "content": "x"}]},
               {"messages": "nope"},
               {"foo": 1},
               "[1, 2]",
               "not json"]
        for row in bad:
            with self.subTest(row=row):
                rc, out, _ = self.audit([self.chat("a", "b"), row])
                self.assertEqual(rc, 1)
                self.assertTrue(out["errors"])
        rc, out, _ = self.audit([self.chat("a", "b"), {"prompt": "p", "completion": "c"}])
        self.assertIn("differs", out["errors"][0]["message"])

    def test_leakage_normalises_text(self):
        rc, out, _ = self.audit([self.chat("What is  the capital of FRANCE?", "Paris.")],
                                eval_rows=[{"prompt": "what is the capital of france", "completion": "Paris"}])
        self.assertEqual(rc, 1)
        self.assertEqual(out["summary"]["eval_leaks"], 1)

    def test_safe_example_domains_and_luhn(self):
        rc, out, _ = self.audit([self.chat("Email me", "Write to someone@example.com or ops@demo.test; "
                                                       "order 4111 1111 1111 1112.")], "--strict")
        self.assertEqual(rc, 0, out)

    def test_near_duplicate_recall_and_precision(self):
        base = " ".join(f"word{i}" for i in range(120))       # 118 shingles: one edit changes 3 (J ~ 0.95)
        rows = [self.chat("Describe the scene", base), self.chat("Describe the scene", base.replace("word60 ", "changed ")),
                self.chat("Describe the scene", "an entirely different answer about databases indexes and "
                                                "query planners with no overlap in wording at all here")]
        rc, out, _ = self.audit(rows)
        self.assertEqual(out["summary"]["near_duplicate_pairs"], 1)
        rc, out, _ = self.audit(rows, "--near-threshold", "1.0")
        self.assertEqual(out["summary"]["near_duplicate_pairs"], 0)

    def test_max_chars_and_one_system_prompt(self):
        rows = [self.chat(f"Q{i} {i * 31}", f"A{i} {i * 17}", system="You are helpful.") for i in range(60)]
        rows.append(self.chat("long", "x" * 500))
        rc, out, _ = self.audit(rows, "--max-chars", "200")
        kinds = out["summary"]["warnings_by_kind"]
        self.assertEqual(kinds.get("too-long"), 1)
        self.assertNotIn("one-system-prompt", kinds)     # the 61st row has no system prompt
        rc, out, _ = self.audit(rows[:60])
        self.assertIn("one-system-prompt", out["summary"]["warnings_by_kind"])

    def test_usage_errors(self):
        for extra in (["--near-threshold", "0.2"], ["--max-chars", "0"], ["--show", "-1"]):
            self.assertEqual(self.audit([self.chat("a", "b")], *extra)[0], 2)
        self.assertEqual(self.audit([""])[0], 2)                          # empty file
        self.assertEqual(run(sa.main, [str(SFT / "missing.jsonl")])[0], 2)


if __name__ == "__main__":
    unittest.main()
