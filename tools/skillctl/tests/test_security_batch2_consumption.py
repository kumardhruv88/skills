"""Tests for the unbounded-consumption-controls skill script (limits_sim.py)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "skills/11-ai-security/unbounded-consumption-controls"


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ls = load("skills/11-ai-security/unbounded-consumption-controls/scripts/limits_sim.py", "limits_sim")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = ls.main(argv)
    return rc, out.getvalue(), err.getvalue()


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def limiter(policy, t=0.0):
    clock = Clock(t)
    return ls.Limiter(ls.load_policy(policy), clock=clock), clock


def user_scope(**limits):
    return {"scopes": [{"name": "user", "field": "user", **limits}]}


class TokenBucketTests(unittest.TestCase):
    def test_request_bucket_burst_and_refill(self):
        lim, clock = limiter(user_scope(requests_per_min=60, burst_requests=3))
        u = {"user": "a"}
        for _ in range(3):
            self.assertTrue(lim.acquire(u, input_tokens=1).admitted)
        d = lim.acquire(u, input_tokens=1)
        self.assertEqual((d.admitted, d.reason, d.scope), (False, "rate", "user"))
        self.assertAlmostEqual(d.retry_after_s, 1.0)
        clock.t = 0.5
        self.assertFalse(lim.acquire(u, input_tokens=1).admitted)
        clock.t = 1.0  # 60/min = 1 per second
        self.assertTrue(lim.acquire(u, input_tokens=1).admitted)
        clock.t = 1000.0  # refill caps at the burst
        self.assertEqual(sum(lim.acquire(u, input_tokens=1).admitted for _ in range(5)), 3)

    def test_scopes_are_independent(self):
        lim, _ = limiter(user_scope(requests_per_min=1))
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        self.assertFalse(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        self.assertTrue(lim.acquire({"user": "b"}, input_tokens=1).admitted)

    def test_token_bucket_charges_input_plus_max_tokens(self):
        lim, clock = limiter({**user_scope(tokens_per_min=600, burst_tokens=1000),
                              "request": {"max_output_tokens": 400}})
        d = lim.acquire({"user": "a"}, input_tokens=100, max_tokens=400)
        self.assertEqual((d.admitted, d.cost), (True, 500))
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=100).admitted)  # defaulted to cap: 500
        d = lim.acquire({"user": "a"}, input_tokens=100, max_tokens=50)
        self.assertEqual(d.reason, "token-rate")
        self.assertAlmostEqual(d.retry_after_s, 15.0)  # 150 tokens at 10 tokens/s
        clock.t = 15.0
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=100, max_tokens=50).admitted)

    def test_request_larger_than_burst_never_admitted(self):
        lim, clock = limiter(user_scope(tokens_per_min=60, burst_tokens=100))
        d = lim.acquire({"user": "a"}, input_tokens=101)
        self.assertEqual(d.reason, "token-rate")
        self.assertIsNone(d.retry_after_s)

    def test_release_refunds_unused_output(self):
        lim, _ = limiter({**user_scope(tokens_per_min=60, burst_tokens=1000, tokens_per_day=1000),
                          "request": {"max_output_tokens": 500}})
        d = lim.acquire({"user": "a"}, input_tokens=100, max_tokens=500)  # reserves 600
        self.assertTrue(d.admitted)
        self.assertEqual(lim.acquire({"user": "a"}, input_tokens=100, max_tokens=500).reason, "quota")
        lim.release(d, output_tokens=0)    # refunds 500 to the bucket and the quota
        lim.release(d, output_tokens=0)    # second release is a no-op
        d2 = lim.acquire({"user": "a"}, input_tokens=100, max_tokens=500)
        self.assertTrue(d2.admitted)
        lim.release(d2, output_tokens=500)  # no refund
        self.assertEqual(lim.acquire({"user": "a"}, input_tokens=100, max_tokens=500).reason, "quota")

    def test_uncapped_output_is_charged_after_the_fact(self):
        lim, _ = limiter(user_scope(tokens_per_day=1000))
        d = lim.acquire({"user": "a"}, input_tokens=100)
        self.assertEqual((d.max_tokens, d.cost), (None, 100))
        lim.release(d, output_tokens=850)
        self.assertEqual(lim.acquire({"user": "a"}, input_tokens=100).reason, "quota")

    def test_backward_clock_does_not_refill(self):
        lim, clock = limiter(user_scope(requests_per_min=60, burst_requests=1), t=100.0)
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        clock.t = 50.0
        self.assertFalse(lim.acquire({"user": "a"}, input_tokens=1).admitted)


class AdmissionTests(unittest.TestCase):
    def test_concurrency(self):
        lim, _ = limiter(user_scope(max_concurrent=2))
        a = lim.acquire({"user": "a"}, input_tokens=1)
        lim.acquire({"user": "a"}, input_tokens=1)
        self.assertEqual(lim.acquire({"user": "a"}, input_tokens=1).reason, "concurrency")
        lim.release(a)
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=1).admitted)

    def test_daily_quota_resets_at_window(self):
        lim, clock = limiter(user_scope(tokens_per_day=100), t=10.0)
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=60).admitted)
        d = lim.acquire({"user": "a"}, input_tokens=60)
        self.assertEqual(d.reason, "quota")
        self.assertAlmostEqual(d.retry_after_s, 86390.0)
        clock.t = 86400.0
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=60).admitted)

    def test_input_caps_and_estimate(self):
        lim, _ = limiter({"request": {"max_input_chars": 100, "max_input_tokens": 20}})
        self.assertEqual(lim.acquire({}, input_chars=101).reason, "input-size")
        d = lim.acquire({}, input_chars=81)  # ceil(81/4) = 21 estimated tokens
        self.assertEqual((d.reason, d.estimated, d.input_tokens), ("input-size", True, 21))
        d = lim.acquire({}, input_chars=80)
        self.assertEqual((d.admitted, d.estimated, d.input_tokens), (True, True, 20))
        self.assertEqual(lim.acquire({}, input_tokens=21, input_chars=10).reason, "input-size")

    def test_output_clamp_and_reject(self):
        lim, _ = limiter({"request": {"max_output_tokens": 100}})
        d = lim.acquire({}, input_tokens=1, max_tokens=5000)
        self.assertEqual((d.admitted, d.max_tokens, d.clamped), (True, 100, True))
        d = lim.acquire({}, input_tokens=1, max_tokens=50)
        self.assertEqual((d.max_tokens, d.clamped), (50, False))
        lim, _ = limiter({"request": {"max_output_tokens": 100, "on_oversized_output": "reject"}})
        self.assertEqual(lim.acquire({}, input_tokens=1, max_tokens=101).reason, "output-cap")

    def test_required_and_optional_scopes(self):
        lim, _ = limiter(user_scope(requests_per_min=1))
        self.assertEqual(lim.acquire({}, input_tokens=1).reason, "unidentified")
        lim, _ = limiter({"scopes": [{"name": "user", "field": "user", "required": False, "requests_per_min": 1}]})
        self.assertTrue(all(lim.acquire({}, input_tokens=1).admitted for _ in range(3)))

    def test_rejection_consumes_nothing_and_global_applies(self):
        lim, _ = limiter({**user_scope(requests_per_min=10, burst_requests=2),
                          "global": {"requests_per_min": 3, "burst_requests": 3}})
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        self.assertTrue(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        self.assertEqual(lim.acquire({"user": "a"}, input_tokens=1).reason, "rate")  # user, not global
        self.assertTrue(lim.acquire({"user": "b"}, input_tokens=1).admitted)  # global had 1 left
        d = lim.acquire({"user": "c"}, input_tokens=1)
        self.assertEqual((d.reason, d.scope), ("rate", "global"))

    def test_bad_arguments(self):
        lim, _ = limiter({})
        for kwargs in ({}, {"input_tokens": True}, {"input_tokens": -1}, {"input_tokens": 1.5},
                       {"input_tokens": 1, "max_tokens": "9"}):
            with self.assertRaises(ls.InputError):
                lim.acquire({}, **kwargs)
        lim, _ = limiter(user_scope(requests_per_min=1))
        with self.assertRaises(ls.InputError):
            lim.acquire({"user": ["x"]}, input_tokens=1)
        with self.assertRaises(ls.InputError):
            lim.acquire({"user": "x" * 300}, input_tokens=1)

    def test_thread_safety(self):
        lim, _ = limiter(user_scope(requests_per_min=1, burst_requests=100, max_concurrent=1000))
        results = []

        def worker():
            for _ in range(50):
                results.append(lim.acquire({"user": "a"}, input_tokens=1).admitted)
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(sum(results), 100)

    def test_prune_drops_idle_state(self):
        lim, clock = limiter(user_scope(requests_per_min=60, burst_requests=1))
        d = lim.acquire({"user": "a"}, input_tokens=1)
        self.assertEqual(lim.prune(), 0)  # in flight
        lim.release(d)
        clock.t = 5.0
        self.assertEqual(lim.prune(), 1)


class PolicyValidationTests(unittest.TestCase):
    def test_rejects_bad_policies(self):
        bad = [
            [], {"scope": []}, {"request": {"max_output_token": 5}}, {"request": {"max_output_tokens": 0}},
            {"request": {"max_output_tokens": True}}, {"request": {"max_output_tokens": 1.5}},
            {"request": {"on_oversized_output": "truncate"}}, {"scopes": {}},
            {"scopes": [{"name": "User", "field": "u"}]}, {"scopes": [{"name": "global", "field": "u"}]},
            {"scopes": [{"name": "u", "field": ""}]}, {"scopes": [{"name": "u", "field": "u", "required": 1}]},
            {"scopes": [{"name": "u", "field": "u"}, {"name": "u", "field": "v"}]},
            {"scopes": [{"name": "u", "field": "u", "burst_requests": 5}]},
            {"scopes": [{"name": "u", "field": "u", "requests_per_min": 5, "burst_requests": 0.5}]},
            {"scopes": [{"name": "u", "field": "u", "requests_per_min": float("inf")}]},
            {"scopes": [{"name": "u", "field": "u", "max_concurrent": 2.0}]},
            {"global": {"field": "x"}}, {"global": []},
        ]
        for doc in bad:
            with self.subTest(doc=doc), self.assertRaises(ls.InputError):
                ls.load_policy(doc)

    def test_comments_and_defaults(self):
        p = ls.load_policy({"_note": "x", "scopes": [{"name": "u", "field": "u", "_why": "y",
                                                      "requests_per_min": 0.5, "tokens_per_min": 100}]})
        sc = p.scopes[0]
        self.assertEqual((sc.burst_requests, sc.burst_tokens), (1, 100))
        self.assertTrue(sc.required)
        self.assertEqual(p.on_oversized_output, "clamp")


class LintTests(unittest.TestCase):
    def rules(self, doc):
        return {(f.severity, f.rule) for f in ls.lint_policy(ls.load_policy(doc))}

    def test_example_policy_is_clean(self):
        rc, out, _ = run(["lint", "--policy", str(UC / "assets/policy.example.json"), "--fail-on", "low"])
        self.assertEqual(rc, 0, out)

    def test_weak_policy(self):
        rules = self.rules(json.loads((UC / "assets/policy.weak.example.json").read_text(encoding="utf-8")))
        for expected in [("high", "no-identity-scope"), ("high", "no-input-cap"), ("high", "no-output-cap"),
                         ("medium", "no-concurrency")]:
            self.assertIn(expected, rules)
        rc, out, _ = run(["lint", "--policy", str(UC / "assets/policy.weak.example.json"), "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["failing"], 4)
        rc, _, _ = run(["lint", "--policy", str(UC / "assets/policy.weak.example.json"), "--fail-on", "high"])
        self.assertEqual(rc, 1)

    def test_empty_policy(self):
        rules = self.rules({})
        self.assertIn(("high", "no-identity-scope"), rules)
        self.assertIn(("low", "no-global"), rules)

    def test_inconsistent_limits(self):
        doc = {"request": {"max_input_tokens": 8000, "max_output_tokens": 4000},
               "scopes": [{"name": "user", "field": "user", "requests_per_min": 100, "tokens_per_min": 10000,
                           "burst_tokens": 5000, "max_concurrent": 50, "tokens_per_day": 4000},
                          {"name": "ip", "field": "ip", "required": False, "max_concurrent": 5}],
               "global": {"requests_per_min": 100}}
        rules = self.rules(doc)
        for expected in [("high", "request-exceeds-token-burst"), ("medium", "request-exceeds-quota"),
                         ("low", "burst-exceeds-quota"), ("medium", "scope-exceeds-global"),
                         ("high", "no-scope-rate"), ("medium", "optional-scope"), ("low", "no-char-cap")]:
            self.assertIn(expected, rules)
        self.assertNotIn(("medium", "no-token-rate"), rules)

    def test_char_cap_used_when_no_token_cap(self):
        doc = {"request": {"max_input_chars": 4000, "max_output_tokens": 100},
               "scopes": [{"name": "u", "field": "u", "tokens_per_min": 1000, "burst_tokens": 1000}]}
        self.assertIn(("high", "request-exceeds-token-burst"), self.rules(doc))  # 1000 + 100 > 1000


class SimulatorTests(unittest.TestCase):
    def write(self, text, suffix=".jsonl"):
        f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8")
        f.write(text)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def sim(self, policy, lines, *extra):
        p = self.write(json.dumps(policy), ".json")
        log = self.write("\n".join(json.dumps(x) for x in lines) + "\n")
        return run(["simulate", "--policy", p, "--log", log, "--json", *extra])

    def test_example_assets(self):
        args = ["simulate", "--policy", str(UC / "assets/policy.example.json"),
                "--log", str(UC / "assets/requests.attack.example.jsonl"), "--json",
                "--must-admit", "user=alice", "--must-admit", "user=bob", "--must-admit", "user=carol",
                "--max-admitted-tokens", "200000"]
        rc, out, err = run(args)
        self.assertEqual(rc, 0, err)
        rep = json.loads(out)
        users = rep["by_field"]["user"]
        for name in ("alice", "bob", "carol"):
            self.assertEqual(users[name]["rejected"], 0)
            self.assertEqual(users[name]["admitted"], users[name]["requests"])
        self.assertGreater(users["mallory"]["rejected_by_reason"]["token-rate"], 300)
        self.assertEqual(users["eve"]["rejected_by_reason"]["input-size"], 15)
        self.assertIn("concurrency", users["eve"]["rejected_by_reason"])
        self.assertEqual(users["eve"]["output_clamped"], users["eve"]["admitted"])
        self.assertEqual(rep["top_offenders"][0]["value"], "203.0.113.66")
        self.assertEqual(rep["estimated_input_requests"], 15)
        rc2, out2, _ = run(args)
        self.assertEqual(out, out2, "output must be deterministic")
        rc, text, _ = run(args[:5])
        self.assertEqual(rc, 0)
        self.assertIn("ESTIMATES", text)

    def test_weak_policy_fails_budget(self):
        rc, out, _ = run(["simulate", "--policy", str(UC / "assets/policy.weak.example.json"),
                          "--log", str(UC / "assets/requests.attack.example.jsonl"), "--per", "user",
                          "--max-admitted-tokens", "200000", "--must-admit", "user=alice"])
        self.assertEqual(rc, 1)
        self.assertIn("FAIL user=mallory", out)
        self.assertIn("FAIL user=eve", out)
        self.assertNotIn("FAIL user=alice", out)

    def test_concurrency_from_durations_and_time_order(self):
        policy = user_scope(max_concurrent=1)
        lines = [{"ts": 10, "user": "a", "input_tokens": 1, "duration_ms": 5000},
                 {"ts": 0, "user": "a", "input_tokens": 1, "duration_ms": 10000},   # first in time
                 {"ts": 12, "user": "a", "input_tokens": 1}]
        rc, out, _ = self.sim(policy, lines)
        row = json.loads(out)["by_field"]["user"]["a"]
        # t=0 holds until 10; t=10 is admitted after the release at 10; t=12 hits the slot held until 15
        self.assertEqual((row["admitted"], row["rejected_by_reason"]), (2, {"concurrency": 1}))
        self.assertEqual(row["peak_concurrent"], 1)

    def test_peaks_and_assertions(self):
        policy = user_scope(requests_per_min=100)
        lines = [{"ts": f"2026-12-01T00:00:{s:02d}Z", "user": "a", "input_tokens": 10} for s in range(0, 50, 5)]
        lines.append({"ts": "2026-12-01T00:01:30Z", "user": "a", "input_tokens": 10})
        rc, out, _ = self.sim(policy, lines, "--max-admitted-requests", "10")
        rep = json.loads(out)
        self.assertEqual(rc, 1)
        row = rep["by_field"]["user"]["a"]
        self.assertEqual((row["admitted"], row["peak_requests_per_min"], row["peak_tokens_per_min"]), (11, 10, 100))
        self.assertEqual(len(rep["assertions"]["failures"]), 1)

    def test_must_admit_reports_rejections(self):
        rc, out, _ = self.sim(user_scope(requests_per_min=1),
                              [{"ts": 0, "user": "a", "input_tokens": 1}, {"ts": 1, "user": "a", "input_tokens": 1}],
                              "--must-admit", "user=a")
        self.assertEqual(rc, 1)
        self.assertIn("rate 1", json.loads(out)["assertions"]["failures"][0])

    def test_input_errors(self):
        policy = user_scope(requests_per_min=1)
        cases = [
            ([{"ts": 0, "user": "a"}], ()),                                      # no input size
            ([{"ts": "yesterday", "user": "a", "input_tokens": 1}], ()),
            ([{"ts": 0, "user": "a", "input_tokens": 1}, {"ts": "2026-12-01T00:00:00Z", "input_tokens": 1}], ()),
            ([{"ts": 0, "user": True, "input_tokens": 1}], ()),
            ([{"ts": 0, "user": "a", "input_tokens": 1, "duration_ms": -1}], ()),
            ([{"ts": 0, "user": "a", "input_tokens": 1, "max_tokens": 1.5}], ()),
            ([{"ts": 0, "user": "a", "input_tokens": 1}], ("--must-admit", "user=zed")),
            ([{"ts": 0, "user": "a", "input_tokens": 1}], ("--must-admit", "team=a")),
            ([{"ts": 0, "user": "a", "input_tokens": 1}], ("--max-admitted-tokens", "-1")),
            ([], ()),
        ]
        for lines, extra in cases:
            with self.subTest(lines=lines, extra=extra):
                rc, _, err = self.sim(policy, lines, *extra)
                self.assertEqual(rc, 2, err)
                self.assertTrue(err.startswith("error:"))
        rc, _, _ = self.sim({}, [{"ts": 0, "input_tokens": 1}], "--max-admitted-tokens", "5")
        self.assertEqual(rc, 2)  # no identity fields to assert on
        bad_json = self.write("{not json}\n")
        p = self.write(json.dumps(policy), ".json")
        self.assertEqual(run(["simulate", "--policy", p, "--log", bad_json])[0], 2)
        self.assertEqual(run(["simulate", "--policy", p, "--log", str(UC / "missing.jsonl")])[0], 2)
        self.assertEqual(run(["lint", "--policy", self.write("[1]", ".json")])[0], 2)
        self.assertEqual(run(["lint"])[0], 2)
        self.assertEqual(run([])[0], 2)

    def test_control_characters_are_not_printed(self):
        rc, out, _ = run(["simulate", "--policy", self.write(json.dumps(user_scope(requests_per_min=1)), ".json"),
                          "--log", self.write(json.dumps({"ts": 0, "user": "a\u001b[31mb", "input_tokens": 1}))])
        self.assertEqual(rc, 0)
        self.assertNotIn("\u001b", out)


if __name__ == "__main__":
    unittest.main()
