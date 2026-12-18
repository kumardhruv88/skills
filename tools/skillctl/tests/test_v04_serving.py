"""Tests for scripts in the v0.4 inference-serving skills."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


QS = REPO / "skills/07-inference-serving/quantization-selection"
qs = load("skills/07-inference-serving/quantization-selection/scripts/quant_size.py", "quant_size")
LLAMA = str(QS / "assets/llama-8b-style.config.json")
GIB = 1024 ** 3


def qjson(*argv):
    rc, out, err = run(qs.main, list(argv) + ["--json"])
    assert rc in (0, 1), err
    return rc, json.loads(out)


class QuantSizeTests(unittest.TestCase):
    def test_exact_block_bpw(self):
        expected = {"Q8_0": 8.5, "Q6_K": 6.5625, "Q5_K": 5.5, "Q4_K": 4.5, "Q4_0": 4.5, "Q3_K": 3.4375,
                    "Q2_K": 2.625, "IQ4_XS": 4.25, "IQ3_XXS": 3.0625, "IQ2_XXS": 2.0625, "IQ1_S": 1.5625,
                    "MXFP4": 4.25, "NVFP4": 4.5, "F16": 16.0}
        for name, bpw in expected.items():
            self.assertEqual(qs.block_bpw(name), bpw, name)

    def test_presets_reproduce_llama_cpp_sizes_for_llama3_8b(self):
        _, data = qjson("--config", LLAMA, "--types", "Q8_0,Q6_K,Q5_K_M,Q4_K_M,IQ4_XS,Q3_K_M,Q2_K,IQ1_S")
        self.assertEqual(data["params"], 8_030_261_248)
        sizes = {r["type"]: round(r["weights_gib"], 2) for r in data["rows"]}
        self.assertEqual(sizes, {"Q8_0": 7.96, "Q6_K": 6.14, "Q5_K_M": 5.33, "Q4_K_M": 4.58, "IQ4_XS": 4.14,
                                 "Q3_K_M": 3.74, "Q2_K": 2.96, "IQ1_S": 1.88})
        self.assertTrue(all(r["bpw_kind"] == "approx" for r in data["rows"]))

    def test_aliases_blocks_and_f16(self):
        _, data = qjson("--params-b", "8", "--types", "q4_k,block:Q4_K,F16,bf16")
        rows = {r["type"]: r for r in data["rows"]}
        self.assertIn("Q4_K_M", rows)                                   # llama-quantize alias
        self.assertEqual(rows["Q4_K"]["bpw"], 4.5)
        self.assertEqual(rows["Q4_K"]["bpw_kind"], "exact")
        self.assertAlmostEqual(rows["Q4_K"]["weights_gib"], 8e9 * 4.5 / 8 / GIB)
        self.assertEqual(rows["F16"]["weights_gib"], 8e9 * 2 / GIB)
        self.assertEqual(rows["BF16"]["bpw"], 16.0)

    def test_hf_formats_keep_embeddings_16bit(self):
        _, data = qjson("--config", LLAMA, "--types", "AWQ-INT4-G128,NF4,FP8")
        arch = qs.arch_from_config(json.loads(Path(LLAMA).read_text(encoding="utf-8")))
        rows = {r["type"]: r for r in data["rows"]}
        awq = (arch.linear_params() * 4.15625 / 8 + arch.other_params() * 2) / GIB
        self.assertAlmostEqual(rows["AWQ-INT4-G128"]["weights_gib"], awq)
        self.assertGreater(rows["NF4"]["bpw"], 4.127)                   # 16-bit embeddings raise the average
        _, flat = qjson("--params-b", "8", "--types", "NF4")
        self.assertAlmostEqual(flat["rows"][0]["bpw"], 4.127)
        self.assertTrue(any("lower bound" in n for n in flat["notes"]))

    def test_fit_with_kv_allowance(self):
        rc, data = qjson("--config", LLAMA, "--types", "Q8_0,Q4_K_M", "--fit-gib", "7.5", "--ctx", "8192")
        self.assertEqual(rc, 0)
        self.assertEqual(data["kv_gib"], 1.0)                           # 128 KiB/token x 8192 in f16
        fits = {r["type"]: r["fits"] for r in data["rows"]}
        self.assertEqual(fits, {"Q8_0": False, "Q4_K_M": True})
        _, q8 = qjson("--config", LLAMA, "--types", "Q4_K_M", "--fit-gib", "7.5", "--ctx", "8192",
                      "--kv-type", "q8_0", "--parallel", "2")
        self.assertEqual(q8["kv_gib"], 2 * 8.5 / 16)                    # q8_0 = 34 B per 32 elements

    def test_nothing_fits_exits_1(self):
        rc, data = qjson("--params-b", "70", "--types", "Q4_K_M", "--fit-gib", "24", "--kv-gib", "2")
        self.assertEqual(rc, 1)
        self.assertFalse(data["any_fits"])
        rc, out, _ = run(qs.main, ["--params-b", "70", "--types", "Q4_K_M", "--fit-gib", "24", "--kv-gib", "2"])
        self.assertIn("fits: none", out)

    def test_all_and_list_types(self):
        _, data = qjson("--config", LLAMA, "--types", "all")
        names = [r["type"] for r in data["rows"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("IQ2_XXS", names)
        rc, out, _ = run(qs.main, ["--list-types"])
        self.assertEqual(rc, 0)
        self.assertIn("6.5625", out)

    def test_bad_input_exits_2(self):
        bad = [[], ["--params-b", "nan"], ["--params-b", "-1"], ["--params-b", "1e9"],
               ["--params-b", "7", "--types", "Q9_X"], ["--params-b", "7", "--types", ","],
               ["--params-b", "7", "--fit-gib", "10"],                     # KV needs config or --kv-gib
               ["--params-b", "7", "--fit-gib", "inf", "--kv-gib", "1"],
               ["--config", LLAMA, "--ctx", "0"], ["--config", LLAMA, "--parallel", "-2"],
               ["--config", "does-not-exist.json"], ["--config", LLAMA, "--params-b", "7"], ["--bogus"]]
        for argv in bad:
            self.assertEqual(run(qs.main, argv)[0], 2, argv)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"
            for cfg in ({"hidden_size": True, "num_attention_heads": 8}, [1, 2],
                        {"hidden_size": 64, "num_attention_heads": 6, "num_hidden_layers": 2,
                         "intermediate_size": 128, "vocab_size": 10, "num_key_value_heads": 4}):
                p.write_text(json.dumps(cfg), encoding="utf-8")
                self.assertEqual(run(qs.main, ["--config", str(p)])[0], 2, cfg)


lb = load("skills/07-inference-serving/local-inference/scripts/local_bench.py", "local_bench")


class _StubLLM(BaseHTTPRequestHandler):
    """Streams a fixed reply as OpenAI SSE (/v1/chat/completions) or Ollama NDJSON (/api/generate)."""
    words = ["Hello", " there", ",", " friend", "."]
    usage = True          # send a final usage chunk (OpenAI)
    fail = False
    redirect = False
    seen_auth: list = []

    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def _start(self, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        type(self).seen_auth.append(self.headers.get("Authorization"))
        if self.redirect:
            self.send_response(302)
            self.send_header("Location", "http://198.51.100.1/v1/chat/completions")
            self.end_headers()
            return
        if self.fail:
            self.send_response(500)
            self.end_headers()
            return
        if self.path == "/v1/chat/completions":
            assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
            self._start("text/event-stream")
            self.wfile.write(b": keep-alive comment\n\n")
            for w in self.words:
                chunk = {"choices": [{"index": 0, "delta": {"content": w}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.01)
            if self.usage:
                final = {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 6}}
                self.wfile.write(f"data: {json.dumps(final)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        elif self.path == "/api/generate":
            assert body["options"]["num_predict"] == 16
            self._start("application/x-ndjson")
            for w in self.words:
                self.wfile.write((json.dumps({"model": body["model"], "response": w, "done": False}) + "\n").encode())
                self.wfile.flush()
                time.sleep(0.01)
            final = {"model": body["model"], "response": "", "done": True, "eval_count": 5,
                     "eval_duration": 250_000_000, "prompt_eval_count": 9, "load_duration": 1_000_000}
            self.wfile.write((json.dumps(final) + "\n").encode())
        else:
            self.send_response(404)
            self.end_headers()


class LocalBenchTests(unittest.TestCase):
    def serve(self, **attrs):
        attrs.setdefault("seen_auth", [])
        handler = type("H", (_StubLLM,), attrs)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}", handler

    def bench(self, *argv):
        rc, out, err = run(lb.main, list(argv) + ["--json"])
        return rc, (json.loads(out) if out else None), err

    def test_openai_sse_with_usage(self):
        url, handler = self.serve()
        rc, data, _ = self.bench("--api", "openai", "--base-url", url + "/v1/", "--model", "m",
                                 "--requests", "4", "--concurrency", "2", "--max-tokens", "16")
        self.assertEqual(rc, 0)
        s = data["summary"]
        self.assertEqual((s["ok"], s["failed"], s["output_tokens"]), (4, 0, 24))
        self.assertEqual(s["token_sources"], ["usage"])
        self.assertEqual(len(handler.seen_auth), 5)                     # 1 warm-up + 4 measured
        r = data["results"][0]
        self.assertEqual(r["prompt_tokens"], 7)
        self.assertGreater(r["ttft_s"], 0)
        self.assertLess(r["ttft_s"], 5)
        self.assertLessEqual(r["ttft_s"], r["e2e_s"])
        self.assertGreater(r["decode_tps"], 0)
        self.assertEqual(s["ttft_s"]["n"], 4)

    def test_openai_without_usage_counts_chunks(self):
        url, _ = self.serve(usage=False)
        rc, data, _ = self.bench("--base-url", url + "/v1", "--model", "m", "--requests", "1", "--warmup", "0",
                                 "--max-tokens", "16")
        self.assertEqual(rc, 0)
        self.assertEqual(data["results"][0]["output_tokens"], 5)
        self.assertEqual(data["summary"]["token_sources"], ["chunks (approx)"])

    def test_ollama_ndjson_server_rate(self):
        url, _ = self.serve()
        rc, data, _ = self.bench("--api", "ollama", "--base-url", url, "--model", "llama3.2",
                                 "--requests", "2", "--max-tokens", "16")
        self.assertEqual(rc, 0)
        r = data["results"][0]
        self.assertEqual(r["output_tokens"], 5)
        self.assertEqual(r["tokens_source"], "eval_count")
        self.assertAlmostEqual(r["server_decode_tps"], 20.0)             # 5 tokens / 0.25 s
        self.assertEqual(r["prompt_tokens"], 9)
        self.assertAlmostEqual(r["extra"]["load_s"], 0.001)
        self.assertAlmostEqual(data["summary"]["server_decode_tps"]["p50"], 20.0)

    def test_api_key_from_env_not_printed(self):
        url, handler = self.serve()
        with mock.patch.dict(os.environ, {"BENCH_KEY": "sk-secret-123"}):
            rc, out, _ = run(lb.main, ["--base-url", url + "/v1", "--model", "m", "--requests", "1",
                                       "--max-tokens", "16", "--api-key-env", "BENCH_KEY", "--json"])
        self.assertEqual(rc, 0)
        self.assertIn("Bearer sk-secret-123", handler.seen_auth)
        self.assertNotIn("sk-secret", out)

    def test_server_errors_and_redirects_fail(self):
        url, _ = self.serve(fail=True)
        rc, data, _ = self.bench("--base-url", url + "/v1", "--model", "m", "--requests", "2")
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["errors"], ["HTTP 500"])
        url, handler = self.serve(redirect=True)
        rc, data, _ = self.bench("--base-url", url + "/v1", "--model", "m", "--requests", "1", "--warmup", "0")
        self.assertEqual(rc, 1)
        self.assertEqual(data["summary"]["errors"], ["HTTP 302"])         # not followed off-box
        self.assertEqual(len(handler.seen_auth), 1)

    def test_unreachable_server(self):
        rc, data, _ = self.bench("--base-url", "http://127.0.0.1:9/v1", "--model", "m", "--requests", "1",
                                 "--warmup", "0", "--timeout", "5")
        self.assertEqual(rc, 1)
        self.assertTrue(data["summary"]["errors"][0].startswith("request failed"))

    def test_loopback_guard(self):
        for host in ("127.0.0.1", "127.8.9.10", "localhost", "[::1]", "LOCALHOST"):
            self.assertTrue(lb.is_loopback_host(host.strip("[]")), host)
        for host in ("10.0.0.5", "192.168.1.2", "example.com", "0.0.0.0", "127.0.0.1.nip.io", ""):
            self.assertFalse(lb.is_loopback_host(host), host)
        for url in ("http://192.168.1.10:11434", "http://example.com/v1", "ftp://127.0.0.1/",
                    "http://user:pw@127.0.0.1:11434", "127.0.0.1:11434"):
            self.assertEqual(run(lb.main, ["--base-url", url, "--model", "m"])[0], 2, url)
        with self.assertRaises(lb.UsageError):
            lb.check_url("http://10.1.2.3:8000/v1", allow_remote=False)
        self.assertEqual(lb.check_url("http://10.1.2.3:8000/v1/", allow_remote=True), "http://10.1.2.3:8000/v1")

    def test_bad_arguments(self):
        with mock.patch.dict(os.environ, {"EMPTY_KEY": ""}):
            for argv in (["--model", "m", "--requests", "0"], ["--model", "m", "--concurrency", "1000"],
                         ["--model", "m", "--max-tokens", "-1"], ["--model", "m", "--timeout", "nan"],
                         ["--model", " "], ["--model", "m", "--api-key-env", "EMPTY_KEY"],
                         ["--model", "m", "--api", "grpc"], []):
                self.assertEqual(run(lb.main, argv)[0], 2, argv)

    def test_percentile(self):
        self.assertIsNone(lb.percentile([], 50))
        self.assertEqual(lb.percentile([3.0], 95), 3.0)
        self.assertEqual(lb.percentile([1, 2, 3, 4], 50), 2.5)
        self.assertAlmostEqual(lb.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95), 9.55)


SS = REPO / "skills/07-inference-serving/serving-stack-selection"
cap = load("skills/07-inference-serving/serving-stack-selection/scripts/serving_capacity.py", "serving_capacity")
SS_LLAMA = str(SS / "assets/llama-8b-style.config.json")


def plan(*argv):
    rc, out, err = run(cap.main, list(argv) + ["--json"])
    assert rc in (0, 1), err
    return rc, json.loads(out)


class ServingCapacityTests(unittest.TestCase):
    BASE = ("--config", SS_LLAMA, "--gpu-gib", "80", "--prompt-tokens", "2000", "--output-tokens", "500")

    def test_single_gpu_bf16_exact(self):
        rc, d = plan(*self.BASE, "--concurrency", "64")
        self.assertEqual(rc, 0)
        weights = 8_030_261_248 * 2
        self.assertEqual(d["weights_gib_total"], weights / GIB)
        self.assertEqual(d["kv_bytes_per_token_total"], 131072)          # 128 KiB per token
        budget = 80 * GIB * 0.9 - weights - 2 * GIB
        self.assertAlmostEqual(d["kv_budget_gib_per_gpu"], budget / GIB)
        self.assertEqual(d["kv_capacity_tokens"], int(budget // 131072))
        self.assertEqual(d["max_concurrent_sequences"], int(budget // 131072) // 2500)
        self.assertEqual(d["max_concurrent_sequences"], 180)
        self.assertTrue(d["fits"])
        self.assertIsNone(d["decode"])

    def test_bandwidth_bound(self):
        _, d = plan(*self.BASE, "--concurrency", "64", "--bandwidth-gbs", "2000")
        weights = 8_030_261_248 * 2
        dec = d["decode"]
        self.assertEqual(dec["avg_context_tokens"], 2250.0)
        self.assertAlmostEqual(dec["single_stream_tps_upper"], 2000e9 / (weights + 2250 * 131072))
        step = (weights + 64 * 2250 * 131072) / 2000e9
        self.assertAlmostEqual(dec["aggregate_tps_upper"], 64 / step)
        self.assertAlmostEqual(dec["per_sequence_tps_upper"], 1 / step)
        self.assertLess(dec["per_sequence_tps_upper"], dec["single_stream_tps_upper"])

    def test_quantised_weights_and_fp8_kv(self):
        _, d = plan("--config", SS_LLAMA, "--gpu-gib", "24", "--weight-dtype", "awq-int4", "--kv-dtype", "fp8",
                    "--prompt-tokens", "4000", "--output-tokens", "1000")
        arch = cap.arch_from_config(json.loads(Path(SS_LLAMA).read_text(encoding="utf-8")))
        self.assertEqual(d["kv_bytes_per_token_total"], 65536)
        self.assertAlmostEqual(d["weights_gib_total"],
                               (arch.linear_params() * 4.15625 / 8 + arch.other_params() * 2) / GIB)

    def test_tensor_parallel_and_replication(self):
        _, d = plan(*self.BASE, "--num-gpus", "4")
        self.assertEqual(d["kv_bytes_per_token_per_gpu"], 131072 / 4)
        self.assertAlmostEqual(d["weights_gib_per_gpu"], d["weights_gib_total"] / 4)
        _, d16 = plan(*self.BASE, "--num-gpus", "16", "--gpu-gib", "80")
        self.assertEqual(d16["kv_bytes_per_token_per_gpu"], 2 * 32 * 1 * 128 * 2)   # 8 KV heads replicated
        self.assertTrue(any("replicated" in n for n in d16["notes"]))
        self.assertEqual(run(cap.main, list(self.BASE) + ["--num-gpus", "3"])[0], 2)  # 32 heads % 3

    def test_does_not_fit(self):
        rc, d = plan("--params-b", "70", "--kv-kib-per-token", "320", "--gpu-gib", "80", "--prompt-tokens", "1000",
                     "--output-tokens", "300")
        self.assertEqual(rc, 1)                                           # 130 GiB of bf16 weights on one GPU
        self.assertLess(d["kv_budget_gib_per_gpu"], 0)
        self.assertEqual(d["max_concurrent_sequences"], 0)
        rc, d = plan(*self.BASE, "--concurrency", "500")
        self.assertEqual(rc, 1)
        self.assertFalse(d["fits"])
        rc, out, _ = run(cap.main, list(self.BASE) + ["--concurrency", "500"])
        self.assertIn("DOES NOT FIT", out)
        self.assertIn("ESTIMATE", out)

    def test_params_b_path(self):
        rc, d = plan("--params-b", "70", "--kv-kib-per-token", "320", "--kv-dtype", "fp8", "--gpu-gib", "80",
                     "--num-gpus", "4", "--prompt-tokens", "1000", "--output-tokens", "300", "--concurrency", "32")
        self.assertEqual(rc, 0)
        self.assertEqual(d["kv_bytes_per_token_total"], 160 * 1024)
        self.assertEqual(d["kv_bytes_per_token_per_gpu"], 40 * 1024)

    def test_bad_input(self):
        base = ["--gpu-gib", "80", "--prompt-tokens", "10", "--output-tokens", "10"]
        bad = [["--params-b", "7"] + base,                                 # KV size needed
               ["--config", SS_LLAMA, "--kv-kib-per-token", "128"] + base,
               ["--config", SS_LLAMA, "--gpu-gib", "nan", "--prompt-tokens", "1", "--output-tokens", "1"],
               ["--config", SS_LLAMA, "--gpu-gib", "-80", "--prompt-tokens", "1", "--output-tokens", "1"],
               ["--config", SS_LLAMA, "--mem-util", "1.5"] + base,
               ["--config", SS_LLAMA, "--mem-util", "0"] + base,
               ["--config", SS_LLAMA, "--num-gpus", "0"] + base,
               ["--config", SS_LLAMA, "--concurrency", "0"] + base,
               ["--config", SS_LLAMA, "--bandwidth-gbs", "inf"] + base,
               ["--config", SS_LLAMA, "--gpu-gib", "80", "--prompt-tokens", "0", "--output-tokens", "0"],
               ["--config", SS_LLAMA, "--gpu-gib", "80", "--prompt-tokens", "-5", "--output-tokens", "1"],
               ["--config", SS_LLAMA, "--weight-dtype", "int3"] + base,
               ["--config", "missing.json"] + base, base]
        for argv in bad:
            self.assertEqual(run(cap.main, argv)[0], 2, argv)


if __name__ == "__main__":
    unittest.main()
