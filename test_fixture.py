import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import fixture


class FixtureTests(unittest.TestCase):
    def test_original_fails_only_at_threshold(self):
        result = fixture.check(fixture.ORIGINAL)
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual((result["passed"], result["failed"]), (4, 1))
        self.assertEqual(json.loads(result["stdout"]), result["cases"])
        self.assertEqual(
            [case for case in result["cases"] if not case["ok"]],
            [{"input": 10000, "expected": 0, "actual": 800, "ok": False}],
        )
        self.assertEqual(result["stderr"], "shipping_fee(10000): expected 0, got 800\n")

    def test_fixed_waives_fee_at_and_above_threshold(self):
        self.assertEqual(fixture.FIXED, fixture.ORIGINAL.replace("> 10000", ">= 10000"))
        result = fixture.check(fixture.FIXED)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual((result["passed"], result["failed"]), (5, 0))
        self.assertEqual(json.loads(result["stdout"]), result["cases"])
        self.assertEqual(result["stderr"], "")
        self.assertEqual(
            [(case["input"], case["actual"]) for case in result["cases"]],
            [(0, 800), (9999, 800), (10000, 0), (10001, 0), (50000, 0)],
        )

    def test_unknown_source_rejected_before_process_launch(self):
        class PretendMatch(str):
            def __eq__(self, other):
                return True

        with patch("fixture.subprocess.run") as run:
            for source in ("", fixture.FIXED + "\n", fixture.ORIGINAL + "pass", PretendMatch("pass")):
                with self.subTest(source=source), self.assertRaises(ValueError):
                    fixture.check(source)
            run.assert_not_called()

    def test_runner_is_isolated_and_cleans_up(self):
        with patch("fixture.subprocess.run", wraps=subprocess.run) as run:
            fixture.check(fixture.FIXED)
        args, kwargs = run.call_args
        self.assertTrue({"-I", "-S", "-B"}.issubset(args[0]))
        self.assertEqual(set(kwargs["env"]), {"SystemRoot"} if os.name == "nt" else set())
        self.assertGreater(kwargs["timeout"], 0)
        self.assertFalse(Path(kwargs["cwd"]).exists())


if __name__ == "__main__":
    unittest.main()
