"""Regression checks for the 1.0 queue, source associations and exact boundaries."""
import asyncio
from contextlib import closing
import hashlib
import itertools
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import launch05
import console05
import repair04 as r
from lab import guard10 as g, release10 as rel


class BoundaryContract(unittest.TestCase):
    def test_zero_is_nonnegative_and_not_positive(self):
        for raw, effective in [("0 <= n <= 50", "n <= 50"), ("50 >= n >= 0", "n <= 50"),
                               ("0 <= n < 51", "n < 51"), ("50 >= n", "n <= 50"),
                               ("0 < n <= 50", "0 < n <= 50"), ("1 <= n <= 50", "1 <= n <= 50")]:
            with self.subTest(raw=raw):
                self.assertEqual(g.effective(r.normalize(raw), generated=True), effective)
        for raw in ("1 <= n <= 50", "0 < n <= 50"):
            self.assertEqual(g.plan(g.TASKS["page"], raw)["witness"]["n"], 0)

    def test_const_ceiling_is_not_an_input_ceiling(self):
        with self.assertRaises(ValueError):
            r.normalize("n < 1000000")
        value = g.plan(g.TASKS["shipping"], "10000 <= n <= 999999")
        self.assertEqual(value["witness"], dict(n=1000000, expected=0, actual=800))

    def test_manual_holes_require_more_than_four_points(self):
        for task, expr, witness in [("page", "2 != n <= 50", 2),
                                    ("shipping", "10000 <= n != 42000", 42000)]:
            report = g.plan(g.TASKS[task], expr)
            self.assertEqual(report["four_passed"], 4)
            self.assertEqual(report["witness"]["n"], witness)
            with self.assertRaises(g.FormatError):
                g.effective(expr, generated=True)

    def test_both_sides_every_manual_operator_against_tiny_exhaustion(self):
        # Independent brute force: two constants <=10 imply a stable tail for x>=11.
        tasks = []
        for op in ("<", ">="):
            public = [(x, int((x < 5) == (op == "<"))) for x in range(11)]
            tasks.append(dict(yes=1, no=0, sources={"clean": "n "+op+" 5"}, public=public))
        for left, right, a, b in itertools.product(g.OPS, g.OPS, (0, 2, 4, 5, 10), (0, 1, 4, 5, 7, 10)):
            raw = f"{a} {left} n {right} {b}"
            for task in tasks:
                first = next((x for x in range(12)
                              if (g.OPS[left](a, x) and g.OPS[right](x, b)) !=
                              (x < 5 if task is tasks[0] else x >= 5)), None)
                report = g.plan(task, g.effective(raw))
                self.assertEqual((report["witness"] or {}).get("n"), first, raw)

    def test_inconsistent_or_unresolved_reference_fails_closed(self):
        for override in (dict(public=[(0, 1), (51, 0)]), dict(public=[(50, 0), (51, 1)]),
                         dict(public=[(50, 1), (51, 0), (52, 1)]), dict(no=1),
                         dict(sources={"clean": "n <= 51"})):
            with self.assertRaises(ValueError):
                g.plan({**g.TASKS["page"], **override}, "n <= 50")

    def test_candidate_plan_does_not_consult_holdouts(self):
        task = g.TASKS["page"]
        self.assertEqual(g.plan(task, "n < 50"), g.plan({**task, "hidden": object()}, "n < 50"))

    def test_invalid_generation_is_not_completed_by_guessing(self):
        for item in ("<= 1536", "", "n <= -3", "n <= 1536\n", "1 < n > 4", "n + 2", None):
            with self.assertRaises(g.FormatError):
                r.from_answer(None, "ignored", "pixel", "bug", {"text": item, "reason": "stop", "model":g.MODEL})
        for changed in ({}, {"model":"other"}, {"model":g.MODEL, "reason":"length"}):
            with self.assertRaises(g.FormatError):
                r.from_answer(None, "ignored", "page", "bug", {"text":"n <= 50", "reason":"stop", **changed})

    def test_precommitted_qualification(self):
        summary = rel.verify()
        self.assertEqual(summary["first"]["recovered"], list(rel.CASES[:3]))
        self.assertEqual(summary["first"]["accepted"], 108)
        self.assertEqual(summary["new_api_calls"], 0)
        self.assertEqual(summary["grid"]["previous_misses"], 24)
        self.assertEqual(summary["stress"]["four_only_misses"], 24)
        with self.assertRaises(ValueError):
            rel.verify(save=True)


