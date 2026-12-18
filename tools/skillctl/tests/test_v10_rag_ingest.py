"""Tests for the v1.0 RAG ingestion skills:
skills/08-rag/document-parsing-and-chunking/scripts/chunk_audit.py
skills/08-rag/embedding-model-selection/scripts/embed_eval.py
skills/08-rag/embedding-model-selection/assets/embed_with_sentence_transformers.py (dry-run only)
"""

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
CHUNK = REPO / "skills/08-rag/document-parsing-and-chunking"
EMB = REPO / "skills/08-rag/embedding-model-selection"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ca = load("chunk_audit", CHUNK / "scripts/chunk_audit.py")
ee = load("embed_eval", EMB / "scripts/embed_eval.py")
est = load("embed_with_sentence_transformers", EMB / "assets/embed_with_sentence_transformers.py")

REQ = "metadata.section_path,metadata.tenant_id,metadata.acl_principals"


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


def write_jsonl(d, name, rows):
    p = Path(d) / name
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return str(p)


class TokenEstimates(unittest.TestCase):
    def test_estimates(self):
        self.assertEqual(ca.wordpiece_estimate("The cat sat."), 4)
        self.assertEqual(ca.wordpiece_estimate("internationalisation"), 5)
        self.assertEqual(ca.wordpiece_estimate("东京大学"), 4)
        self.assertEqual(ca.chars4_estimate("abcdefgh"), 2)


