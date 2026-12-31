"""Pinned public trials. Network calls and additional billing are forbidden in tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import cloud08 as cloud
from lab import deepseek08 as ds
from lab import openexp as exp
from lab import recovery08 as recovery
from lab import service08 as svc
from lab import upstream as up
from lab.runtime import read


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.net = patch(
            "lab.deepseek08.send", side_effect=AssertionError("offline only")
        )
        self.net.start()
        self.addCleanup(self.net.stop)

    def test_credential_free_payload(self):
        messages = exp.messages("index")
        request = cloud.body(messages, 40)
        self.assertEqual(request, ds.payload(cloud.MODEL))
        self.assertEqual(
            set(request), {"messages", "model", "max_tokens", "stream", "thinking"}
        )
        self.assertEqual(request["thinking"], {"type": "disabled"})
        self.assertFalse(request["stream"])
        self.assertEqual(ds.HOST, "api.deepseek.com")
        self.assertEqual(ds.PATH, "/chat/completions")
        for arg in up.SPECS["index"]["hidden"]:
            self.assertNotIn(json.dumps(arg), messages[0]["content"])

    def test_reuse_exact_demo(self):
        self.assertEqual(cloud.demo(), svc.calls()[cloud.DEMO_ID])
        self.assertEqual(cloud.demo()["total_tokens"], 250)
        self.assertEqual(cloud.demo()["answer"]["text"], "col.upper()")

    def test_no_raw_or_extra_fields(self):
        demo = cloud.demo()
        for extra in (
            {"user": "private"},
            {"api_key": "unexpected"},
            {"model": "other"},
            {"total_tokens": 251},
            {"body": "bad"},
        ):
            with self.assertRaises(ValueError):
                cloud.validate({**demo, **extra}, exp.messages("index"), 40)

    def test_rejection_before_execution(self):
        for text in (
            "col.upper() or col",
            "col.lower(); print(1)",
            "col.upper()\n.",
            "col.swapcase(",
        ):
            with self.assertRaises(ValueError):
                up.expression("index", text)

    def test_missing_cache_is_not_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            bank = cloud.Bank(tmp)
            with self.assertRaisesRegex(ValueError, "Missing recorded trial"):
                bank.ask("07-index-1", exp.messages("index"), 40)

    def test_no_double_count(self):
        bank = cloud.Bank(cloud.ROOT)
        bank.ask("07-index-1", exp.messages("index"), 40)
        with self.assertRaisesRegex(ValueError, "Repeated job"):
            bank.ask("07-index-1", exp.messages("index"), 40)

    def test_no_hidden_case_sent_to_recovery(self):
        eligible = dict(recovery.eligible())
        self.assertEqual(len(eligible), 8)
        self.assertTrue(all(not k.startswith("03-page-cap") for k in eligible))
        self.assertEqual(list(eligible.values()).count("format"), 6)
        for job, reason in eligible.items():
            messages, limit, extra = recovery.source(job, reason)
            self.assertLessEqual(limit, 40)
            self.assertNotIn("保留", extra)
            self.assertNotIn("hidden", extra)
            self.assertNotEqual(messages["blind"], messages["feedback"])
            self.assertEqual(messages["blind"][0]["role"], "user")

    def test_no_repeat_is_presented_as_new(self):
        rows = svc.rows_view()
        self.assertEqual(len({r["id"] for r in rows}), 226)
        self.assertEqual(sum(r["input"] + r["output"] for r in rows), 29612)
        self.assertEqual({r["model"] for r in rows}, {"deepseek-flash"})

    def test_syntax_and_behavior_are_different(self):
        strict = next(
            r for r in svc.get_file("condition") if r["job"] == "04-source-page"
        )
        self.assertEqual(strict["status"], "invalid")
        self.assertEqual(svc.calls()[strict["job"]]["answer"]["text"], "0 <= n <= 50")
        self.assertTrue(
            all((0 <= n <= 50) == (n <= 50) for n in (0, 1, 49, 50, 51, 200))
        )

    def test_preserve_literal_newline_failure(self):
        r = read(Path(cloud.ROOT) / "calls" / "07-sheet-2.json")
        self.assertIn("\n", r["answer"]["text"])
        self.assertIsNone(exp.decode("sheet", r["answer"]))

    def test_budget(self):
        with self.assertRaises(ValueError):
            cloud.body(exp.messages("index"), 1000)

    def test_aggregate_recovery(self):
        followup, rows, _ = svc.extra()
        self.assertEqual(followup["passed"], {"blind": 4, "feedback": 8})
        self.assertEqual(len(rows), 8)
        self.assertEqual(followup["joint"], {"00": 0, "01": 4, "10": 0, "11": 4})

    def test_recorded_server_cannot_make_request(self):
        demo = svc.archived(
            {"config": {"task": "index", "first": 1, "policy": "feedback"}, "steps": []}
        )
        self.assertEqual(demo["source"], "deepseek:recorded")
        self.assertIsNone(demo["meta"].get("api_key"))

    def test_native_comparisons(self):
        from lab.approval_ds import review

        rows = review()
        native = [r for r in rows if r["strict"] == "invalid"]
        self.assertEqual(len(native), 3)
        self.assertTrue(
            all(r["native"] == "passed" and r["hidden"] == 5 for r in native)
        )

    def test_recovery_excludes_holdout(self):
        conditions = {x["id"] for x in recovery.design()["inputs"]}
        blind = [x for x in svc.get_file("choice") if x.get("blocked")]
        self.assertEqual(len(blind), 3)
        self.assertTrue(all(x["job"] not in conditions for x in blind))
