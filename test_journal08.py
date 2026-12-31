"""Real SQLite and fixture runner, no generative model required."""

from __future__ import annotations

import copy
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab import compare08 as paired
from lab import journal08 as api
from lab import rounds
from lab.runtime import read

TEACH = {
    "mode": "guided",
    "task": "pixels",
    "arm": "script",
    "first": 17,
    "policy": "feedback",
}
ARC = {
    "mode": "archive",
    "task": "index",
    "arm": "coder",
    "first": 17,
    "policy": "feedback",
}


def vote(s, yes=True):
    return {"approve": yes, "patch_sha256": s["steps"][-1]["proposal"]["patch_sha256"]}


class JournalTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.j = api.Journal(self.root)

    def test_pending_does_not_run_patch(self):
        s = self.j.create(TEACH)
        s = self.j.advance(s["id"], s["rev"])
        self.assertEqual(s["status"], "awaiting_approval")
        self.assertIsNone(s["steps"][0]["result"]["public"])
        self.assertIsNone(s["steps"][0]["meta"])
        self.assertEqual(set(s["steps"][0]["answer"]), {"text"})

    def test_job_id(self):
        with self.assertRaises(ValueError):
            self.j.history("../db")
        with self.assertRaises(api.Missing):
            self.j.history("0" * 32)

    def test_fixed_config(self):
        for x in [
            {"task": "index"},
            {"first": True},
            {"arm": "base"},
            {"policy": "blind"},
            {"input": "manual"},
        ]:
            with self.assertRaises(ValueError):
                self.j.create({**TEACH, **x})

    def test_incorrect_hash(self):
        s = self.j.create(TEACH)
        job = s["id"]
        s = self.j.advance(job, 1)
        with self.assertRaises(api.Conflict):
            self.j.decide(job, 2, {"approve": True, "patch_sha256": "0" * 64})
        self.assertEqual(self.j.head(job)["rev"], 2)

    def test_cas(self):
        job = self.j.create(TEACH)["id"]
        s = self.j.advance(job, 1)
        prev = self.j.head(job)
        self.j.decide(job, 2, vote(s, False))
        with self.assertRaises(api.Conflict):
            self.j.decide(job, 2, vote(s))
        with self.assertRaises(api.Conflict):
            self.j.append(api.event(job, "decision", vote(s, False), {}, prev))
        with self.assertRaises(api.Conflict):
            self.j.advance(job, 3)
        self.assertEqual(self.j.head(job)["state"]["status"], "rejected")

    def test_resume_with_fresh_handle(self):
        job = self.j.create(TEACH)["id"]
        s = self.j.advance(job, 1)
        s = self.j.decide(job, s["rev"], vote(s))
        self.assertEqual(s["status"], "needs_retry")
        other = api.Journal(self.root)
        s = other.advance(job, 3)
        s = other.decide(job, s["rev"], vote(s))
        self.assertEqual(s["status"], "passed")
        self.assertEqual(api.verify_bundle(other.history(job)), s)
        self.assertEqual(s["rev"], 5)
        self.assertEqual(self.j.recent()[0]["status"], "passed")

    def test_hidden_stop(self):
        s = self.j.create({**TEACH, "mode": "near"})
        job = s["id"]
        s = self.j.advance(job, 1)
        s = self.j.decide(job, 2, vote(s))
        self.assertEqual(s["status"], "hidden_failed")
        self.assertEqual(s["steps"][0]["result"]["public"]["passed"], 5)
        with self.assertRaises(api.Conflict):
            self.j.advance(job, 3)

    def test_no_live_fallback(self):
        job = self.j.create({**ARC, "mode": "live"})["id"]
        with (
            patch("lab.journal08.live", side_effect=RuntimeError("unavailable")),
            self.assertRaises(RuntimeError),
        ):
            self.j.advance(job, 1)
        self.assertEqual(self.j.head(job)["rev"], 1)

    def test_fake_live_rejected(self):
        s = api.start({**ARC, "mode": "live"})
        raw = api.script(api.start(TEACH))
        with self.assertRaises(ValueError):
            api.draft(s, raw)

    def test_tamper_data(self):
        job = self.j.create(TEACH)["id"]
        self.j.advance(job, 1)
        hist = self.j.history(job)
        hist["events"][-1]["state"]["status"] = "passed"
        with self.assertRaises(ValueError):
            api.verify_bundle(hist)

    def test_rehash_does_not_bypass_replay(self):
        job = self.j.create(TEACH)["id"]
        self.j.advance(job, 1)
        bundle = self.j.history(job)
        e = bundle["events"][-1]
        e["state"]["status"] = "passed"
        fake = api.event(job, "draft", e["payload"], e["state"], bundle["events"][0])
        bundle["events"][-1] = fake
        bundle["head"] = fake["sha256"]
        with self.assertRaises(ValueError):
            api.verify_bundle(bundle)

    def test_edited_sqlite(self):
        job = self.j.create(TEACH)["id"]
        db = sqlite3.connect(self.j.db)
        with db:
            db.execute(
                "UPDATE turns SET data=replace(data,'ready','passed') WHERE job=?",
                (job,),
            )
        db.close()
        with self.assertRaises(ValueError):
            self.j.head(job)

    def test_replay_evidence(self):
        s = self.j.create(ARC)
        job = s["id"]
        with patch("lab.journal08.live", side_effect=AssertionError):
            for r in range(3):
                s = self.j.advance(job, s["rev"])
                self.assertTrue(s["steps"][-1]["source"].startswith("archive:"))
                if s["status"] == "awaiting_approval":
                    s = self.j.decide(job, s["rev"], vote(s))
                if s["status"] != "needs_retry":
                    break
        self.assertEqual(api.verify_bundle(self.j.history(job)), s)
        trace = next(
            t
            for t in read(paired.ROOT / "traces.json")
            if t["task"] == "index" and t["arm"] == "coder" and t["first"] == 17
        )
        self.assertEqual(s["status"], trace["feedback"]["status"])
        self.assertEqual(len(s["steps"]), len(trace["feedback"]["steps"]))

    def test_blind_no_new_feedback(self):
        s = self.j.create({**ARC, "policy": "blind"})
        job = s["id"]
        s = self.j.advance(job, s["rev"])
        s = self.j.decide(job, s["rev"], vote(s))
        s = self.j.advance(job, s["rev"])
        self.assertEqual(s["steps"][-1]["feedback"], [])
        self.assertEqual(s["status"], "repeated")

    def test_changed_archive(self):
        state = api.start(ARC)
        answer = copy.deepcopy(api.archive(state))
        answer["answer"]["text"] = "col.upper()"
        with self.assertRaises(ValueError):
            api.draft(state, answer)

    def test_corrupt_retries(self):
        plan = read(paired.ROOT / "plan.json")
        data = read(paired.ROOT / "base.json")
        data["events"][0]["request"]["prompt"] = "bad"
        records = paired.initial(paired.ROOT.parent / "evidence07")
        with self.assertRaisesRegex(ValueError, "Retry prompt mismatch"):
            paired.run("base", records, plan, data)

    def test_budget(self):
        rows = read(paired.ROOT / "traces.json")
        self.assertEqual(len(rows), 36)
        for r in rows:
            self.assertEqual(r["feedback"]["steps"][0], r["blind"]["steps"][0])
            for policy in rounds.POLICIES:
                trace = r[policy]
                self.assertLessEqual(len(trace["steps"]), rounds.BUDGET)
                self.assertEqual(trace["status"], rounds.status(trace["steps"]))
                for step in trace["steps"][:-1]:
                    self.assertIn(step["result"]["status"], rounds.RETRYABLE)
                if policy == "blind":
                    self.assertTrue(
                        all(
                            s["source"] == "v07" and not s["feedback"]
                            for s in trace["steps"]
                        )
                    )
