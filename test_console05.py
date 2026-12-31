"""In-process ASGI requests using the real SQLite store and the real fixture runner."""

import asyncio
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import console05
import repair04

HOST = "http://127.0.0.1:8765"
BASE = {
    "id": "proof-05",
    "task_id": "shipping",
    "case": "bug",
    "expression": "n >= 10000",
}
JOBS = "/api/jobs"
JOB = JOBS + "/proof-05"
DECIDE = JOB + "/decision"


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = console05.create_app(self.root)

    def request(self, method, path, **kwargs):
        async def dispatch():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url=HOST
            ) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(dispatch())

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, obj, **kwargs):
        return self.request("POST", path, json=obj, **kwargs)

    def propose(self, **overrides):
        r = self.post(
            JOBS,
            {**BASE, **overrides},
            headers={"origin": HOST, "sec-fetch-site": "same-origin"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_page_and_assets_are_self_contained(self):
        home = self.get("/")
        self.assertIn("任务审批与验收", home.text)
        self.assertIn("script-src 'self'", home.headers["Content-Security-Policy"])
        self.assertIn("no-store", home.headers["Cache-Control"])
        self.assertIn("text/css", self.get("/style.css").headers["Content-Type"])
        js = self.get("/app.js").text
        self.assertIn("下载证据", js)
        self.assertNotIn("innerHTML", js)
        for path in (
            "/console05.py",
            "/runs04/reviews.sqlite3",
            "/docs",
            "/openapi.json",
        ):
            self.assertEqual(self.get(path).status_code, 404)

    def test_catalog_empty_list_and_missing(self):
        catalog = self.get("/api/tasks").json()
        self.assertEqual({t["id"] for t in catalog}, set(console05.cases03.TASKS))
        self.assertIn(
            "n > 10000",
            next(t for t in catalog if t["id"] == "shipping")["sources"]["bug"],
        )
        self.assertTrue(
            all(set(t) == {"id", "name", "spec", "sources"} for t in catalog)
        )
        self.assertEqual(self.get(JOBS).json(), [])
        self.assertEqual(self.get(JOB).status_code, 404)
        self.assertEqual(self.get(JOB + "/evidence").status_code, 404)
        self.assertEqual(self.get(JOBS + "/.unknown").status_code, 422)

    def test_single_decision_and_evidence(self):
        s = self.propose()
        self.assertEqual(
            (s["rev"], s["status"], s["origin"]), (1, "awaiting_approval", "web")
        )
        self.assertIn("+    return 0 if n >= 10000 else 800", s["diff"])
        self.assertEqual(s["before"]["passed"], 4)
        self.assertIsNone(s["after"])
        self.assertIsNone(s["holdout"])
        data = {"rev": s["rev"], "approve": True}
        accepted = self.post(DECIDE, data).json()
        self.assertEqual((accepted["rev"], accepted["status"]), (2, "passed"))
        self.assertEqual([accepted[k]["passed"] for k in ("after", "holdout")], [5, 5])
        self.assertEqual(self.post(DECIDE, data).status_code, 409)
        self.assertEqual(
            self.post(DECIDE, {"rev": 2, "approve": False}).status_code, 409
        )
        self.assertEqual(self.get(JOB).json(), accepted)
        evidence = self.get(JOB + "/evidence")
        self.assertEqual(evidence.json(), accepted)
        self.assertIn("proof-05-r2.json", evidence.headers["content-disposition"])
        self.assertEqual(
            evidence.headers["x-content-sha256"],
            hashlib.sha256(evidence.content).hexdigest(),
        )

    def test_cli_created_job_visible_filterable_and_rejectable(self):
        repair04.create(
            self.root, "proof-05", "shipping", "bug", "n >= 10000", "manual"
        )
        self.propose(id="stock", task_id="stock", expression="n < 10")
        items = self.get(
            JOBS, params={"q": "免邮", "status": "awaiting_approval"}
        ).json()
        self.assertEqual([s["id"] for s in items], ["proof-05"])
        self.assertEqual(items[0]["origin"], "manual")
        self.assertNotIn("candidate", items[0])
        self.assertEqual(self.get(JOBS + "?q=STOCK").json()[0]["id"], "stock")
        self.assertEqual(self.get(JOBS + "?status=nope").status_code, 422)
        with patch.object(
            repair04, "_run", side_effect=AssertionError("rejected candidate ran")
        ):
            rejected = self.post(DECIDE, {"approve": False, "rev": 1}).json()
        self.assertEqual(rejected["status"], "rejected")
        self.assertIsNone(rejected["after"])
        self.assertIsNone(rejected["holdout"])

    def test_reject_cap_candidate_after_approval(self):
        self.propose(expression="10000 <= n <= 50000")
        state = self.post(DECIDE, {"rev": 1, "approve": True}).json()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["after"]["passed"], 5)
        self.assertEqual(state["holdout"]["passed"], 4)
        self.assertEqual(
            state["holdout"]["cases"][-1],
            {"input": 50001, "expected": 0, "actual": 800, "ok": False},
        )

    def test_unchanged_without_approval(self):
        s = self.propose(case="clean")
        self.assertEqual(s["status"], "unchanged")
        self.assertFalse(s["diff"])
        self.assertFalse(s["approved"])
        self.assertIsNone(s["after"])
        self.assertEqual(s["holdout"]["passed"], 5)
        self.assertEqual(
            self.post(DECIDE, {"rev": 1, "approve": True}).status_code, 409
        )

    def test_strict_request_fields(self):
        for fields in (
            {"id": ".."},
            {"origin": "model"},
            {"task_id": "bogus"},
            {"case": "other"},
            {"expression": "abs(n) > 5"},
            {"expression": "n > " + "1" * 65},
            {"approved": True},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.post(JOBS, {**BASE, **fields}).status_code, 422)
        self.assertEqual(self.get(JOBS).json(), [])
        self.propose()
        self.assertEqual(self.post(JOBS, BASE).status_code, 409)
        for obj in (
            {"rev": 1, "approve": "false"},
            {"approve": False},
            {"rev": True, "approve": False},
            {"rev": 1, "approve": 1},
            {"rev": 1, "approve": True, "diff": "changed"},
        ):
            self.assertEqual(self.post(DECIDE, obj).status_code, 422)
        self.assertEqual(
            self.post(DECIDE, {"rev": 999, "approve": True}).status_code, 409
        )
        self.assertEqual(self.get(JOB).json()["status"], "awaiting_approval")

    def test_http_envelope(self):
        for headers in (
            {"host": "localhost.example"},
            {"origin": "null"},
            {"origin": "http://127.0.0.1:4444"},
            {"sec-fetch-site": "cross-site"},
            {"host": "0.0.0.0"},
            {"origin": "https://example.invalid"},
        ):
            self.assertEqual(self.post(JOBS, BASE, headers=headers).status_code, 403)
        self.assertEqual(self.get(JOBS, headers={"host": "localhost"}).status_code, 200)
        self.assertEqual(self.request("POST", JOBS, content=b"{}").status_code, 415)
        self.assertEqual(self.post(JOBS, {"blob": "a" * 5000}).status_code, 413)
        for raw in (b"{", b"[]", b'{"id":"x","id":"y"}', b'{"id":"\\ud800"}'):
            r = self.request(
                "POST", JOBS, content=raw, headers={"Content-Type": "application/json"}
            )
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.get(JOBS).json(), [])

    def test_store_error_is_redacted(self):
        with patch.object(
            repair04, "list_jobs", side_effect=sqlite3.DatabaseError("internal-info")
        ):
            r = self.get(JOBS)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("internal-info", r.text)


if __name__ == "__main__":
    unittest.main()
