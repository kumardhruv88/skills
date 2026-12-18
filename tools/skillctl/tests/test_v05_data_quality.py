"""Tests for exploratory-sql-analysis/scripts/sql_guard.py and data-profiling-and-quality/scripts/profile_csv.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SQL_SKILL = REPO / "skills/01-data-analytics/exploratory-sql-analysis"
DQ_SKILL = REPO / "skills/01-data-analytics/data-profiling-and-quality"
SEED = str(SQL_SKILL / "assets/shop.seed.sql")
DQA = DQ_SKILL / "assets"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sg = load("sql_guard", SQL_SKILL / "scripts/sql_guard.py")
pc = load("profile_csv", DQ_SKILL / "scripts/profile_csv.py")


def run(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


def rules_of(sql: str, *require: str) -> set[str]:
    req = sg.parse_require(list(require))
    return {f["rule"] for f in sg.lint_text(sql, req)}


class SqlLint(unittest.TestCase):
    def test_bad_examples_fail(self):
        rc, out, _ = run(sg, ["lint", str(SQL_SKILL / "assets/bad_queries.sql"), "--require-filter",
                              "events=event_date", "--json"])
        self.assertEqual(rc, 1)
        got = {f["rule"] for f in json.loads(out)["findings"]}
        self.assertEqual(got, {"join-without-key", "aggregate-over-join", "not-in-subquery", "count-column",
                               "null-comparison", "division-no-nullif", "select-star", "implicit-join",
                               "limit-no-order", "missing-filter"})

    def test_good_examples_pass(self):
        rc, out, _ = run(sg, ["lint", str(SQL_SKILL / "assets/good_queries.sql"), "--require-filter",
                              "events=event_date", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual({f["severity"] for f in json.loads(out)["findings"]}, {"info"})
        rc, _, _ = run(sg, ["lint", str(SQL_SKILL / "assets/good_queries.sql"), "--fail-on", "info"])
        self.assertEqual(rc, 1)

    def test_comments_and_strings_ignored(self):
        sql = "-- SELECT * FROM t JOIN u\n/* x = NULL */ SELECT a FROM t WHERE b = 'SELECT * / 0 = NULL';"
        self.assertEqual(rules_of(sql), set())

    def test_rule_edges(self):
        self.assertEqual(rules_of("SELECT a FROM t CROSS JOIN u"), set())
        self.assertEqual(rules_of("SELECT a FROM t JOIN u USING (k)"), set())
        self.assertIn("join-without-key", rules_of("SELECT a FROM t JOIN (SELECT k FROM u) s WHERE a > 1"))
        self.assertEqual(rules_of("SELECT a FROM t WHERE EXISTS (SELECT * FROM u WHERE u.k = t.k)"), set())
        self.assertIn("select-star", rules_of("SELECT t.* FROM t"))
        self.assertEqual(rules_of("SELECT COUNT(*), COUNT(DISTINCT a), COUNT(1) FROM t"), set())
        self.assertEqual(rules_of("SELECT a / 2, b / NULLIF(c, 0), d / (NULLIF(e, 0)) FROM t"), set())
        self.assertIn("division-no-nullif", rules_of("SELECT a / 0 FROM t"))
        self.assertEqual(rules_of("SELECT a FROM t WHERE a IS NOT NULL ORDER BY a LIMIT 3"), set())
        self.assertIn("null-comparison", rules_of("SELECT a FROM t WHERE a <> NULL"))
        self.assertEqual(rules_of("UPDATE t SET a = NULL"), set())  # only SELECT statements are linted
        self.assertIn("missing-filter", rules_of("SELECT a FROM raw.events", "events=event_date"))
        self.assertEqual(rules_of("SELECT a FROM t", "events=event_date"), set())

    def test_lint_input_errors(self):
        self.assertEqual(run(sg, ["lint", "missing.sql"])[0], 2)
        self.assertEqual(run(sg, ["lint", SEED, "--require-filter", "events"])[0], 2)
        self.assertEqual(run(sg, ["lint", SEED, "--require-filter", "ev ents=x"])[0], 2)
        self.assertEqual(run(sg, ["lint"])[0], 2)
        self.assertEqual(run(sg, ["--help"])[0], 0)


class SqlGrainFanout(unittest.TestCase):
    def test_grain(self):
        rc, out, _ = run(sg, ["grain", "--seed", SEED, "--table", "orders", "--key", "order_id", "--json"])
        r = json.loads(out)
        self.assertEqual((rc, r["rows"], r["distinct_keys"], r["duplicate_key_groups"], r["exact_duplicate_rows"]),
                         (1, 12, 11, 1, 1))
        self.assertEqual(r["examples"], [{"key": [1007], "count": 2}])
        rc, out, _ = run(sg, ["grain", "--seed", SEED, "--table", "customers", "--key", "customer_id", "--json"])
        self.assertEqual(rc, 0)
        rc, out, _ = run(sg, ["grain", "--seed", SEED, "--table", "orders", "--key", "customer_id", "--json"])
        self.assertEqual((rc, json.loads(out)["null_key_rows"]), (1, 1))
        rc, _, _ = run(sg, ["grain", "--seed", SEED, "--table", "order_items", "--key", "order_id,sku"])
        self.assertEqual(rc, 0)

    def test_fanout(self):
        rc, out, _ = run(sg, ["fanout", "--seed", SEED, "--left", "orders", "--right", "customer_addresses",
                              "--on", "customer_id=customer_id", "--json"])
        r = json.loads(out)
        self.assertEqual((rc, r["rows_before"], r["rows_after"], r["duplicate_right_keys"], r["unmatched_left_rows"]),
                         (1, 12, 14, 1, 2))
        rc, out, _ = run(sg, ["fanout", "--seed", SEED, "--left", "orders", "--right", "customers",
                              "--on", "customer_id=customer_id", "--how", "inner", "--json"])
        r = json.loads(out)
        self.assertEqual((rc, r["rows_after"], r["dropped_rows"]), (0, 11, 1))

    def test_db_file_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "shop.sqlite"
            conn = sqlite3.connect(db)
            conn.executescript(Path(SEED).read_text(encoding="utf-8"))
            conn.close()
            rc, out, _ = run(sg, ["grain", "--db", str(db), "--table", "customers", "--key", "customer_id"])
            self.assertEqual(rc, 0)
            self.assertIn("UNIQUE", out)
            ro = sg.open_db(str(db), None)
            with self.assertRaises(sqlite3.Error):
                ro.execute("DELETE FROM customers")
            ro.close()

    def test_db_input_errors(self):
        base = ["grain", "--table", "orders", "--key", "order_id"]
        with tempfile.TemporaryDirectory() as d:
            attach = Path(d) / "attach.sql"
            attach.write_text(f"ATTACH DATABASE '{Path(d) / 'x.db'}' AS x;", encoding="utf-8")
            broken = Path(d) / "broken.sql"
            broken.write_text("CREATE TABLE (;", encoding="utf-8")
            self.assertEqual(run(sg, ["grain", "--seed", str(attach), "--table", "t", "--key", "a"])[0], 2)
            self.assertFalse((Path(d) / "x.db").exists())
            self.assertEqual(run(sg, ["grain", "--seed", str(broken), "--table", "t", "--key", "a"])[0], 2)
        for argv in (base,  # neither --db nor --seed
                     base + ["--seed", SEED, "--db", "x.sqlite"],
                     ["grain", "--seed", SEED, "--table", "nope", "--key", "a"],
                     ["grain", "--seed", SEED, "--table", "orders", "--key", "nope"],
                     ["grain", "--seed", SEED, "--table", "orders; DROP TABLE orders", "--key", "order_id"],
                     ["grain", "--seed", SEED, "--table", "orders", "--key", "order_id,,status"],
                     ["grain", "--seed", SEED, "--table", "orders", "--key", "order_id,order_id"],
                     ["grain", "--db", "missing.sqlite", "--table", "orders", "--key", "order_id"],
                     ["fanout", "--seed", SEED, "--left", "orders", "--right", "customers", "--on", "customer_id"],
                     ["fanout", "--seed", SEED, "--left", "orders", "--right", "customers", "--on", "x=customer_id"],
                     ["fanout", "--seed", SEED, "--left", "orders", "--right", "customers", "--on", "a=b",
                      "--how", "outer"]):
            with self.subTest(argv=argv):
                self.assertEqual(run(sg, argv)[0], 2)


class Profile(unittest.TestCase):
    def test_messy_example(self):
        rc, out, _ = run(pc, ["profile", str(DQA / "orders_messy.csv"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual(r["rows"], 18)
        self.assertEqual({i["issue"] for i in r["file_issues"]}, {"bom", "duplicate_rows"})
        cols = {c["name"]: c for c in r["profile"]}
        self.assertEqual(list(cols)[0], "order_id")  # BOM stripped from the first header

        def issues(name):
            return {i["issue"] for i in cols[name]["issues"]}

        self.assertIn("leading_zeros", issues("customer_id"))
        self.assertEqual(cols["customer_id"]["null_pct"], 5.56)
        self.assertTrue({"non_iso_date", "sentinel_value", "mixed_types"} <= issues("order_date"))
        self.assertEqual(cols["order_date"]["min"], "2026-12-01")  # 1900-01-01 excluded as a sentinel
        self.assertTrue({"leading_trailing_space", "mixed_script_lookalike", "inconsistent_variants"}
                        <= issues("status"))
        self.assertTrue({"sentinel_value", "textual_null", "mixed_types"} <= issues("amount"))
        self.assertEqual(cols["amount"]["min"], -15.5)  # -999 excluded
        self.assertTrue({"invisible_character", "inconsistent_variants"} <= issues("country"))
        self.assertEqual(run(pc, ["profile", str(DQA / "orders_messy.csv"), "--fail-on-issues"])[0], 1)

    def test_no_examples_hides_values(self):
        rc, out, _ = run(pc, ["profile", str(DQA / "orders_messy.csv"), "--no-examples", "--json"])
        self.assertEqual(rc, 0)
        self.assertNotIn("ORD-000107", out)
        self.assertNotIn("-999", out)

    def write(self, d, name, data: bytes) -> str:
        p = Path(d) / name
        p.write_bytes(data)
        return str(p)

    def test_edge_files(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d, "a.csv", "id,id, x \n1,2,3\n4,5\n6,7,8,9\n".encode())
            r = json.loads(run(pc, ["profile", p, "--json"])[1])
            self.assertEqual({i["issue"] for i in r["file_issues"]},
                             {"duplicate_header", "header_whitespace", "ragged_rows"})
            p = self.write(d, "b.csv", b"name\ncaf\xe9\nzero\xe2\x80\x8bwidth\n")
            r = json.loads(run(pc, ["profile", p, "--json"])[1])
            self.assertIn("not_utf8", {i["issue"] for i in r["file_issues"]})
            p = self.write(d, "c.csv", "name\nzero\u200bwidth\nx\n".encode())
            r = json.loads(run(pc, ["profile", p, "--json"])[1])
            self.assertIn("invisible_character", {i["issue"] for i in r["profile"][0]["issues"]})
            p = self.write(d, "d.csv", b"a\tb\n1\t\n2\t\n")
            r = json.loads(run(pc, ["profile", p, "--delimiter", "tab", "--json"])[1])
            self.assertEqual([c["type"] for c in r["profile"]], ["integer", "empty"])
            self.assertIn("all_null", {i["issue"] for i in r["profile"][1]["issues"]})
            p = self.write(d, "e.csv", b"flag,ts\ntrue,2026-12-01T10:00:00Z\nfalse,2026-12-02 11:30\n")
            r = json.loads(run(pc, ["profile", p, "--json"])[1])
            self.assertEqual([c["type"] for c in r["profile"]], ["boolean", "datetime"])
            for bad in (b"", b"\n\n"):
                with self.subTest(bad=bad):
                    self.assertEqual(run(pc, ["profile", self.write(d, "f.csv", bad)])[0], 2)
            self.assertEqual(run(pc, ["profile", p, "--top", "99"])[0], 2)
            self.assertEqual(run(pc, ["profile", p, "--delimiter", "ab"])[0], 2)
        self.assertEqual(run(pc, ["profile", "missing.csv"])[0], 2)
        self.assertEqual(run(pc, ["--help"])[0], 0)
        self.assertEqual(run(pc, ["nope"])[0], 2)

    def test_classify(self):
        self.assertEqual([pc.classify(s) for s in ("007", "1.5e3", ".5", "2026-02-30", "2026-02-28", "yes", "1,5")],
                         ["integer", "number", "number", "string", "date", "boolean", "string"])
        self.assertTrue(pc.sentinel("-999.0") and pc.sentinel("N/A") and pc.sentinel("9999-12-31"))
        self.assertFalse(pc.sentinel("-998") or pc.sentinel("paid"))
        self.assertEqual(pc.scripts_in("p\u0430id"), {"LATIN", "CYRILLIC"})


class Check(unittest.TestCase):
    RULES = str(DQA / "orders.rules.json")

    def test_messy_fails_clean_passes(self):
        rc, out, _ = run(pc, ["check", str(DQA / "orders_messy.csv"), "--rules", self.RULES, "--now", "2026-12-19",
                              "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        failed = {(x["column"], x["rule"]) for x in r["results"] if not x["passed"]}
        self.assertEqual(failed, {("order_id", "unique"), ("order_id", "regex"), ("customer_id", "not_null"),
                                  ("customer_id", "references"), ("order_date", "type"),
                                  ("order_date", "date_range"), ("order_date", "max_age_days"),
                                  ("status", "allowed"), ("amount", "not_null"), ("amount", "type"),
                                  ("amount", "range"), ("country", "allowed")})
        ref = next(x for x in r["results"] if x["rule"] == "references")
        self.assertEqual(ref["rows"], [14])
        rc, _, _ = run(pc, ["check", str(DQA / "orders_clean.csv"), "--rules", self.RULES, "--now", "2026-12-19"])
        self.assertEqual(rc, 0)
        rc, _, _ = run(pc, ["check", str(DQA / "orders_clean.csv"), "--rules", self.RULES, "--now", "2027-01-31"])
        self.assertEqual(rc, 1)  # stale

    def rules_rc(self, rules, csv_text="a,b\n1,x\n"):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "r.json").write_text(rules if isinstance(rules, str) else json.dumps(rules), encoding="utf-8")
            (Path(d) / "x.csv").write_text(csv_text, encoding="utf-8")
            return run(pc, ["check", str(Path(d) / "x.csv"), "--rules", str(Path(d) / "r.json"), "--now",
                            "2026-12-19"])[0]

    def test_rule_validation(self):
        bad = ["not json", [], {"columns": {}}, {"columns": {"a": {"nope": 1}}}, {"columns": {"a": {"min": True}}},
               {"columns": {"a": {"min": "1"}}}, {"columns": {"a": {"min": 5, "max": 1}}},
               {"columns": {"a": {"not_null": 1}}}, {"columns": {"a": {"type": "float"}}},
               {"columns": {"a": {"regex": "(a+)+$"}}}, {"columns": {"a": {"regex": "x" * 201}}},
               {"columns": {"a": {"regex": "("}}}, {"columns": {"a": {"allowed": []}}},
               {"columns": {"a": {"allowed": [1]}}}, {"columns": {"a": {"min_date": "2026-13-01"}}},
               {"columns": {"a": {"max_null_pct": 101}}}, {"columns": {"a": {"max_age_days": -1}}},
               {"columns": {"a": {"references": {"file": "y.csv"}}}}, {"columns": {"a": {}}},
               {"columns": {"a": {"unique": True}}, "row_count": {"min": -1}}, {"columns": {"a": {}}, "x": 1}]
        for rules in bad:
            with self.subTest(rules=rules):
                self.assertEqual(self.rules_rc(rules), 2)
        self.assertEqual(self.rules_rc({"columns": {"a": {"references": {"file": "y.csv", "column": "a"}}}}), 2)

    def test_rule_semantics(self):
        csv_text = "a,b\n1,x\n1,y\n,z\n"
        self.assertEqual(self.rules_rc({"columns": {"a": {"unique": True}}}, csv_text), 1)
        self.assertEqual(self.rules_rc({"columns": {"b": {"unique": True, "allowed": ["x", "y", "z"]}}}, csv_text), 0)
        self.assertEqual(self.rules_rc({"columns": {"a": {"max_null_pct": 40}}}, csv_text), 0)
        self.assertEqual(self.rules_rc({"columns": {"a": {"max_null_pct": 30}}}, csv_text), 1)
        self.assertEqual(self.rules_rc({"columns": {"c": {"not_null": True}}}, csv_text), 1)  # missing column
        self.assertEqual(self.rules_rc({"columns": {"a": {"type": "integer"}}, "row_count": {"max": 2}}, csv_text), 1)
        self.assertEqual(self.rules_rc({"columns": {"b": {"regex": "[a-z]"}}}, csv_text), 0)
        self.assertEqual(self.rules_rc({"columns": {"b": {"max_age_days": 1}}}, csv_text), 1)  # no dates


class Drift(unittest.TestCase):
    def test_example_snapshots(self):
        rc, out, _ = run(pc, ["drift", str(DQA / "snapshot_2026-11.csv"), str(DQA / "snapshot_2026-12.csv"),
                              "--json"])
        self.assertEqual(rc, 1)
        cols = {c["column"]: c for c in json.loads(out)["columns"]}
        self.assertEqual(cols["amount"]["status"], "major")
        self.assertEqual(cols["channel"]["status"], "moderate")
        self.assertEqual(cols["channel"]["new_categories"], 1)
        self.assertEqual(cols["country"]["status"], "stable")
        rc, out, _ = run(pc, ["drift", str(DQA / "snapshot_2026-11.csv"), str(DQA / "snapshot_2026-11.csv"),
                              "--json"])
        self.assertEqual(rc, 0)
        self.assertTrue(all(c["psi"] == 0 for c in json.loads(out)["columns"]))

    def test_schema_nulls_and_errors(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = Path(d) / "a.csv", Path(d) / "b.csv", Path(d) / "c.csv"
            a.write_text("x,y\n" + "".join(f"{i},k\n" for i in range(50)), encoding="utf-8")
            b.write_text("x,z\n" + "".join(f"{i},k\n" for i in range(50)), encoding="utf-8")
            c.write_text("x,y\n" + "".join(f"{i if i % 4 else ''},k\n" for i in range(50)), encoding="utf-8")
            r = json.loads(run(pc, ["drift", str(a), str(b), "--json"])[1])
            self.assertEqual((r["added_columns"], r["removed_columns"], r["failed"]), (["z"], ["y"], True))
            self.assertTrue(r["warnings"])
            rc, out, _ = run(pc, ["drift", str(a), str(c), "--json"])
            self.assertEqual(rc, 1)
            self.assertIn("x", json.loads(out)["drifted"])
            for extra in (["--bins", "1"], ["--threshold", "0"], ["--threshold", "nan"], ["--null-delta", "2"]):
                with self.subTest(extra=extra):
                    self.assertEqual(run(pc, ["drift", str(a), str(a), *extra])[0], 2)

    def test_psi_math(self):
        self.assertAlmostEqual(pc.psi([0.5, 0.5], [0.5, 0.5]), 0.0)
        self.assertAlmostEqual(pc.psi([0.5, 0.5], [0.25, 0.75]), 0.25 * 0.6931471805599453 + 0.25 * 0.4054651081081644)
        self.assertEqual(pc.quantile_edges([1.0] * 10, 4), [1.0])
        self.assertEqual(pc.bin_shares([0, 1, 2, 3], [1.5]), [0.5, 0.5])


if __name__ == "__main__":
    unittest.main()
