"""Exercise the actual application middleware and Studio endpoints."""

import asyncio
import hashlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import httpx

import console05
from lab import deepseek08, service08, studio
from lab import journal08 as journal
from test_journal08 import vote

ARC = {
    "mode": "recorded",
    "task": "index",
    "arm": "deepseek-flash",
    "first": 1,
    "policy": "feedback",
}

HERE = "http://127.0.0.1:8765"
URL = "/api/studio"


class WebStudio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = console05.create_app(tmp.name)

    def api(self, path=URL, payload=None, headers=None, status=200):
        async def dispatch():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url=HERE
            ) as c:
                if payload is None:
                    return await c.get(path, headers=headers)
                return await c.post(path, json=payload, headers=headers)

        r = asyncio.run(dispatch())
        self.assertEqual(r.status_code, status, r.content[:160])
        return r

    def create(self, data=ARC):
        return URL + "/" + self.api(payload=data, status=201).json()["id"]

    def test_assets(self):
        for path in ["/studio", "/studio.js", "/studio.css"]:
            r = self.api(path)
            self.assertIn("default-src 'none'", r.headers["content-security-policy"])
            self.assertGreater(len(r.content), 500)
        self.assertIn('href="/studio"', self.api("/").text)

    def test_api_schema(self):
        self.api(payload={**ARC, "path": "other.py"}, status=422)
        self.api(payload={**ARC, "first": True}, status=422)
        self.api(payload={**ARC, "mode": "archive"}, status=422)
        self.api(payload={**ARC, "task": "arbitrary"}, status=422)
        self.api(payload={**ARC, "policy": "exhaustive"}, status=422)
        self.api(payload={**ARC, "text": "z" * 6000}, status=413)
        self.api(URL + "/unknown", status=422)
        self.api(URL + "/" + "1" * 32, status=404)

    def test_cross_origin(self):
        self.api(payload=ARC, headers={"Origin": "http://other.invalid"}, status=403)
        self.api(headers={"host": "other.invalid"}, status=403)

    def test_integration(self):
        url = self.create()
        s = self.api(url + "/next", {"rev": 1}).json()
        self.api(url + "/next", {"rev": 1}, status=409)
        self.api(url + "/decision", {"rev": 2, "approve": True}, status=422)
        self.api(
            url + "/decision",
            {"rev": 2, "approve": 1, "patch_sha256": "1" * 64},
            status=422,
        )
        self.api(
            url + "/decision",
            {"rev": 2, "approve": True, "patch_sha256": "1" * 64},
            status=409,
        )
        s = self.api(url + "/decision", {"rev": 2, **vote(s, False)}).json()
        self.assertEqual(s["status"], "rejected")
        resp = self.api(url + "/evidence")
        self.assertIn("attachment", resp.headers["Content-Disposition"])
        self.assertEqual(
            hashlib.sha256(resp.content).hexdigest(), resp.headers["X-Content-SHA256"]
        )
        self.assertEqual(journal.verify_bundle(resp.json()), s)

    def test_results(self):
        data = self.api("/api/study").json()
        self.assertEqual(data["model"], "deepseek-flash")
        self.assertEqual(data["stages"]["retries"]["pairs"], 18)
        self.assertEqual(data["stages"]["factors"]["total"], 96)
        self.assertEqual(data["stages"]["functions"]["total"], 18)
        records = self.api("/api/records").json()
        self.assertEqual(len(records), data["total"]["generations"])
        self.assertEqual({r["model"] for r in records}, {"deepseek-flash"})
        self.api("/api/report/88", status=404)

    def test_limit(self):
        with studio.SLOT:
            self.api(payload=ARC, status=429)
        self.assertEqual(len(self.api().json()["runs"]), 0)

    def test_live_timeout_and_retry(self):
        online = {**ARC, "mode": "online"}
        self.api(payload=online, status=409)
        with tempfile.TemporaryDirectory() as db:
            session = service08.Session(None)
            self.app = console05.create_app(db, session)
            url = self.create(online)
            with patch(
                "lab.cloud08.generate",
                side_effect=subprocess.TimeoutExpired("worker", 240),
            ):
                self.api(url + "/next", {"rev": 1}, status=504)
            with patch(
                "lab.cloud08.generate",
                side_effect=deepseek08.ProviderError("unavailable"),
            ):
                self.api(url + "/next", {"rev": 1}, status=502)
            self.assertEqual(self.api(url).json()["status"], "ready")
            self.assertEqual(session.left, 10)
            session.close()
            self.api(url + "/next", {"rev": 1}, status=502)

    def test_no_user_auth_or_model_override(self):
        for extra in (
            {"arm": "base"},
            {"api_key": "not-a-real-key"},
            {"endpoint": "https://invalid.example"},
            {"first": 17},
            {"mode": "guided"},
        ):
            self.api(payload={**ARC, **extra}, status=422)
        self.assertFalse(self.api().json()["online"])

    def test_replay_without_network(self):
        with patch(
            "lab.deepseek08.send", side_effect=AssertionError("unexpected network")
        ):
            url = self.create()
            wait = self.api(url + "/next", {"rev": 1}).json()
            self.assertEqual(wait["steps"][0]["answer"]["text"], "col.upper()")
            self.assertIsNone(wait["steps"][0]["result"]["public"])
            s = self.api(url + "/decision", {"rev": 2, **vote(wait, True)}).json()
            self.assertEqual(s["steps"][0]["result"]["grid"]["n"], 36556)
            self.assertEqual(s["status"], "passed")
            self.assertEqual(
                journal.verify_bundle(self.api(url + "/evidence").json()), s
            )
