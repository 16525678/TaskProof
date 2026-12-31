"""Tests for generated conditions, approval transactions and independent re-tests."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import repair04 as r
from cases03 import TASKS, source


class Conditions(unittest.TestCase):
    def test_both_orientations_and_non_catalog_expression(self):
        self.assertEqual(r.normalize("n>=10000"), "n >= 10000")
        self.assertEqual(r.normalize("  9999<n  "), "9999 < n")
        self.assertEqual(r.normalize("10000<=n<=50000"), "10000 <= n <= 50000")
        self.assertEqual(r.normalize("999999!=n"), "999999 != n")
        for item in TASKS.values():
            for expr in item["sources"].values():
                self.assertEqual(r.normalize(expr), expr)

    def test_invalid_conditions_are_not_programs(self):
        for expr in (
            None,
            False,
            "",
            "n",
            "4 <= 5",
            "n == n",
            "n == True",
            "nn > 9",
            "n < 5 < 6",
            "n < 1 < n",
            "n + 2 < 10",
            "n > -1",
            "n>0\n",
            "n>0#",
            "n > 1000000",
            "n > 0x10",
            "1 <= n < 3 < 5",
            "n in [4]",
            "n > len([])",
            "n > 1; print(3)",
            "n > 1 and n < 3",
            "n > 1" + " " * 61,
        ):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                r.normalize(expr)

    def test_single_hunk_only(self):
        task = TASKS["shipping"]
        before = source(task, "n > 10000")
        after = source(task, "n > 9999")
        diff = r._diff(before, after)
        self.assertEqual(r.apply_patch(task, before, diff), after)
        self.assertEqual(r.apply_patch(task, before, ""), before)
        for bad in (
            diff.replace("target.py", "other.py"),
            diff + diff,
            diff.rstrip(),
            diff.replace("1,2", "1,3"),
            diff.replace("> 10000", "> 9999"),
            diff.replace("n > 9999", "n > 9999; print(1)"),
            diff.replace("n > 9999", "n > 10000"),
            diff.replace("\n", "\r\n"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                r.apply_patch(task, before, bad)


class Reviews(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def propose(self, expression="9999 < n", job="review", case="bug"):
        return r.create(self.root, job, "shipping", case, expression)

    def test_generated_condition_not_from_the_three_choices(self):
        s = self.propose()
        self.assertNotIn(s["expression"], TASKS["shipping"]["sources"].values())
        self.assertEqual(s["before"]["passed"], 4)
        self.assertEqual(s["status"], "awaiting_approval")
        self.assertIsNone(s["after"])
        self.assertIsNone(s["holdout"])
        self.assertEqual(r.load(self.root, "review"), s)
        done = r.decide(self.root, "review", True, 1)
        self.assertEqual(done["status"], "passed")
        self.assertEqual(
            (done["rev"], done["after"]["passed"], done["holdout"]["passed"]), (2, 5, 5)
        )
        self.assertEqual(done["candidate_sha256"], s["candidate_sha256"])
        self.assertEqual(r.list_jobs(self.root), [done])

    def test_reject_does_not_run_candidate(self):
        self.propose()
        with patch.object(r, "_run", side_effect=AssertionError("must not run")):
            s = r.decide(self.root, "review", False, 1)
        self.assertEqual(s["status"], "rejected")
        self.assertIsNone(s["after"])
        self.assertIsNone(s["holdout"])
        self.assertFalse(s["approved"])

    def test_holdout_blocks_plausible_wrong_edit(self):
        self.propose("10000 <= n <= 50000")
        s = r.decide(self.root, "review", True, 1)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["after"]["passed"], 5)
        self.assertEqual(s["holdout"]["passed"], 4)
        self.assertEqual(
            s["holdout"]["cases"][-1],
            {"input": 50001, "expected": 0, "actual": 800, "ok": False},
        )

    def test_public_failure_short_circuits(self):
        self.propose("n >= 20000")
        s = r.decide(self.root, "review", True, 1)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["after"]["exit_code"], 1)
        self.assertIsNone(s["holdout"])

    def test_no_difference_compares_only_original(self):
        original = self.propose("n>=10000", case="clean")
        self.assertEqual(original["status"], "unchanged")
        self.assertEqual(original["diff"], "")
        self.assertFalse(original["approved"])
        self.assertIsNone(original["after"])
        self.assertEqual(original["holdout"]["passed"], 5)
        broken = self.propose("10000<=n<=50000", job="untouched", case="cap")
        self.assertEqual(broken["status"], "failed")
        self.assertIsNone(broken["after"])
        self.assertEqual(broken["holdout"]["passed"], 4)
        self.assertEqual(
            [s["id"] for s in r.list_jobs(self.root)], ["untouched", "review"]
        )

    def test_duplicate_stale_and_invalid_approval(self):
        s = self.propose()
        with self.assertRaises(r.ConflictError):
            self.propose(job="REVIEW")
        with self.assertRaises(r.ConflictError):
            r.decide(self.root, "review", True, 2)
        for approve, rev in ((True, True), (1, 1), ("yes", 1), (True, 0)):
            with self.assertRaises(ValueError):
                r.decide(self.root, "review", approve, rev)
        self.assertEqual(r.load(self.root, "review"), s)

    def test_bad_request_never_runs_tests(self):
        with patch.object(r, "_run", side_effect=AssertionError("must not run")):
            for params in (
                ("../bad", "shipping", "bug", "n>0"),
                ("bad", "missing", "bug", "n>0"),
                ("bad", "shipping", "other", "n>0"),
                ("bad", "shipping", "bug", "n==n"),
                ("bad", "shipping", "bug", "n>0", "bad\norigin"),
            ):
                with self.assertRaises(ValueError):
                    r.create(self.root, *params)
            with self.assertRaises(r.MissingError):
                r.load(self.root, "unknown")
        self.assertEqual(r.list_jobs(self.root), [])

    def test_competing_approvals_one_winner(self):
        self.propose()

        def review():
            try:
                return r.decide(self.root, "review", True, 1)["status"]
            except r.ConflictError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(review) for _ in range(2)]
            self.assertCountEqual([f.result() for f in futures], ["passed", "conflict"])

    def test_changed_patch_blocked_even_if_outer_checksum_updated(self):
        s = self.propose()
        s["diff"] = s["diff"].replace("9999 < n", "9998 < n")
        body = r._serialize(s)
        db = sqlite3.connect(self.root / "reviews.sqlite3")
        try:
            with db:
                db.execute(
                    "UPDATE reviews SET body=?, checksum=?", (body, r._digest(body))
                )
        finally:
            db.close()
        with (
            patch.object(r, "_run", side_effect=AssertionError("must not run")),
            self.assertRaises(ValueError),
        ):
            r.decide(self.root, "review", True, 1)

    def test_timeout_rolls_back_before_retry(self):
        initial = self.propose()
        with (
            patch.object(
                r.subprocess, "run", side_effect=subprocess.TimeoutExpired("child", 5)
            ),
            self.assertRaisesRegex(ValueError, "超时"),
        ):
            r.decide(self.root, "review", True, 1)
        self.assertEqual(r.load(self.root, "review"), initial)
        self.assertEqual(r.decide(self.root, "review", False, 1)["status"], "rejected")

    def test_cli_across_processes(self):
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(Path(r.__file__).resolve()),
            "--root",
            str(self.root),
        ]
        create = subprocess.run(
            [
                *cmd,
                "--json",
                "propose",
                "cli",
                "--task",
                "stock",
                "--case",
                "bug",
                "--expr",
                "n <= 9",
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
        s = json.loads(create.stdout)
        self.assertEqual(s["status"], "awaiting_approval")
        diff = subprocess.run(
            [*cmd, "show", "cli", "--patch"],
            capture_output=True,
            timeout=30,
            check=True,
        )
        self.assertEqual(diff.stdout.decode("utf8"), s["diff"])
        done = subprocess.run(
            [*cmd, "--json", "approve", "cli", "--rev", "1"],
            capture_output=True,
            timeout=30,
            check=True,
        )
        self.assertEqual(json.loads(done.stdout)["status"], "passed")


if __name__ == "__main__":
    unittest.main()