class ChunkAudit(unittest.TestCase):
    def test_bad_example_finds_every_defect(self):
        rc, out, _ = run(ca, ["audit", str(CHUNK / "assets/chunks.bad.example.jsonl"), "--target-tokens", "80",
                              "--require", REQ, "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        ex = r["examples"]
        expect = {"orphan_heading": "bad-003", "trailing_heading": "bad-004", "broken_table": "bad-006",
                  "split_code_block": "bad-007", "duplicate": "bad-010", "near_duplicate": "bad-011",
                  "hyphenation_artifact": "bad-002", "encoding_artifact": "bad-012", "nonprintable_chars": "bad-014",
                  "missing_metadata": "bad-012", "duplicate_id": "bad-014", "too_small": "bad-013",
                  "too_large": "bad-014", "mid_sentence_start": "bad-002", "mid_sentence_end": "bad-001",
                  "repeated_header_footer": "bad-001"}
        for issue, cid in expect.items():
            with self.subTest(issue=issue):
                self.assertIn(cid, ex.get(issue, []))
        self.assertNotIn("bad-005", ex["broken_table"])  # has its header separator
        self.assertEqual(r["repeated_lines"], {"club-handbook-pdf": ["club handbook - page # of #"]})
        self.assertFalse(r["pass"])
        self.assertIn("approximate", r["token_estimate_note"])

    def test_reference_chunker_output_passes_audit(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "chunks.jsonl")
            rc, so, _ = run(ca, ["chunk", str(CHUNK / "assets/handbook.example.md"), "--doc-id", "club-handbook",
                                 "--target-tokens", "80", "--overlap-tokens", "20", "--out", out, "--json",
                                 "--meta-json", '{"tenant_id": "club", "acl_principals": ["group:members"]}'])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(so)["chunks"], 13)
            chunks = [json.loads(x) for x in Path(out).read_text(encoding="utf-8").splitlines()]
            code = [c for c in chunks if c["metadata"]["has_code"]]
            self.assertEqual(len(code), 1)
            self.assertEqual(code[0]["text"].count("```"), 2)  # fenced block kept whole
            table = [c for c in chunks if c["metadata"]["has_table"]]
            self.assertEqual(len(table), 1)
            self.assertIn("| Social |", table[0]["text"])
            self.assertEqual(table[0]["metadata"]["section_path"], ["Club Handbook", "Bookings and fees", "Fee table"])
            self.assertEqual(chunks[0]["metadata"]["tenant_id"], "club")
            # overlap: consecutive Refunds chunks share a whole sentence
            ref = [c["text"] for c in chunks if c["metadata"]["section_path"] == ["Club Handbook", "Refunds"]]
            self.assertGreater(len(ref), 1)
            self.assertTrue(ref[1].startswith("Requests go to the treasurer"))
            self.assertIn("Requests go to the treasurer", ref[0])
            rc, so, _ = run(ca, ["audit", out, "--target-tokens", "80", "--require", REQ, "--json"])
            self.assertEqual(rc, 0, so)
            self.assertEqual(json.loads(so)["issues"], {})

    def test_large_table_split_repeats_header_and_code_never_split(self):
        rows = "\n".join(f"| item {i} | {i * 3} pounds | available in every branch |" for i in range(60))
        code = "```python\n" + "\n".join(f"x{i} = compute_value({i})" for i in range(80)) + "\n```"
        doc = f"# T\n\n## Prices\n\n| Item | Price | Note |\n|---|---|---|\n{rows}\n\n## Code\n\n{code}\n"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "doc.md"
            p.write_text(doc, encoding="utf-8")
            rc, so, _ = run(ca, ["chunk", str(p), "--doc-id", "t", "--target-tokens", "100"])
            self.assertEqual(rc, 0)
            chunks = [json.loads(x) for x in so.splitlines()]
            tables = [c for c in chunks if c["metadata"]["has_table"]]
            self.assertGreater(len(tables), 2)
            for c in tables:
                self.assertTrue(c["text"].startswith("| Item | Price | Note |\n|---|---|---|"))
            codes = [c for c in chunks if c["metadata"]["has_code"]]
            self.assertEqual(len(codes), 1)
            self.assertTrue(codes[0]["metadata"]["oversize"])
            out = write_jsonl(d, "c.jsonl", chunks)
            r = json.loads(run(ca, ["audit", out, "--target-tokens", "100", "--json"])[1])
            self.assertNotIn("broken_table", r["issues"])
            self.assertNotIn("split_code_block", r["issues"])

    def test_prepend_header(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.md"
            p.write_text("# Guide\n\n## Setup\n\nInstall the tool. Run it once.\n", encoding="utf-8")
            rc, so, _ = run(ca, ["chunk", str(p), "--doc-id", "g", "--prepend-header"])
            self.assertEqual(rc, 0)
            c = json.loads(so.splitlines()[0])
            self.assertTrue(c["text"].startswith("Guide > Setup\n\n"))
            self.assertEqual(c["metadata"]["context_header"], "Guide > Setup")

    def test_meta_file(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "meta.json"
            m.write_text('{"tenant_id": "club", "acl_principals": ["group:members"]}', encoding="utf-8")
            doc = str(CHUNK / "assets/handbook.example.md")
            rc, so, _ = run(ca, ["chunk", doc, "--doc-id", "h", "--meta-file", str(m)])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(so.splitlines()[0])["metadata"]["acl_principals"], ["group:members"])
            self.assertEqual(run(ca, ["chunk", doc, "--doc-id", "h", "--meta-file", str(m),
                                      "--meta-json", '{"a": 1}'])[0], 2)
            self.assertEqual(run(ca, ["chunk", doc, "--doc-id", "h", "--meta-file", str(Path(d) / "no.json")])[0], 2)

    def test_input_errors(self):
        with tempfile.TemporaryDirectory() as d:
            bad_rows = [
                [{"id": 1, "doc_id": "d", "text": "x"}],
                [{"id": "a", "doc_id": "d"}],
                [{"id": "a", "doc_id": "d", "text": "x", "metadata": []}],
                [],
            ]
            for rows in bad_rows:
                with self.subTest(rows=rows):
                    self.assertEqual(run(ca, ["audit", write_jsonl(d, "x.jsonl", rows)])[0], 2)
            p = Path(d) / "nan.jsonl"
            p.write_text('{"id": "a", "doc_id": "d", "text": "x", "metadata": {"s": NaN}}\n', encoding="utf-8")
            self.assertEqual(run(ca, ["audit", str(p)])[0], 2)
            ok = write_jsonl(d, "ok.jsonl", [{"id": "a", "doc_id": "d", "text": "A full sentence here."}])
            for argv in (["audit", ok, "--require", "metadata..x"], ["audit", ok, "--near-dup", "1.5"],
                         ["audit", ok, "--target-tokens", "0"], ["audit", ok, "--min-tokens", "500"],
                         ["chunk", ok, "--doc-id", "x", "--overlap-tokens", "500"],
                         ["chunk", ok, "--doc-id", "x", "--meta-json", "[1]"],
                         ["chunk", "missing.md", "--doc-id", "x"], ["audit", "missing.jsonl"], ["nope"]):
                with self.subTest(argv=argv):
                    self.assertEqual(run(ca, argv)[0], 2)
        self.assertEqual(run(ca, ["--help"])[0], 0)


EX = [str(EMB / "assets/queries.example.jsonl"), str(EMB / "assets/qrels.example.jsonl")]
MA = ["--model", "model-a", str(EMB / "assets/synthetic/model-a.queries.jsonl"),
      str(EMB / "assets/synthetic/model-a.docs.jsonl")]
MB = ["--model", "model-b", str(EMB / "assets/synthetic/model-b.queries.jsonl"),
      str(EMB / "assets/synthetic/model-b.docs.jsonl")]


class EmbedEval(unittest.TestCase):
    def ex(self, *extra):
        return ["--queries", EX[0], "--qrels", EX[1], *MA, *MB, "--json", *extra]

    def test_metrics_reference(self):
        m = ee.metrics_for(["x", "a", "b"], {"a": 2.0, "b": 1.0}, [1, 2])
        self.assertEqual(m["recall@1"], 0.0)
        self.assertEqual(m["recall@2"], 0.5)
        self.assertEqual(m["mrr@10"], 0.5)
        ideal = 3 + 1 / 1.5849625007211562
        got = 3 / 1.5849625007211562 + 1 / 2
        self.assertAlmostEqual(m["ndcg@10"], got / ideal, places=9)

    def test_example(self):
        rc, out, _ = run(ee, self.ex())
        self.assertEqual(rc, 0)
        r = json.loads(out)
        by = {m["model"]: m for m in r["models"]}
        self.assertEqual(r["languages"], ["de", "en"])
        self.assertGreater(by["model-b"]["by_lang"]["de"]["ndcg@10"]["mean"],
                           by["model-a"]["by_lang"]["de"]["ndcg@10"]["mean"])
        comp = r["comparisons"][0]
        self.assertEqual((comp["baseline"], comp["model"]), ("model-a", "model-b"))
        self.assertFalse(comp["overall"]["significant"])
        self.assertTrue(comp["by_lang"]["de"]["significant"])
        self.assertGreater(comp["by_lang"]["de"]["ci"][0], 0)
        self.assertEqual(by["model-b"]["storage_per_million"]["float32_mb"], 32.0)
        self.assertEqual(by["model-b"]["storage_per_million"]["binary_mb"], 1.0)
        self.assertEqual(by["model-a"]["vector_checks"]["docs"]["unit_norm_share"], 1.0)
        self.assertTrue(any("8 scored queries" in w for w in r["warnings"]))
        self.assertEqual(run(ee, self.ex())[1], out)  # deterministic bootstrap

    def test_variants_compare_against_parent(self):
        r = json.loads(run(ee, self.ex("--truncate", "4", "--binary"))[1])
        names = [m["model"] for m in r["models"]]
        self.assertEqual(names, ["model-a", "model-a@bin", "model-b", "model-b@4", "model-b@bin"])
        pairs = {(c["baseline"], c["model"]) for c in r["comparisons"]}
        self.assertIn(("model-b", "model-b@4"), pairs)
        self.assertIn(("model-a", "model-b"), pairs)
        self.assertTrue(any("--truncate 4" in w for w in r["warnings"]))

    def test_gate(self):
        self.assertEqual(run(ee, self.ex("--min-ndcg", "0.9", "--gate", "model-b"))[0], 0)
        rc, out, _ = run(ee, self.ex("--min-ndcg", "0.9"))
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out)["gate"]["pass"])
        self.assertEqual(run(ee, self.ex("--min-ndcg", "0.9", "--gate", "nope"))[0], 2)

    def test_golden_format(self):
        with tempfile.TemporaryDirectory() as d:
            g = write_jsonl(d, "g.jsonl", [
                {"id": "q-en-1", "input": "x", "relevant_doc_ids": ["refunds-en"], "answerable": True, "lang": "en"},
                {"id": "q-de-1", "input": "y", "relevant_doc_ids": ["refunds-de"], "lang": "de"},
                {"id": "u", "input": "z", "answerable": False}])
            rc, out, _ = run(ee, ["--golden", g, *MB, "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)["queries_scored"], 2)

    def test_vector_problems(self):
        with tempfile.TemporaryDirectory() as d:
            q = write_jsonl(d, "q.jsonl", [{"qid": "q1"}, {"qid": "q2"}])
            qr = write_jsonl(d, "r.jsonl", [{"qid": "q1", "doc_id": "d1", "relevance": 1},
                                            {"qid": "q2", "doc_id": "d9", "relevance": 1}])
            qv = write_jsonl(d, "qv.jsonl", [{"id": "q1", "vector": [3, 4]}, {"id": "q2", "vector": [1, 0]}])
            dv = write_jsonl(d, "dv.jsonl", [{"id": "d1", "vector": [3, 4]}, {"id": "d2", "vector": [0, 1]}])
            rc, out, _ = run(ee, ["--queries", q, "--qrels", qr, "--model", "m", qv, dv, "--json"])
            self.assertEqual(rc, 0)
            w = " ".join(json.loads(out)["warnings"])
            self.assertIn("not all unit-normalised", w)
            self.assertIn("have no vector", w)
            cases = [
                [{"id": "d1", "vector": [1, 0]}, {"id": "d2", "vector": [1, 0, 0]}],
                [{"id": "d1", "vector": [True, 0]}],
                [{"id": "d1", "vector": []}],
                [{"id": "d1", "vector": [1, 0]}, {"id": "d1", "vector": [0, 1]}],
                [{"id": "d1", "vector": [1, 0, 0]}],  # query dim 2 != doc dim 3
            ]
            for rows in cases:
                with self.subTest(rows=rows):
                    bad = write_jsonl(d, "bad.jsonl", rows)
                    self.assertEqual(run(ee, ["--queries", q, "--qrels", qr, "--model", "m", qv, bad])[0], 2)
            nan = Path(d) / "nan.jsonl"
            nan.write_text('{"id": "d1", "vector": [NaN, 1]}\n', encoding="utf-8")
            self.assertEqual(run(ee, ["--queries", q, "--qrels", qr, "--model", "m", qv, str(nan)])[0], 2)
            short_q = write_jsonl(d, "sq.jsonl", [{"id": "q1", "vector": [1, 0]}])
            self.assertEqual(run(ee, ["--queries", q, "--qrels", qr, "--model", "m", short_q, dv])[0], 2)
            badrel = write_jsonl(d, "br.jsonl", [{"qid": "q1", "doc_id": "d1", "relevance": True}])
            self.assertEqual(run(ee, ["--queries", q, "--qrels", badrel, "--model", "m", qv, dv])[0], 2)
            self.assertEqual(run(ee, ["--queries", q, "--qrels", qr, "--model", "m", qv, dv, "--max-ops", "1"])[0], 2)

    def test_usage_errors(self):
        for argv in (["--queries", EX[0], *MA], ["--queries", EX[0], "--qrels", EX[1], "--golden", EX[0], *MA],
                     ["--queries", EX[0], "--qrels", EX[1], *MA, "--k", "0"],
                     ["--queries", EX[0], "--qrels", EX[1], *MA, "--ci", "1.5"],
                     ["--queries", EX[0], "--qrels", EX[1], *MA, "--min-ndcg", "2"],
                     ["--queries", EX[0], "--qrels", EX[1], *MA, *MA],
                     ["--queries", EX[0], "--qrels", EX[1]]):
            with self.subTest(argv=argv):
                self.assertEqual(run(ee, argv)[0], 2)
        self.assertEqual(run(ee, ["--help"])[0], 0)


class SentenceTransformersHelper(unittest.TestCase):
    def test_dry_run_without_dependencies(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "v.jsonl"
            rc, so, _ = run(est, ["--model", "intfloat/multilingual-e5-large", "--input", EX[0], "--id-field", "qid",
                                  "--prefix", "query: ", "--out", str(out), "--dry-run"])
            self.assertEqual(rc, 0)
            plan = json.loads(so)
            self.assertEqual(plan["rows"], 8)
            self.assertTrue(plan["first_input"].startswith("query: "))
            self.assertFalse(out.exists())

    def test_helper_errors(self):
        base = ["--model", "m", "--input", EX[0], "--out", "x.jsonl", "--dry-run"]
        self.assertEqual(run(est, base)[0], 2)  # default id field 'id' missing in queries file
        self.assertEqual(run(est, base + ["--id-field", "qid", "--prefix", "q: ", "--prompt-name", "query"])[0], 2)
        self.assertEqual(run(est, base + ["--id-field", "qid", "--batch-size", "0"])[0], 2)
        self.assertEqual(run(est, ["--model", "m"])[0], 2)


if __name__ == "__main__":
    unittest.main()
