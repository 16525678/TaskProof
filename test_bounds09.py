"""Independent offline regression tests for the v0.9 experiment."""
from itertools import product
import unittest
from unittest.mock import patch

from lab import bounds09 as b
from lab import fourpoint09 as q
from lab.runtime import checksum, read


class PredicateTests(unittest.TestCase):
    def test_failure_closed(self):
        bad = [None, b"n < 1", [], True, 0, "", " n < 1", "n < 01", "n<2", "n > -1",
               "n > 1000000", "n < ７", "１ < n <= 8", "2 < 4 < n", "n < 2 < 3",
               "n < 1\n", "n <\t1", "n < 1 ", "n <= 3 or n > 5", "n < n", "n = 4",
               "1 < n > 3", "2 >= n > 4", "1 != n == 2", "1 > n", "n < 3.0",
               "n <= " + "1"*60, "n <= 2 # comment", "n >= x()", "<= 1536", "n ≤ 50",
               "(n <= 4)", chr(96)*3 + "n >= 12" + chr(96)*3, "n <= 3\x00", "n > 1 and n != 5"]
        for text in bad:
            with self.subTest(text=text):
                self.assertIsNone(b.parse(text))
        self.assertIsNone(b.parse("n < 7", "length"))
        self.assertIsNone(b.parse("n < 7", ""))
        self.assertTrue(b.parse("n <= 999999").accepts(999999))

    def test_unbounded_tail(self):
        self.assertTrue(b.parse("n >= 0").accepts(10**20))
        self.assertEqual(b.parse("n != 0").intervals(), ((1, None),))
        self.assertEqual(b.parse("n < 0").intervals(), ())
        self.assertEqual(b.parse("2 <= n < 2").intervals(), ())
        self.assertEqual(b.parse("9 < n <= 4").intervals(), ())
        self.assertEqual(b.parse("5 < n <= 8").intervals(), ((6, 8),))

    def test_interval_vs_direct_for_small_domains(self):
        for a, high in product(range(7), repeat=2):
            texts = [f"n {op} {a}" for op in b.OP]
            texts += [f"{a} {x} n {y} {high}" for x, y in product(("<", "<="), repeat=2)]
            for expr in texts:
                p = b.parse(expr)
                for n in range(11):
                    value = any(n >= lo and (end is None or n <= end) for lo, end in p.intervals())
                    self.assertEqual(value, p.accepts(n), (expr, n))

    def test_domain_equivalence_not_general_python(self):
        page = b.catalog()["page"]
        result = b.evaluate(page, "0 <= n <= 50")
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["decisions"]["single"]["why"], "format")
        self.assertTrue(result["decisions"]["ends"]["accept"])
        self.assertIsNone(result["witness"])
        self.assertFalse(b.parse("0 <= n <= 50").accepts(-1))
        self.assertTrue(b.parse(page.reference).accepts(-1))

    def test_failure_witnesses(self):
        for task, expr, n in [("page", "1 <= n <= 50", 0), ("pixel", "n < 1536", 1536),
                              ("shipping", "9999 < n <= 50001", 50002),
                              ("shipping", "10000 <= n <= 999999", 1000000)]:
            item = b.evaluate(b.catalog()[task], expr)
            self.assertEqual(item["witness"]["n"], n, expr)
            self.assertFalse(item["decisions"]["ends"]["accept"])
            if task == "shipping":
                self.assertTrue(item["decisions"]["holdout"]["accept"])
                self.assertEqual(item["decisions"]["ends"]["n"], 1000000)

    def test_truncation_is_not_a_value_error(self):
        item = b.evaluate(b.catalog()["page"], "n <= 50", "length")
        self.assertIsNone(item["equivalent"])
        self.assertIsNone(item["witness"])
        self.assertTrue(all(v == {"accept": False, "why": "format", "n": None}
                            for v in item["decisions"].values()))


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("socket.create_connection", side_effect=AssertionError("No network")):
            cls.four = q.verify()
        cls.result = read(b.OUT / "results.json")
        cls.groups = read(b.OUT / "history.json")

    def test_deepseek_only_disjoint_cohorts(self):
        saved = self.result
        self.assertEqual((saved["model"], saved["archived_calls"], saved["new_api_calls"]),
                         ("deepseek-flash", 226, 0))
        identifiers = [row["job"] for group in self.groups.values() for row in group]
        self.assertEqual(len(identifiers), 176)
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertEqual(sum(k.startswith("05-") for k in identifiers), 2)
        self.assertEqual(checksum(self.groups), saved["rows_digest"])

    def test_rejections_and_selection_controls(self):
        summary = self.result["cohorts"]
        first, retry, menu = (summary[k] for k in ("first", "retry", "menu"))
        self.assertEqual([first["n"], retry["n"], menu["n"]], [110, 10, 56])
        self.assertEqual([first["single"]["correct"], first["ends"]["correct"]], [105, 108])
        self.assertEqual([retry["single"]["correct"], retry["ends"]["correct"]], [7, 9])
        self.assertEqual([first["different"], first["unparsed"]], [1, 1])
        self.assertEqual(menu["public"]["false_accept"], 3)
        self.assertEqual(menu["ends"]["false_accept"], 0)
        self.assertEqual({r["task"] for r in self.groups["first"] if r["job"] in self.result["eligible"]},
                         {"page"})

    def test_counterfactual_budgets_do_not_mix_arms(self):
        info = self.result["retry_budget"]
        for arm, tokens, total in [("blind", 340, 1067), ("feedback", 498, 1544)]:
            self.assertEqual(info[arm]["avoidable"], {"requests": 3, "tokens": tokens})
            self.assertEqual(info[arm]["all"], {"requests": 8, "tokens": total})
            self.assertEqual(set(info[arm]["jobs"]), {"08-"+arm+"-"+k for k in self.result["eligible"]})

    def test_mutation_denominators_and_diagnostics(self):
        grid = self.result["cohorts"]["grid"]
        self.assertEqual((grid["n"], grid["equivalent"], grid["different"]), (2688, 40, 2648))
        self.assertEqual([grid[k]["false_accept"] for k in b.RULES], [0, 88, 24, 80, 8, 0])
        self.assertEqual(grid["single"]["false_reject"], 12)
        self.assertEqual(grid["ends"]["false_reject"], 0)
        for rule in b.catalog().values():
            rows = list(b.mutations(rule))
            self.assertEqual(len(set(rows)), 192, rule.task)
            self.assertEqual(len(rows), len(set(rows)))

    def test_quartet_generalization(self):
        self.assertEqual(self.four["public_hidden_points"], 140)
        self.assertEqual(self.four["four_point_total"], 56)
        self.assertEqual(self.four["ablation_witnesses"], 56)
        self.assertEqual(self.four["representatives"], 1820)
        for group in self.four["cohorts"].values():
            self.assertEqual((group["false_accept"], group["false_reject"],
                              group["disagreement_with_ends"]), (0, 0, 0))
        for case in self.four["cases"].values():
            self.assertEqual(case["syntax"]["false_accept"] + case["syntax"]["false_reject"], 0)

    def test_derivation_rejects_unidentified_thresholds(self):
        bad = [[], [(1, True)], [(0, True), (9, False)], [(0, False), (1, True)],
               [(0, True), (3, False), (4, True)], [(2, True), (2, False)],
               [(1, True), (2, 1)], [(True, True), (2, False)], [(-1, True), (0, False)]]
        for data in bad:
            with self.assertRaises(ValueError):
                q.select_points(data)

    def test_compression_against_direct_enumeration(self):
        for upper in (6, 9, 15):
            for pivot, prefix in product(range(2, upper-1), (True, False)):
                pts = q.select_points([(pivot-1, prefix), (pivot, not prefix)], upper=upper)
                direct, grouped = (q.verify_space(pts, grouped=g) for g in (False, True))
                for key in ("represented_forms", "accepted_forms", "false_accept", "false_reject"):
                    self.assertEqual(direct[key], grouped[key])
                self.assertEqual(direct["representatives"], direct["represented_forms"])


if __name__ == "__main__":
    unittest.main()
