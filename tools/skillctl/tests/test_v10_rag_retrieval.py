"""Tests for the 08-rag scripts: hybrid-retrieval/hybrid.py, rag-evaluation/rag_eval.py,
rag-failure-triage/rag_triage.py."""

from __future__ import annotations

import importlib.util
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RAG = REPO / "skills/08-rag"
HYB = RAG / "hybrid-retrieval"
EVA = RAG / "rag-evaluation"
TRI = RAG / "rag-failure-triage"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


hy = load("rag_hybrid", HYB / "scripts/hybrid.py")
ev = load("rag_eval", EVA / "scripts/rag_eval.py")
tr = load("rag_triage", TRI / "scripts/rag_triage.py")
GOLDEN = str(EVA / "assets/golden.example.jsonl")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


class TmpMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8", newline="\n")
        return str(p)

    def jsonl(self, name, rows):
        return self.write(name, "".join(json.dumps(r) + "\n" for r in rows))


# ---------------------------------------------------------------- hybrid.py

class Bm25AndMetrics(unittest.TestCase):
    def test_tokenizer_unicode_and_stopwords(self):
        self.assertEqual(hy.tokenize("Café ÜBER_x 0x80070005, PRN-3A"), ["café", "über", "x", "0x80070005", "prn", "3a"])
        self.assertEqual(hy.tokenize("the VPN is down", hy.STOPWORDS["english"]), ["vpn", "down"])

    def test_bm25_hand_calculation(self):
        index = hy.BM25({"d1": "a b", "d2": "b c c", "d3": "d"})
        # N=3, n(c)=1, avgdl=2, |d2|=3, f=2, k1=1.2, b=0.75
        idf = math.log(1 + (3 - 1 + 0.5) / (1 + 0.5))
        expected = idf * 2 * 2.2 / (2 + 1.2 * (1 - 0.75 + 0.75 * 3 / 2))
        self.assertAlmostEqual(index.score("c", "d2"), expected, places=9)
        self.assertAlmostEqual(expected, 1.182367, places=5)
        self.assertEqual(index.score("c", "d1"), 0.0)
        self.assertEqual([d for d, _ in index.search("b c", 10)], ["d2", "d1"])
        self.assertEqual(index.score("c c c", "d2"), index.score("c", "d2"))  # distinct query terms

    def test_ndcg_mrr_recall_hand(self):
        ranked, rel = ["x", "r1", "y", "r2"], {"r1": 1, "r2": 1}
        self.assertAlmostEqual(hy.ndcg_at(ranked, rel, 10), (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3)))
        self.assertAlmostEqual(hy.ndcg_at(ranked, rel, 10), 0.650921, places=5)
        self.assertEqual(hy.mrr_at(ranked, rel), 0.5)
        self.assertEqual(hy.recall_at(ranked, rel, 2), 0.5)
        self.assertEqual(hy.ndcg_at(["r1", "r2"], {"r1": 1, "r2": 1}, 10), 1.0)
        # graded relevance: the better document first scores higher
        self.assertGreater(hy.ndcg_at(["a", "b"], {"a": 2, "b": 1}), hy.ndcg_at(["b", "a"], {"a": 2, "b": 1}))

    def test_rrf_and_minmax_hand(self):
        a = {"q": [("d1", 10.0), ("d2", 5.0)]}
        b = {"q": [("d2", 0.9), ("d3", 0.1)]}
        rrf = dict(hy.fuse([a, b], "rrf")["q"])
        self.assertAlmostEqual(rrf["d2"], 1 / 61 + 1 / 62)
        self.assertAlmostEqual(rrf["d1"], 1 / 61)
        self.assertEqual([d for d, _ in hy.fuse([a, b], "rrf")["q"]], ["d2", "d1", "d3"])
        mm = dict(hy.fuse([a, b], "minmax", [0.3, 0.7])["q"])
        self.assertAlmostEqual(mm["d1"], 0.3)
        self.assertAlmostEqual(mm["d2"], 0.7)
        self.assertAlmostEqual(mm["d3"], 0.0)
        z = dict(hy.fuse([a, b], "zscore")["q"])
        self.assertAlmostEqual(z["d1"], 1 + -1)  # z(d1)=+1 in A, missing in B -> B's lowest z (-1)
        with self.assertRaises(hy.InputError):
            hy.fuse([a], "rrf")
        with self.assertRaises(hy.InputError):
            hy.fuse([a, b], "minmax", [1.0])