class Queue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_actual_pagination_records_and_correct_noop(self):
        for key in rel.CASES[:3]:
            state = r.from_record(self.root, key, key)
            self.assertEqual(state["intake"]["raw"], "0 <= n <= 50")
            self.assertEqual(state["expression"], "n <= 50")
            self.assertEqual(state["intake"]["source"]["record_id"], key)
            if state["case"] == "clean":
                self.assertEqual((state["diff"], state["status"], state["rev"]), ("", "unchanged", 1))
                self.assertIsNone(state["after"])
                with self.assertRaises(r.ConflictError):
                    r.decide(self.root, key, True, 1)
            else:
                self.assertEqual(state["status"], "awaiting_approval")
                self.assertTrue(all(state[k] is None for k in ("after","holdout","gate")))
                state = r.decide(self.root, key, True, 1)
                self.assertEqual(state["status"], "passed")
                self.assertEqual(state["after"]["passed"], 5)
            self.assertTrue(state["gate"]["equivalent"])
            self.assertEqual(r.load(self.root, key), state)

    def test_pixel_feedback_is_a_new_review_not_a_score_overwrite(self):
        bad, wrong = rel.CASES[3:]
        with self.assertRaises(g.FormatError):
            r.from_record(self.root, "bad", bad)
        self.assertFalse(r.list_jobs(self.root))
        original = r.from_record(self.root, "wrong", wrong)
        self.assertEqual(original["status"], "failed")
        self.assertEqual(original["gate"]["witness"], dict(n=1536, expected=1, actual=0))
        self.assertIsNone(original["holdout"])
        for parent in (bad, wrong):
            proposal = r.from_record(self.root, parent, "08-feedback-"+parent)
            self.assertEqual(proposal["intake"]["source"]["parent"], parent)
            self.assertIsNone(proposal["gate"])
            self.assertEqual(r.decide(self.root, parent, True, 1)["status"], "passed")
        self.assertEqual(original, r.load(self.root, "wrong"))

    def test_rejection_and_stale_revisions_never_execute_patch(self):
        key = rel.CASES[0]
        initial = r.from_record(self.root, key, key)
        with patch.object(r, "_run", side_effect=AssertionError("Executed after rejection")):
            rejected = r.decide(self.root, key, False, initial["rev"])
            with self.assertRaises(r.ConflictError):
                r.decide(self.root, key, True, 1)
        self.assertEqual(rejected["status"], "rejected")
        self.assertIsNone(rejected["gate"])

    def test_timeout_does_not_commit_partial_gate(self):
        pending = r.create(self.root, "timeout", "shipping", "bug", "n >= 10000")
        original = r._run
        def slow(task, program, suite):
            if any(n == g.FAR for n, _ in suite):
                with patch.object(r.subprocess, "run", side_effect=subprocess.TimeoutExpired("child", r._TIMEOUT)):
                    return original(task, program, suite)
            return original(task, program, suite)
        with patch.object(r, "_run", side_effect=slow), self.assertRaisesRegex(ValueError, "超时"):
            r.decide(self.root, "timeout", True, 1)
        self.assertEqual(r.load(self.root,"timeout"), pending)

    def test_gate_inconsistency_is_atomic(self):
        original = r.create(self.root, "x", "shipping", "bug", "n >= 10000")
        real = r._run
        def disagree(task, code, suite):
            if any(n == g.FAR for n, _ in suite):
                return dict(cases=[])
            return real(task, code, suite)
        with patch.object(r, "_run", side_effect=disagree), self.assertRaisesRegex(ValueError, "不一致"):
            r.decide(self.root, "x", True, 1)
        self.assertEqual(original, r.load(self.root, "x"))
        self.assertEqual(r.decide(self.root, "x", True, 1)["status"], "passed")

    def test_more_than_ten_points_changes_the_outcome(self):
        for job, task, expression, n in [("cap","shipping","9999 < n <= 50001",50002),
                                          ("hole","page","2 != n <= 50",2)]:
            x = r.create(self.root, job, task, "bug", expression)
            y = r.decide(self.root, job, True, x["rev"])
            self.assertEqual((y["after"]["passed"], y["holdout"]["passed"]), (5, 5))
            self.assertEqual((y["status"], y["gate"]["witness"]["n"]), ("failed", n))

    def replace(self, s):
        body = r._serialize(s)
        with closing(sqlite3.connect(self.root/"reviews.sqlite3")) as db, db:
            db.execute("UPDATE reviews SET body=?, checksum=? WHERE job=?", (body, r._digest(body), s["id"]))

    def test_old_pending_keeps_exact_diff_and_gains_gate(self):
        row = r.create(self.root, "old", "shipping", "bug", "9999 < n <= 50001")
        for k in ("contract","intake","gate"):
            row.pop(k)
        self.replace(row)
        self.assertEqual(r.load(self.root,"old"), row)
        upgraded = r.decide(self.root,"old",True,1)
        self.assertEqual(upgraded["diff"], row["diff"])
        self.assertEqual((upgraded["intake"]["kind"],upgraded["status"]), ("literal","failed"))

    def test_binding_when_checksum_is_recomputed(self):
        r.from_record(self.root, "x", rel.CASES[1])
        result = r.decide(self.root, "x", True, 1)
        for field in ("source", "result", "gate", "downgrade", "approval"):
            s = json.loads(json.dumps(result))
            if field == "source":
                s["intake"]["source"]["prompt_sha256"] = "f"*64
            if field == "result":
                s["after"]["cases"][0]["actual"] = 42
            if field == "gate":
                s["gate"]["witness"] = {"n": 0}
            if field == "downgrade":
                del s["contract"]
            if field == "approval":
                s["approved"] = 1
            self.replace(s)
            with self.assertRaises(ValueError):
                r.load(self.root,"x")

    def test_recorded_route_strict_approval_and_export(self):
        async def perform():
            transport = httpx.ASGITransport(app=console05.create_app(self.root))
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as c:
                endpoint="/api/condition-records"
                sources = (await c.get(endpoint)).json()
                self.assertEqual(len(sources), 120)
                self.assertEqual(len((await c.get("/api/tasks")).json()), 6)
                self.assertEqual(len((await c.get("/api/tasks?extended=true")).json()), 14)
                self.assertTrue(all("hidden" not in x and "gate" not in x for x in sources))
                obj = {"record_id": rel.CASES[0], "id": "trial"}
                for extra in ({"approve":True},{"task_id":"stock"},{"expression":"n < 50"},
                              {"record_id":"unknown"},{"record_id":rel.CASES[3]}):
                    self.assertEqual((await c.post(endpoint,json={**obj, **extra})).status_code, 422)
                self.assertFalse((await c.get("/api/jobs")).json())
                created = await c.post(endpoint, json=obj)
                self.assertEqual(created.status_code,201)
                self.assertIsNone(created.json()["gate"])
                link = "/api/jobs/trial"
                response = await c.post(link+"/decision", json={"rev":1,"approve":True})
                self.assertEqual(response.json()["status"],"passed")
                receipt = await c.get(link+"/evidence")
                self.assertEqual(hashlib.sha256(receipt.content).hexdigest(), receipt.headers["x-content-sha256"])
                self.assertEqual(receipt.json(), response.json())
        asyncio.run(perform())

    def test_review_launcher(self):
        cmd = (rel.ROOT / "Start-Review.cmd").read_text("ascii")
        self.assertEqual(cmd.count("launch05.py --review"), 2)
        self.assertNotIn("--deepseek", cmd)
        with patch.object(launch05, "build_opener") as builder, patch.object(launch05.webbrowser,"open") as opened:
            builder.return_value.open.return_value.__enter__.return_value.read.return_value = b"TaskProof"
            for flag, suffix in [(True,""), (False,"studio")]:
                class Process:
                    def poll(self):
                        return None
                launch05.open_when_ready(Process(),8765,flag)
                opened.assert_called_with("http://127.0.0.1:8765/"+suffix)
        denied = subprocess.run([sys.executable,"-B","-X","utf8","launch05.py","--review","--deepseek"],
                                cwd=rel.ROOT, capture_output=True, timeout=30)
        self.assertEqual(denied.returncode, 2)

    def test_record_cli(self):
        cmd = [sys.executable, "-B", "-X", "utf8", "repair04.py", "--root", str(self.root),
               "--json","record","cli","--record-id","05-page-clean"]
        result = subprocess.run(cmd, cwd=rel.ROOT, capture_output=True, timeout=60, check=True)
        self.assertEqual(json.loads(result.stdout)["status"],"unchanged")


if __name__ == "__main__":
    unittest.main()
