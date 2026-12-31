import unittest
from arena03 import TASKS, records, score, compute, jobs


class FixtureProperties(unittest.TestCase):
    def test_originals_and_blind_inputs(self):
        for key, t in TASKS.items():
            with self.subTest(key=key):
                self.assertEqual(len({x for x, _ in t["public"] + t["hidden"]}), 10)
                for case, want in [("bug", (4, 5)), ("clean", (5, 5)), ("cap", (5, 4))]:
                    self.assertEqual(
                        tuple(score(records(t, case, k)) for k in ["public", "hidden"]),
                        want,
                    )

    def test_positions(self):
        groups = {}
        for tid, case, k, menu, msg in jobs():
            groups.setdefault((tid, case), []).append(menu.index("clean"))
            self.assertNotIn("hidden", msg[0]["content"])
        self.assertEqual(len(groups), 18)
        for ranks in groups.values():
            self.assertEqual(sorted(ranks), [0, 1, 2])

    def test_no_executable_expressions(self):
        for raw in ("n+1", "other > 0", "n < True", "n < sum([1])"):
            with self.assertRaises(ValueError):
                compute(TASKS["shipping"], raw, 1)