class HybridCli(TmpMixin, unittest.TestCase):
    def test_example_fusion_beats_both(self):
        bm = str(self.dir / "bm25.run")
        fused = str(self.dir / "rrf.run")
        self.assertEqual(run(hy, ["bm25", str(HYB / "assets/corpus.jsonl"), str(HYB / "assets/queries.jsonl"),
                                  "--out", bm])[0], 0)
        self.assertEqual(run(hy, ["fuse", bm, str(HYB / "assets/dense.run"), "--out", fused])[0], 0)
        rc, out, _ = run(hy, ["eval", bm, str(HYB / "assets/dense.run"), fused, "--qrels",
                              str(HYB / "assets/qrels.txt"), "--json"])
        self.assertEqual(rc, 0)
        runs = json.loads(out)["runs"]
        m = {Path(p).stem: r["mean"] for p, r in runs.items()}
        self.assertAlmostEqual(m["bm25"]["mrr@10"], 0.625, places=3)
        self.assertAlmostEqual(m["dense"]["mrr@10"], 0.6812, places=3)
        self.assertGreater(m["rrf"]["mrr@10"], max(m["bm25"]["mrr@10"], m["dense"]["mrr@10"]))
        self.assertGreater(m["rrf"]["ndcg@10"], max(m["bm25"]["ndcg@10"], m["dense"]["ndcg@10"]))
        self.assertEqual(m["rrf"]["recall@10"], 1.0)
        self.assertIn("q4", runs[bm]["missing_queries"])  # no BM25 term match: scored 0, not skipped

    def test_gate_and_golden(self):
        r = self.write("a.run", "g1 Q0 d9 1 2.0 x\ng1 Q0 d1 2 1.0 x\n")
        gold = self.jsonl("g.jsonl", [{"id": "g1", "input": "q", "relevant_doc_ids": ["d1"]},
                                      {"id": "g2", "input": "u", "answerable": False}])
        rc, out, _ = run(hy, ["eval", r, "--golden", gold, "--min-ndcg", "0.9", "--json"])
        self.assertEqual(rc, 1)
        res = json.loads(out)
        self.assertEqual(res["runs"][r]["queries"], 1)  # unanswerable row skipped
        self.assertAlmostEqual(res["runs"][r]["mean"]["ndcg@10"], round(1 / math.log2(3), 4))
        self.assertEqual(run(hy, ["eval", r, "--golden", gold, "--min-recall", "0.5"])[0], 0)

    def test_run_orders_by_score(self):
        r = self.write("b.run", "q Q0 low 1 0.1 x\nq Q0 high 2 0.9 x\n")
        self.assertEqual([d for d, _ in hy.load_run(r)["q"]], ["high", "low"])

    def test_input_errors(self):
        bad = self.write("bad.run", "q Q0 d1 1 notanumber x\n")
        dup = self.write("dup.run", "q Q0 d1 1 1 x\nq Q0 d1 2 0.5 x\n")
        short = self.write("short.run", "q Q0 d1 1\n")
        qrels = self.write("q.txt", "q 0 d1 1\n")
        corpus = self.jsonl("c.jsonl", [{"id": "a", "text": "x"}, {"id": "a", "text": "y"}])
        queries = self.jsonl("qs.jsonl", [{"id": "q", "input": "x"}])
        for argv in (["eval", bad, "--qrels", qrels], ["eval", dup, "--qrels", qrels],
                     ["eval", short, "--qrels", qrels], ["bm25", corpus, queries],
                     ["eval", str(HYB / "assets/dense.run"), "--qrels", qrels, "--k", "0"],
                     ["fuse", str(HYB / "assets/dense.run")], ["bm25", "missing.jsonl", queries],
                     ["eval", str(HYB / "assets/dense.run")], ["nope"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(hy, argv)[0], 2)
        self.assertEqual(run(hy, ["--help"])[0], 0)


# ---------------------------------------------------------------- rag_eval.py

class RagEval(TmpMixin, unittest.TestCase):
    def test_wilson_reference_values(self):
        lo, hi = ev.wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=4)
        self.assertAlmostEqual(hi, 0.7634, places=4)
        self.assertAlmostEqual(ev.wilson(0, 10)[1], 0.2775, places=4)
        self.assertEqual(ev.wilson(0, 0), (0.0, 1.0))

    def test_example(self):
        rc, out, _ = run(ev, ["--golden", GOLDEN, "--results", str(EVA / "assets/results.example.jsonl"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        ret, gen, ab = r["retrieval"], r["generation"], r["abstention"]
        self.assertEqual(ret["questions"], 8)
        self.assertAlmostEqual(ret["recall"], 6.5 / 8, places=4)
        self.assertAlmostEqual(ret["mrr"], 6.5 / 8, places=4)
        self.assertEqual(ret["hit"]["successes"], 7)
        self.assertEqual((gen["faithfulness"]["successes"], gen["faithfulness"]["n"]), (6, 8))
        self.assertEqual((gen["correctness"]["successes"], gen["correctness"]["n"]), (4, 8))
        self.assertAlmostEqual(gen["citation_precision"], 5 / 7, places=4)
        self.assertAlmostEqual(gen["citation_recall"], 5 / 8, places=4)
        self.assertEqual(gen["citations_not_retrieved"], 1)
        self.assertEqual((ab["abstention_on_unanswerable"]["successes"], ab["abstention_on_unanswerable"]["n"]), (1, 2))
        self.assertEqual((ab["false_abstention"]["successes"], ab["false_abstention"]["n"]), (1, 8))
        failing = {f["qid"] for f in r["failures"]}
        self.assertEqual(failing, {"g03", "g04", "g05", "g06", "g07", "g10"})

    def test_gates(self):
        base = ["--golden", GOLDEN, "--results", str(EVA / "assets/results.example.jsonl")]
        self.assertEqual(run(ev, base + ["--min-faithfulness", "0.8"])[0], 1)
        self.assertEqual(run(ev, base + ["--min-faithfulness", "0.7", "--min-recall", "0.8"])[0], 0)
        # point estimate 0.75 passes 0.7 but the Wilson lower bound (~0.41) does not
        self.assertEqual(run(ev, base + ["--min-faithfulness", "0.7", "--gate-on", "lower"])[0], 1)
        self.assertEqual(run(ev, base + ["--max-false-abstention", "0.1"])[0], 1)

    def test_k_truncation_ndcg_and_context_recall(self):
        gold = self.jsonl("g.jsonl", [{"id": "a", "input": "q", "relevant_doc_ids": ["r1", "r2"],
                                       "reference_contexts": ["Alpha beta.", "Gamma delta."]}])
        res = self.jsonl("r.jsonl", [{"qid": "a", "retrieved": ["x", "r1", "y", "r2"], "answer": "ok",
                                      "citations": ["r1"], "abstained": False,
                                      "contexts": ["x", "ALPHA, beta!", "y"]}])
        r = json.loads(run(ev, ["--golden", gold, "--results", res, "--json"])[1])["retrieval"]
        self.assertAlmostEqual(r["ndcg"], 0.6509, places=4)
        self.assertAlmostEqual(r["context_precision"], (1 / 2 + 2 / 4) / 2)
        self.assertEqual(r["context_recall_text"], 0.5)
        r3 = json.loads(run(ev, ["--golden", gold, "--results", res, "--k", "3", "--json"])[1])["retrieval"]
        self.assertEqual(r3["recall@3"], 0.5)
        self.assertAlmostEqual(r3["precision@3"], 1 / 3, places=4)

    def test_heuristic_abstention_and_missing(self):
        gold = self.jsonl("g.jsonl", [{"id": "u", "input": "q", "answerable": False},
                                      {"id": "v", "input": "q2", "answerable": False},
                                      {"id": "m", "input": "q3", "relevant_doc_ids": ["d"]}])
        res = self.jsonl("r.jsonl", [{"qid": "u", "retrieved": [], "answer": "The documents don't mention that."},
                                     {"qid": "v", "retrieved": [], "answer": "Yes, 200 pounds."}])
        r = json.loads(run(ev, ["--golden", gold, "--results", res, "--json"])[1])
        self.assertEqual(r["abstention"]["abstention_on_unanswerable"]["successes"], 1)
        self.assertEqual(r["abstention"]["heuristic_abstention_rows"], 2)
        self.assertEqual(r["missing_results"], ["m"])
        self.assertEqual(r["generation"]["correctness"]["n"], 1)

    def test_input_errors(self):
        good_gold = self.jsonl("g.jsonl", [{"id": "a", "input": "q", "relevant_doc_ids": ["d"]}])
        cases = {
            "unknown qid": [{"qid": "zzz", "retrieved": []}],
            "bad judge": [{"qid": "a", "retrieved": [], "judge": {"faithful": "yes"}}],
            "no retrieved": [{"qid": "a", "answer": "x"}],
            "bad abstained": [{"qid": "a", "retrieved": [], "abstained": "no"}],
            "dup": [{"qid": "a", "retrieved": []}, {"qid": "a", "retrieved": []}],
            "answerable clash": [{"qid": "a", "retrieved": [], "answerable": False}],
        }
        for name, rows in cases.items():
            with self.subTest(name=name):
                self.assertEqual(run(ev, ["--golden", good_gold, "--results", self.jsonl("r.jsonl", rows)])[0], 2)
        ok = self.jsonl("ok.jsonl", [{"qid": "a", "retrieved": ["d"]}])
        self.assertEqual(run(ev, ["--golden", good_gold, "--results", ok, "--min-recall", "1.5"])[0], 2)
        self.assertEqual(run(ev, ["--golden", good_gold])[0], 2)
        self.assertEqual(run(ev, ["--help"])[0], 0)


# ---------------------------------------------------------------- rag_triage.py

class RagTriage(TmpMixin, unittest.TestCase):
    def full(self):
        a = TRI / "assets"
        return ["--golden", GOLDEN, "--results", str(a / "results.example.jsonl"), "--ranked",
                str(a / "ranked.example.run"), "--corpus", str(a / "index.example.jsonl"),
                "--acl", str(a / "acl.example.jsonl"), "--json"]

    def test_example_full_evidence(self):
        rc, out, _ = run(tr, self.full())
        self.assertEqual(rc, 1)  # ACL leaks
        r = json.loads(out)
        primary = {q["qid"]: q["primary"] for q in r["questions_triaged"]}
        self.assertEqual(primary, {"g01": "acl_leak", "g02": "ranking", "g03": "ingestion", "g04": "citation",
                                   "g05": "generation", "g06": "context_assembly", "g07": "parsing",
                                   "g08": "retrieval", "g10": "acl_leak"})
        self.assertEqual(r["acl_leaks"], 2)
        self.assertEqual(r["fix_first"][0]["stage"], "acl_leak")
        g02 = next(q for q in r["questions_triaged"] if q["qid"] == "g02")
        self.assertIn("rank 5", g02["findings"][0]["evidence"])

    def test_without_diagnostics_misattributes(self):
        a = TRI / "assets"
        rc, out, _ = run(tr, ["--golden", GOLDEN, "--results", str(a / "results.example.jsonl"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        primary = {q["qid"]: q["primary"] for q in r["questions_triaged"]}
        self.assertEqual(primary["g07"], "generation")  # looks like over-refusal without the index text
        self.assertEqual(primary["g02"], "retrieval")
        self.assertTrue(any("ACL leaks were not checked" in n for n in r["notes"]))

    def test_chunking_and_lost_in_middle(self):
        gold = self.jsonl("g.jsonl", [
            {"id": "c", "input": "q", "relevant_doc_ids": ["d1"], "reference_contexts": ["The limit is 50 GB."]},
            {"id": "m", "input": "q", "relevant_doc_ids": ["d4"]}])
        res = self.jsonl("r.jsonl", [
            {"qid": "c", "retrieved": ["d1"], "contexts": ["The limit is"], "answer": "unsure", "citations": ["d1"],
             "abstained": False, "judge": {"faithful": True, "correct": False}},
            {"qid": "m", "retrieved": ["a", "b", "c", "d4", "e", "f"], "answer": "x", "citations": ["d4"],
             "abstained": False, "judge": {"faithful": True, "correct": False}}])
        r = json.loads(run(tr, ["--golden", gold, "--results", res, "--json"])[1])
        primary = {q["qid"]: q["primary"] for q in r["questions_triaged"]}
        self.assertEqual(primary, {"c": "chunking", "m": "context_assembly"})

    def test_ids_file_corpus_missing_row_and_no_acl_entry(self):
        gold = self.jsonl("g.jsonl", [{"id": "a", "input": "q", "relevant_doc_ids": ["d1"]},
                                      {"id": "b", "input": "q", "relevant_doc_ids": ["d2"]},
                                      {"id": "ok", "input": "q", "relevant_doc_ids": ["d2"]}])
        res = self.jsonl("r.jsonl", [
            {"qid": "a", "retrieved": ["d2"], "answer": "x", "citations": ["d2"], "abstained": False},
            {"qid": "ok", "retrieved": ["d2"], "answer": "x", "citations": ["d2"], "abstained": False,
             "judge": {"faithful": True, "correct": True}, "user_groups": ["staff"]}])
        ids = self.write("ids.txt", "d2\n")
        acl = self.jsonl("acl.jsonl", [{"id": "d2", "groups": ["staff"]}])
        rc, out, _ = run(tr, ["--golden", gold, "--results", res, "--corpus", ids, "--acl", acl, "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        primary = {q["qid"]: q["primary"] for q in r["questions_triaged"]}
        self.assertEqual(primary, {"a": "ingestion", "b": "retrieval"})
        self.assertTrue(any("no user_principals" in n for n in r["notes"]))
        acl2 = self.jsonl("acl2.jsonl", [{"id": "d9", "groups": ["staff"]}])
        self.assertEqual(run(tr, ["--golden", gold, "--results", res, "--acl", acl2])[0], 1)  # d2 has no ACL

    def test_input_errors(self):
        gold = self.jsonl("g.jsonl", [{"id": "a", "input": "q", "relevant_doc_ids": ["d"]}])
        res = self.jsonl("r.jsonl", [{"qid": "a", "retrieved": ["d"]}])
        bad_rows = self.jsonl("bad.jsonl", [{"qid": "a", "retrieved": ["d"], "truncated": "yes"}])
        bad_run = self.write("bad.run", "a Q0 d\n")
        for argv in (["--golden", gold, "--results", bad_rows], ["--golden", gold, "--results", res, "--ranked", bad_run],
                     ["--golden", gold, "--results", res, "--k", "0"], ["--golden", gold],
                     ["--golden", gold, "--results", str(self.dir / "missing.jsonl")]):
            with self.subTest(argv=argv):
                self.assertEqual(run(tr, argv)[0], 2)
        self.assertEqual(run(tr, ["--help"])[0], 0)


if __name__ == "__main__":
    unittest.main()
