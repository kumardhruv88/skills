"""Tests for scripts shipped in the eval skills."""

from __future__ import annotations

import importlib.util
import io
import json
import math
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vg = load("skills/09-evals/golden-dataset-curation/scripts/validate_golden.py", "validate_golden")
jm = load("skills/09-evals/llm-as-judge-calibration/scripts/judge_metrics.py", "judge_metrics")


def lines(*rows):
    return [json.dumps(r) for r in rows]


class ValidateGoldenTests(unittest.TestCase):
    def test_shipped_examples_have_no_errors(self):
        g = REPO / "skills/09-evals/golden-dataset-curation/assets/golden.example.jsonl"
        self.assertEqual(vg.validate(g.read_text(encoding="utf-8").splitlines())[0], [])
        r = REPO / "skills/08-rag/rag-golden-dataset/assets"
        corpus = {json.loads(l)["id"] for l in (r / "corpus.example.jsonl").read_text(encoding="utf-8").splitlines()}
        errs, _w, _s = vg.validate((r / "rag-golden.example.jsonl").read_text(encoding="utf-8").splitlines(),
                                   rag=True, corpus_ids=corpus)
        self.assertEqual(errs, [])

    def test_missing_fields_duplicates_and_bad_json(self):
        errs, _w, _s = vg.validate(lines({"id": "a", "input": "hi", "expected": "x"},
                                         {"id": "a", "input": "other", "expected": "y"},
                                         {"id": "b", "input": ""}) + ["{not json"])
        text = "\n".join(errs)
        self.assertIn("duplicate id 'a'", text)
        self.assertIn("missing or empty 'input'", text)
        self.assertIn("invalid JSON", text)

    def test_split_leakage_and_exact_duplicates(self):
        errs, _w, _s = vg.validate(lines({"id": "1", "input": "How long is shipping?", "split": "dev", "expected": "x"},
                                         {"id": "2", "input": "how long is SHIPPING", "split": "test", "expected": "x"}))
        self.assertTrue(any("leakage" in e for e in errs))

    def test_near_duplicate_and_pii_warnings(self):
        _e, warns, _s = vg.validate(lines(
            {"id": "1", "input": "what time do friday club sessions start please", "expected": "7pm"},
            {"id": "2", "input": "what time do friday club sessions start", "expected": "Email jane.doe@gmail.com"},
            {"id": "3", "input": "card 4111 1111 1111 1111", "expected": "x"},
            {"id": "4", "input": "contact me at bob@club.example", "expected": "x"}), near_dup=0.7)
        text = "\n".join(warns)
        self.assertIn("near-duplicate", text)
        self.assertIn("possible PII (email)", text)
        self.assertIn("possible PII (card-number)", text)
        self.assertFalse(any("id='4'" in w and "PII" in w for w in warns))

    def test_rag_rules(self):
        errs, warns, _s = vg.validate(lines(
            {"id": "1", "input": "q1", "expected": "a"},
            {"id": "2", "input": "q2", "expected": "a", "relevant_doc_ids": ["nope"]},
            {"id": "3", "input": "q3", "expected": "The moon is cheese", "reference_contexts": ["Refunds within 30 days"],
             "relevant_doc_ids": ["d1"]}), rag=True, corpus_ids={"d1"})
        text = "\n".join(errs)
        self.assertIn("needs reference_contexts or relevant_doc_ids", text)
        self.assertIn("not in corpus", text)
        self.assertTrue(any("grounded" in w for w in warns))
        self.assertTrue(any("no unanswerable cases" in w for w in warns))


class JudgeMetricsTests(unittest.TestCase):
    def test_perfect_judge(self):
        rows = [{"human": "pass", "judge": "pass"}] * 7 + [{"human": "fail", "judge": "fail"}] * 3
        r = jm.analyse(rows, b=200)
        self.assertEqual((r["agreement"]["tpr"], r["agreement"]["tnr"]), (1.0, 1.0))
        self.assertAlmostEqual(r["corrected_pass_rate"], 0.7)
        self.assertAlmostEqual(r["agreement"]["kappa"], 1.0)

    def test_rogan_gladen_formula(self):
        self.assertAlmostEqual(jm.corrected(0.767, 0.974, 0.643), (0.767 + 0.643 - 1) / (0.974 + 0.643 - 1))
        self.assertEqual(jm.corrected(0.99, 0.9, 0.9), 1.0)   # clipped
        self.assertEqual(jm.corrected(0.01, 0.9, 0.9), 0.0)
        self.assertTrue(math.isnan(jm.corrected(0.5, 0.5, 0.5)))  # random judge

    def test_wilson_interval(self):
        lo, hi = jm.wilson(80, 100)
        self.assertAlmostEqual(lo, 0.711, places=2)
        self.assertAlmostEqual(hi, 0.866, places=2)

    def test_example_recovers_truth_within_ci(self):
        a = REPO / "skills/09-evals/llm-as-judge-calibration/assets"
        r = jm.analyse(jm.read_rows(a / "calibration.example.jsonl"), jm.read_rows(a / "judged-run.example.jsonl"),
                       b=500, seed=1)
        lo, hi = r["corrected_ci95_bootstrap"]
        self.assertLess(lo, 0.70)
        self.assertGreater(hi, 0.70)
        self.assertGreater(r["raw_pass_rate"], r["corrected_pass_rate"])

    def test_cli_rejects_random_judge_and_bad_labels(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.csv"
            p.write_text("human,judge\npass,pass\npass,fail\nfail,pass\nfail,fail\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(jm.main(["--labels", str(p), "--bootstrap", "50"]), 1)
            p.write_text("human,judge\nmaybe,pass\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()), unittest.mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(jm.main(["--labels", str(p)]), 2)


if __name__ == "__main__":
    unittest.main()
