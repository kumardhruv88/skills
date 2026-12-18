"""Tests for the v0.4 free-GPU and LoRA/QLoRA fine-tuning skill scripts."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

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


FGP = REPO / "skills/06-gpu-distributed/free-gpu-platforms"
cg = load("skills/06-gpu-distributed/free-gpu-platforms/scripts/checkpoint_guard.py", "checkpoint_guard_v04")
UNITS = [f"shard-{i:03d}" for i in range(10)]
LQ = REPO / "skills/05-llm-post-training/lora-qlora-finetuning"
lp = load("skills/05-llm-post-training/lora-qlora-finetuning/scripts/lora_plan.py", "lora_plan_v04")
tsl = load("skills/05-llm-post-training/lora-qlora-finetuning/assets/train_sft_lora.py", "train_sft_lora_v04")
VR = REPO / "skills/06-gpu-distributed/vram-estimation"
LLAMA = str(VR / "assets/llama-8b-style.config.json")
GPT2 = str(VR / "assets/gpt2-small.config.json")


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class CheckpointPlanTests(unittest.TestCase):
    def plan(self, *argv):
        rc, out, err = run(cg.main, ["plan", *argv, "--json"])
        self.assertIn(rc, (0, 1), err)
        return rc, json.loads(out)

    def test_kaggle_preset_plan(self):
        rc, p = self.plan("--work-hours", "20", "--platform", "kaggle", "--seconds-per-step", "4.5")
        self.assertEqual(rc, 0)
        self.assertEqual(p["checkpoint_every_minutes"], 30)
        self.assertEqual(p["save_steps"], 400)                 # 30 min / 4.5 s
        self.assertEqual(p["stop_after_minutes"], 700)         # 12 h - 20 min margin
        self.assertEqual(p["sessions_needed"], 2)
        self.assertAlmostEqual(p["checkpoint_overhead_fraction"], 2 / 32, places=4)
        self.assertEqual(p["weekly_quota_hours"], 30)
        self.assertLess(p["weeks_of_quota"], 1)
        self.assertIn("checked 2026-12-18", p["platform_note"])

    def test_young_interval_and_overrides(self):
        _, p = self.plan("--work-hours", "3", "--session-hours", "12", "--mtbf-hours", "2",
                         "--checkpoint-minutes", "1")
        self.assertEqual(p["interval_basis"], "young")
        self.assertAlmostEqual(p["checkpoint_every_minutes"], (2 * 1 * 120) ** 0.5, places=2)
        _, p = self.plan("--work-hours", "3", "--platform", "kaggle", "--session-hours", "6",
                         "--weekly-quota-hours", "10")
        self.assertEqual(p["session_hours"], 6)
        self.assertEqual(p["weekly_quota_hours"], 10)

    def test_warnings_and_infeasible(self):
        _, p = self.plan("--work-hours", "100", "--platform", "kaggle", "--checkpoint-minutes", "10")
        joined = " ".join(p["warnings"])
        self.assertIn("weeks of quota", joined)
        self.assertIn("checkpointing takes", joined)
        rc, p = self.plan("--work-hours", "1", "--session-hours", "0.4")
        self.assertEqual(rc, 1)
        self.assertFalse(p["feasible"])

    def test_usage_errors(self):
        for argv in (["plan"], ["plan", "--work-hours", "5"], ["plan", "--work-hours", "0", "--session-hours", "12"],
                     ["plan", "--work-hours", "nan", "--session-hours", "12"],
                     ["plan", "--work-hours", "5", "--session-hours", "12", "--checkpoint-minutes", "-1"],
                     ["plan", "--work-hours", "5", "--platform", "aws"], ["frobnicate"], []):
            with self.subTest(argv=argv):
                self.assertEqual(run(cg.main, argv)[0], 2)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "sub" / "ledger.json"

    def tearDown(self):
        self._tmp.cleanup()

    def open(self, **kw):
        args = {"run_id": "run-1", "units": UNITS, "config": {"lr": 2e-4, "rank": 16}}
        args.update(kw)
        return cg.Ledger.open(self.path, **args)

    def test_simulated_interruption_resumes_where_it_stopped(self):
        processed = []

        def session(crash_after):
            ledger = self.open()
            for n, unit in enumerate(ledger.pending()):
                if n == crash_after:
                    raise RuntimeError("session killed")
                processed.append(unit)
                ledger.mark_done(unit, {"n": n})

        with self.assertRaises(RuntimeError):
            session(crash_after=4)
        rc, out, _ = run(cg.main, ["status", str(self.path), "--json"])
        self.assertEqual(rc, 1)
        s = json.loads(out)
        self.assertEqual((s["done"], s["remaining"], s["next_unit"]), (4, 6, "shard-004"))
        session(crash_after=None)
        self.assertEqual(processed, UNITS)                     # each unit processed exactly once
        rc, out, _ = run(cg.main, ["status", str(self.path), "--json"])
        self.assertEqual(rc, 0)
        s = json.loads(out)
        self.assertTrue(s["complete"])
        self.assertEqual(s["sessions"], 2)

    def test_crash_during_write_keeps_previous_ledger(self):
        ledger = self.open()
        ledger.mark_done("shard-000")
        before = self.path.read_text(encoding="utf-8")
        with mock.patch.object(cg.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                ledger.mark_done("shard-001")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["ledger.json"])  # temp file removed
        reopened = self.open()
        self.assertEqual(next(reopened.pending()), "shard-001")

    def test_refuses_mismatched_resume(self):
        self.open()
        for kw in ({"run_id": "run-2"}, {"config": {"lr": 1e-4, "rank": 16}}, {"units": UNITS[:5]}):
            with self.subTest(kw=kw), self.assertRaises(cg.LedgerError):
                self.open(**kw)
        self.open(config={"rank": 16, "lr": 2e-4})            # key order does not matter

    def test_idempotent_failures_and_checkpoints(self):
        ledger = self.open()
        self.assertTrue(ledger.mark_done("shard-000"))
        self.assertFalse(ledger.mark_done("shard-000"))
        self.assertEqual(ledger.mark_failed("shard-001", "x" * 2000), 1)
        self.assertEqual(ledger.mark_failed("shard-001", "boom"), 2)
        ledger.record_checkpoint(100, "ckpt/checkpoint-100")
        with self.assertRaises(cg.LedgerError):
            ledger.record_checkpoint(50, "ckpt/checkpoint-50")
        for bad in (lambda: ledger.mark_done("nope"), lambda: ledger.mark_done("shard-002", {"x": object()}),
                    lambda: ledger.record_checkpoint(-1, "x"), lambda: ledger.record_checkpoint(True, "x")):
            with self.assertRaises(cg.LedgerError):
                bad()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertLessEqual(len(data["failures"]["shard-001"]["last_error"]), cg.MAX_ERROR_CHARS)
        s = cg.Ledger.load(self.path).summary()
        self.assertEqual(s["failed_units"], ["shard-001"])
        self.assertEqual(s["checkpoint"]["step"], 100)
        with self.assertRaises(cg.LedgerError):
            cg.Ledger.open(self.path, run_id="run-1", units=["a", "a"])
        with self.assertRaises(cg.LedgerError):
            cg.Ledger.open(self.dir / "x.json", run_id=" ", units=["a"])

    def test_status_rejects_invalid_ledgers(self):
        bad = self.dir / "bad.json"
        for content in ("{not json", "[]", json.dumps({"version": 99}),
                        json.dumps({"version": 1, "run_id": "r", "config_sha256": "x", "units": ["a"],
                                    "done": {"zzz": {}}, "failures": {}, "sessions": []})):
            bad.write_text(content, encoding="utf-8")
            with self.subTest(content=content[:20]):
                self.assertEqual(run(cg.main, ["status", str(bad)])[0], 2)
        self.assertEqual(run(cg.main, ["status", str(self.dir / "missing.json")])[0], 2)

    def test_example_asset(self):
        rc, out, _ = run(cg.main, ["status", str(FGP / "assets/ledger.example.json"), "--json"])
        self.assertEqual(rc, 1)
        s = json.loads(out)
        self.assertEqual((s["done"], s["total"], s["next_unit"]), (7, 12, "shard-007"))
        self.assertEqual(s["failed_units"], ["shard-007"])

    def test_large_ledger_is_fast(self):
        units = [f"u{i}" for i in range(2000)]
        start = time.perf_counter()
        ledger = cg.Ledger.open(self.dir / "big.json", run_id="big", units=units)
        for u in units[:200]:
            ledger.mark_done(u)
        self.assertEqual(ledger.summary()["done"], 200)
        self.assertLess(time.perf_counter() - start, 30.0)


class DeadlineTests(unittest.TestCase):
    def test_checkpoint_and_stop(self):
        clock = FakeClock()
        d = cg.Deadline(limit_minutes=60, margin_minutes=10, every_minutes=15, elapsed_minutes=5, clock=clock)
        self.assertAlmostEqual(d.remaining_seconds(), 45 * 60)
        self.assertFalse(d.checkpoint_due())
        clock.t += 15 * 60
        self.assertTrue(d.checkpoint_due())
        d.mark_checkpoint()
        self.assertFalse(d.checkpoint_due())
        self.assertFalse(d.should_stop(next_unit_seconds=60))
        clock.t += 29 * 60 + 30                                 # 30 s left
        self.assertTrue(d.should_stop(next_unit_seconds=60))
        self.assertFalse(d.should_stop())
        clock.t += 31
        self.assertTrue(d.should_stop())
        for kw in ({"limit_minutes": 0}, {"margin_minutes": 60}, {"every_minutes": float("inf")},
                   {"elapsed_minutes": -1}):
            args = {"limit_minutes": 60, "margin_minutes": 10, "every_minutes": 15}
            args.update(kw)
            with self.subTest(kw=kw), self.assertRaises(cg.InputError):
                cg.Deadline(**args)


def write_cfg(directory: Path, cfg) -> str:
    path = Path(directory) / "config.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return str(path)


class LoraPlanTests(unittest.TestCase):
    def plan(self, *argv):
        rc, out, err = run(lp.main, [*argv, "--json"])
        self.assertIn(rc, (0, 1), err)
        return rc, json.loads(out)

    def test_reference_counts_match_vram_estimation(self):
        rc, r = self.plan("--config", LLAMA, "--rank", "16")
        self.assertEqual(rc, 0)
        self.assertEqual(r["trainable_params"], 41_943_040)
        self.assertEqual(r["base_params"], 8_030_261_248)
        self.assertEqual(r["trainable_by_module"]["k_proj"], 32 * 16 * (4096 + 1024))
        self.assertAlmostEqual(r["percent_of_base"], 100 * 41_943_040 / 8_030_261_248, places=3)
        _, a = self.plan("--config", LLAMA, "--rank", "16", "--targets", "attention")
        self.assertEqual(a["trainable_params"], 13_631_488)
        _, m = self.plan("--config", LLAMA, "--rank", "16", "--targets", "mlp")
        self.assertEqual(m["trainable_params"] + a["trainable_params"], 41_943_040)
        _, c = self.plan("--config", LLAMA, "--rank", "8", "--targets", "q_proj, v_proj")
        self.assertEqual(c["trainable_params"], 32 * 8 * ((4096 + 4096) + (4096 + 1024)))

    def test_gpt2_and_suffix_matching(self):
        _, r = self.plan("--config", GPT2, "--rank", "8")
        self.assertEqual(r["base_params"], 124_439_808)
        self.assertEqual(r["trainable_params"], 12 * 8 * ((768 + 2304) + (768 + 768) + (768 + 3072) + (3072 + 768)))
        _, c = self.plan("--config", GPT2, "--rank", "8", "--targets", "c_proj")
        self.assertEqual(c["targets"], ["attn.c_proj", "mlp.c_proj"])     # PEFT suffix match hits both

    def test_phi3_fused_projections_and_multimodal(self):
        cfg = {"model_type": "phi3", "hidden_size": 64, "intermediate_size": 128, "num_attention_heads": 4,
               "num_key_value_heads": 2, "num_hidden_layers": 2, "vocab_size": 100}
        with tempfile.TemporaryDirectory() as d:
            _, r = self.plan("--config", write_cfg(d, cfg), "--rank", "4")
            self.assertEqual(r["trainable_by_module"]["qkv_proj"], 2 * 4 * (64 + 64 + 2 * 32))
            self.assertEqual(r["trainable_by_module"]["gate_up_proj"], 2 * 4 * (64 + 256))
            llama = dict(cfg, model_type="llama")
            _, ll = self.plan("--config", write_cfg(d, llama), "--rank", "4")
            self.assertEqual(r["base_params"], ll["base_params"])        # fused or not, same base size
            self.assertLess(r["trainable_params"], ll["trainable_params"])
            _, mm = self.plan("--config", write_cfg(d, {"text_config": llama}), "--rank", "4")
            self.assertTrue(any("vision" in n for n in mm["notes"]))

    def test_steps_time_and_warnings(self):
        rc, r = self.plan("--config", LLAMA, "--examples", "5000", "--batch-size", "2", "--grad-accum", "8",
                          "--epochs", "2", "--lr", "2e-4", "--seconds-per-step", "9", "--session-hours", "12")
        self.assertEqual(rc, 0, r["warnings"])
        self.assertEqual((r["steps_per_epoch"], r["total_steps"], r["effective_batch"]), (313, 626, 16))
        self.assertAlmostEqual(r["train_hours"], 626 * 9 / 3600, places=2)
        self.assertEqual(r["sessions_needed"], 1)
        _, pk = self.plan("--config", LLAMA, "--examples", "1000", "--packing", "--avg-tokens", "300",
                          "--max-length", "1024", "--batch-size", "1", "--grad-accum", "16")
        self.assertEqual(pk["packed_sequences"], 293)
        rc, w = self.plan("--config", LLAMA, "--rank", "128", "--alpha", "16", "--examples", "300", "--epochs", "5",
                          "--lr", "1e-3")
        self.assertEqual(rc, 1)
        text = " ".join(w["warnings"])
        for needle in ("alpha/r", "effective batch", "epochs", "rank 128 with only 300", "learning rate"):
            self.assertIn(needle, text)
        _, rs = self.plan("--config", LLAMA, "--rank", "64", "--alpha", "16", "--rslora")
        self.assertEqual(rs["scaling"], 2.0)
        self.assertEqual(rs["warnings"], [])

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            moe = {"model_type": "mixtral", "hidden_size": 64, "intermediate_size": 128, "num_attention_heads": 4,
                   "num_hidden_layers": 2, "vocab_size": 100, "num_local_experts": 8}
            for cfg in (moe, {"hidden_size": 64}, [1], {"hidden_size": 64, "num_attention_heads": 4,
                        "num_key_value_heads": 3, "num_hidden_layers": 2, "intermediate_size": 8, "vocab_size": 9}):
                with self.subTest(cfg=cfg):
                    self.assertEqual(run(lp.main, ["--config", write_cfg(d, cfg)])[0], 2)
            bad = Path(d) / "bad.json"
            bad.write_text("{oops", encoding="utf-8")
            self.assertEqual(run(lp.main, ["--config", str(bad)])[0], 2)
        for argv in ([], ["--config", LLAMA, "--rank", "0"], ["--config", LLAMA, "--targets", "lm_head"],
                     ["--config", LLAMA, "--targets", " , "], ["--config", LLAMA, "--epochs", "nan"],
                     ["--config", LLAMA, "--examples", "10", "--packing"], ["--config", LLAMA, "--lr", "-1"],
                     ["--config", LLAMA, "--alpha", "inf"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(lp.main, argv)[0], 2)


class TrainScriptTests(unittest.TestCase):
    SCRIPT = LQ / "assets/train_sft_lora.py"

    def test_parses_as_python_310_and_has_no_heavy_top_level_imports(self):
        tree = ast.parse(self.SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 10))
        top = {a.name.split(".")[0] for n in tree.body if isinstance(n, ast.Import) for a in n.names}
        top |= {n.module.split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom) and n.module}
        self.assertFalse(top & {"torch", "transformers", "trl", "peft", "datasets", "bitsandbytes"})
        self.assertNotIn("max_seq_length", self.SCRIPT.read_text(encoding="utf-8"))

    def test_requirements_have_lower_bounds(self):
        reqs = [ln.strip() for ln in (LQ / "assets/requirements.txt").read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.startswith("#")]
        names = {r.split(">=")[0] for r in reqs}
        self.assertTrue({"torch", "transformers", "trl", "peft", "bitsandbytes"} <= names)
        self.assertTrue(all(">=" in r for r in reqs))

    def dry(self, *argv):
        return run(tsl.main, ["--model", "org/model", *argv, "--dry-run"])

    def test_dry_run_on_example_data(self):
        rc, out, err = self.dry("--train-file", str(LQ / "assets/chat.example.jsonl"),
                                "--eval-file", str(LQ / "assets/chat-eval.example.jsonl"), "--assistant-only-loss")
        self.assertEqual(rc, 0, err)
        cfg = json.loads(out)
        self.assertEqual((cfg["train"]["format"], cfg["lora"]["alpha"], cfg["effective_batch"]), ("messages", 32, 16))
        self.assertTrue(cfg["qlora"])
        with mock.patch.dict(os.environ, {"HF_TOKEN": "hf_secretvalue123"}):
            rc, out, err = self.dry("--train-file", str(LQ / "assets/chat.example.jsonl"))
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["hf_token_in_env"])
        self.assertNotIn("hf_secretvalue123", out + err)

    def test_dry_run_rejects_bad_data_and_args(self):
        with tempfile.TemporaryDirectory() as d:
            def jsonl(name, rows):
                path = Path(d) / name
                path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows),
                                encoding="utf-8")
                return str(path)
            good = jsonl("good.jsonl", [{"prompt": "a", "completion": "b"}])
            chat_pc = jsonl("chatpc.jsonl", [{"prompt": [{"role": "user", "content": "a"}],
                                              "completion": [{"role": "assistant", "content": "b"}]}])
            self.assertEqual(self.dry("--train-file", chat_pc, "--assistant-only-loss")[0], 0)
            bad_files = {
                "mixed": [{"prompt": "a", "completion": "b"}, {"text": "t"}],
                "user-last": [{"messages": [{"role": "user", "content": "hi"}]}],
                "late-system": [{"messages": [{"role": "user", "content": "a"}, {"role": "system", "content": "s"},
                                              {"role": "assistant", "content": "b"}]}],
                "bad-role": [{"messages": [{"role": "bot", "content": "a"}]}],
                "not-json": ["{oops"], "not-object": ["[1, 2]"], "unknown": [{"input": "x"}],
                "empty-completion": [{"prompt": "a", "completion": " "}],
                "half-chat": [{"prompt": [{"role": "user", "content": "a"}], "completion": "b"}],
                "empty": [],
            }
            for name, rows in bad_files.items():
                with self.subTest(file=name):
                    self.assertEqual(self.dry("--train-file", jsonl(name + ".jsonl", rows))[0], 2)
            self.assertEqual(self.dry("--train-file", str(Path(d) / "missing.jsonl"))[0], 2)
            chat = str(LQ / "assets/chat.example.jsonl")
            for argv in (["--train-file", good, "--assistant-only-loss"],
                         ["--train-file", good, "--eval-file", chat],
                         ["--train-file", chat, "--lr", "0.5"], ["--train-file", chat, "--rank", "0"],
                         ["--train-file", chat, "--dropout", "1"], ["--train-file", chat, "--epochs", "nan"],
                         ["--train-file", chat, "--targets", ","], ["--train-file", chat, "--max-minutes", "0"],
                         ["--train-file", chat, "--output-dir", d, "--merge-dir", d],
                         ["--train-file", chat, "--precision", "fp8"], [], ["--merge-only"],
                         ["--merge-only", "--adapter", str(Path(d) / "nope"), "--merge-dir", d]):
                with self.subTest(argv=argv):
                    self.assertEqual(self.dry(*argv)[0], 2)
            adapter = Path(d) / "adapter"
            adapter.mkdir()
            rc, out, _ = self.dry("--merge-only", "--adapter", str(adapter), "--merge-dir", str(Path(d) / "m"))
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)["mode"], "merge")

    def test_validation_is_fast_on_large_files(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "big.jsonl"
            row = json.dumps({"messages": [{"role": "user", "content": "q " * 50},
                                           {"role": "assistant", "content": "a " * 100}]})
            path.write_text((row + "\n") * 50_000, encoding="utf-8")
            start = time.perf_counter()
            self.assertEqual(tsl.validate_jsonl(str(path))["rows"], 50_000)
            self.assertLess(time.perf_counter() - start, 30.0)


if __name__ == "__main__":
    unittest.main()
