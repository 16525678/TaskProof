from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import fixture


class HoldoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {
            (name, hidden): fixture.check(source, hidden=hidden)
            for name, source in fixture.SOURCES.items()
            for hidden in (False, True)
        }

    def test_public_and_holdout_inputs_are_disjoint(self):
        self.assertEqual(fixture.SOURCES, {
            "bug": fixture.ORIGINAL, "clean": fixture.FIXED, "cap": fixture.CAPPED,
        })
        amounts = set()
        for suite in (fixture.PUBLIC_CASES, fixture.HOLDOUT_CASES):
            self.assertIs(type(suite), tuple)
            self.assertEqual(len(suite), 5)
            for pair in suite:
                self.assertIs(type(pair), tuple)
                amount, expected = pair
                self.assertIs(type(amount), int)
                self.assertIs(type(expected), int)
                self.assertNotIn(amount, amounts)
                self.assertEqual(expected, 0 if amount >= 10000 else 800)
                amounts.add(amount)

    def test_both_good_and_bad_runs_validate_only_against_their_own_suite(self):
        for (name, hidden), result in self.runs.items():
            with self.subTest(name=name, hidden=hidden):
                self.assertTrue(fixture.valid_run(result, hidden=hidden))
                self.assertFalse(fixture.valid_run(result, hidden=not hidden))
                suite = fixture.HOLDOUT_CASES if hidden else fixture.PUBLIC_CASES
                self.assertEqual(tuple((c["input"], c["expected"]) for c in result["cases"]), suite)
                bad = [c["input"] for c in result["cases"] if not c["ok"]]
                expected = {("bug", False): [10000], ("cap", True): [50001]}
                self.assertEqual(bad, expected.get((name, hidden), []))
                self.assertEqual(result["exit_code"], int(bool(bad)))
        self.assertEqual(self.runs["clean", False], self.runs["cap", False])
        self.assertEqual(self.runs["cap", True]["stderr"], "shipping_fee(50001): expected 0, got 800\n")

    def test_unknown_programs_and_non_boolean_selectors_do_not_launch(self):
        with patch("fixture.subprocess.run") as launch, patch.dict(fixture.SOURCES, extra="pass"):
            for source in ("pass", fixture.CAPPED + " ", b"", None):
                with self.subTest(source=source), self.assertRaises(ValueError):
                    fixture.check(source, hidden=True)
            for value in (0, 1, "False", None, fixture.PUBLIC_CASES):
                with self.subTest(hidden=value), self.assertRaises(ValueError):
                    fixture.check(fixture.FIXED, hidden=value)
                self.assertFalse(fixture.valid_run(self.runs["clean", False], hidden=value))
            launch.assert_not_called()

    def test_invalid_summary_or_transcript_rejected_without_rerunning(self):
        good = self.runs["clean", False]
        with patch("fixture.subprocess.run") as launch:
            for invalid in (None, [], {}, dict(good, extra=0)):
                self.assertFalse(fixture.valid_run(invalid))
            for field, values in {
                "exit_code": (False, 0.0, 1, -1),
                "passed": (5.0, 4, "5"),
                "failed": (False, 0.0, 1),
                "stdout": ("", good["stdout"].strip(), "not json", None),
                "stderr": ("unexpected", None),
                "cases": (None, tuple(good["cases"]), good["cases"][:-1], good["cases"][::-1]),
            }.items():
                missing = good.copy()
                del missing[field]
                self.assertFalse(fixture.valid_run(missing))
                for value in values:
                    with self.subTest(field=field, value=value):
                        self.assertFalse(fixture.valid_run(dict(good, **{field: value})))
            launch.assert_not_called()

    def test_case_tampering_rejected_even_with_rewritten_stdout(self):
        for edits in ({"input": False}, {"input": 0.0}, {"input": 2}, {"expected": 800.0},
                      {"expected": 0, "actual": 0}, {"actual": 800.0}, {"actual": 0},
                      {"ok": 1}, {"ok": False}, {"unexpected": 1}):
            with self.subTest(edits=edits):
                result = deepcopy(self.runs["clean", False])
                result["cases"][0].update(edits)
                result["stdout"] = json.dumps(result["cases"]) + "\n"
                self.assertFalse(fixture.valid_run(result))

    def test_forged_failure_rejected_even_with_matching_summary_and_streams(self):
        bad = deepcopy(self.runs["cap", True])
        bad["cases"][-1]["actual"] = 801
        bad["stdout"] = json.dumps(bad["cases"]) + "\n"
        bad["stderr"] = bad["stderr"].replace("800", "801")
        self.assertFalse(fixture.valid_run(bad, hidden=True))


if __name__ == "__main__":
    unittest.main()
