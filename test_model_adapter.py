"""All requests go to an ephemeral loopback mock. No gateway or key is needed."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import model_adapter as adapter
from fixture import ORIGINAL, SPEC


INITIAL = {"spec": SPEC, "source": None, "before": None, "history": []}
ALLOWED = ["inspect_source", "run_tests", "finish"]
TEST_TOKEN = "mock-only-not-a-key"


def reply(name="inspect_source", arguments="{}"):
    call = {"type": "function", "id": "mock-call", "function": {
        "name": name, "arguments": arguments,
    }}
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return {"choices": [{"message": message, "finish_reason": "tool_calls"}]}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        server.received.append((self.path, self.headers, body))
        if server.stall:
            server.stall.wait(2)
            return
        self.send_response(server.status)
        self.send_header("Content-Type", "application/json")
        if server.status == 307:
            self.send_header("Location", "/should-not-follow")
        if server.length:
            self.send_header("Content-Length", str(len(server.body)))
        self.end_headers()
        self.wfile.write(server.body)


class ModelAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.server.received = []
        self.server.body = json.dumps(reply()).encode()
        self.server.status = 200
        self.server.length = True
        self.server.stall = None
        self.config = {
            "TASKPROOF_MODEL": "mock-model",
            "TASKPROOF_ENDPOINT": f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions",
            "OPENAI_API_KEY": "must-not-be-used",
        }
        self.enterContext(patch.object(adapter, "environ", self.config))

    def test_request_only_contains_observation_and_available_tools(self):
        self.assertEqual(adapter.choose(INITIAL, ALLOWED), "inspect_source")
        (path, headers, body), = self.server.received
        self.assertEqual(path, "/v1/chat/completions")
        self.assertNotIn("Authorization", headers)
        payload = json.loads(body)
        self.assertEqual(payload["model"], "mock-model")
        system, user = payload["messages"]
        self.assertEqual(system["role"], "system")
        self.assertEqual(user["role"], "user")
        self.assertEqual(json.loads(user["content"]), INITIAL)
        self.assertEqual([t["function"]["name"] for t in payload["tools"]], ALLOWED)
        self.assertEqual(payload["tool_choice"], "required")
        self.assertIs(payload["parallel_tool_calls"], False)
        self.assertNotIn(b"must-not-be-used", body)

    def test_review_and_finish(self):
        self.config["TASKPROOF_KEY"] = TEST_TOKEN
        observation = {
            "spec": SPEC, "source": ORIGINAL, "history": ["run_tests", "inspect_source"],
            "before": {"exit_code": 1, "cases": [
                {"input": 10000, "expected": 0, "actual": 800, "ok": False},
            ]},
        }
        allowed = ["propose_boundary_fix", "finish"]
        for name in allowed:
            self.server.body = json.dumps(reply(name, " { } ")).encode()
            self.assertEqual(adapter.choose(observation, allowed), name)
            _, headers, body = self.server.received[-1]
            self.assertEqual(headers["Authorization"], "Bearer " + TEST_TOKEN)
            self.assertNotIn(TEST_TOKEN.encode(), body)
            self.assertEqual(json.loads(json.loads(body)["messages"][1]["content"]), observation)

    def test_select_run_tests(self):
        observation = dict(INITIAL, source=ORIGINAL, history=["inspect_source"])
        self.server.body = json.dumps(reply("run_tests")).encode()
        self.assertEqual(adapter.choose(observation, ["run_tests", "finish"]), "run_tests")

    def test_invalid_decisions(self):
        duplicate = reply()
        duplicate["choices"][0]["message"]["tool_calls"] *= 2
        truncated = reply()
        truncated["choices"][0]["finish_reason"] = "length"
        for invalid in (
            duplicate, truncated, {"choices": reply()["choices"] * 2},
            {"choices": [{"message": {"content": "run_tests"}}]},
            {"choices": [{"message": {"tool_calls": []}}]},
            reply("unknown"), reply("propose_boundary_fix"),
            reply(arguments='{"path":"unwanted"}'), reply(arguments={}),
            reply(arguments="[]"), reply(arguments="not JSON"), None,
            dict(reply(), invalid=float("nan")), dict(reply(), error="invalid"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.server.body = json.dumps(invalid).encode()
                adapter.choose(INITIAL, ALLOWED)

    def test_malformed_responses(self):
        for body in (b"", b"\xff", b"not json", b'{"choices": [], "choices": []}'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.server.body = body
                adapter.choose(INITIAL, ALLOWED)

    def test_invalid_local_inputs_never_sent(self):
        for allowed in ([], ["unknown"], ["finish", "finish"], [None]):
            with self.subTest(allowed=allowed), self.assertRaises(ValueError):
                adapter.choose(INITIAL, allowed)
        for observation in (
            dict(INITIAL, logs="private"), dict(INITIAL, before={"stderr": ""}),
            dict(INITIAL, spec="unrelated"), dict(INITIAL, source="unrelated"),
        ):
            with self.assertRaises(ValueError):
                adapter.choose(observation, ALLOWED)
        self.assertFalse(self.server.received)

    def test_no_configuration_fallback(self):
        for name in ("TASKPROOF_MODEL", "TASKPROOF_ENDPOINT"):
            with patch.dict(self.config, {name: ""}), self.assertRaises(ValueError):
                adapter.choose(INITIAL, ALLOWED)
        self.assertFalse(self.server.received)

    def test_unsafe_endpoints_never_connect(self):
        with patch("http.client.HTTPConnection.connect", side_effect=AssertionError):
            for url in (
                "http://192.0.2.1/v1/chat/completions", "http://example.invalid/v1/chat/completions",
                "file:///v1/chat/completions", "http://user@127.0.0.1/v1/chat/completions",
                "http://localhost:99999/v1/chat/completions", "http://127.0.0.1/v1", "",
            ):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    self.config["TASKPROOF_ENDPOINT"] = url
                    adapter.choose(INITIAL, ALLOWED)

    def test_redirect_and_error_do_not_leak_or_retry(self):
        self.config["TASKPROOF_KEY"] = TEST_TOKEN
        self.server.body = TEST_TOKEN.encode()
        for status in (307, 401, 500):
            self.server.status = status
            self.server.received.clear()
            with self.assertRaises(RuntimeError) as exc:
                adapter.choose(INITIAL, ALLOWED)
            self.assertNotIn(TEST_TOKEN, str(exc.exception))
            self.assertEqual(len(self.server.received), 1)

    def test_response_limit_with_and_without_length(self):
        self.server.body = b" " * (adapter._MAX_BYTES + 1)
        for include_length in (True, False):
            self.server.length = include_length
            with self.assertRaisesRegex(RuntimeError, "too large"):
                adapter.choose(INITIAL, ALLOWED)

    def test_timeout(self):
        self.server.stall = threading.Event()
        self.addCleanup(self.server.stall.set)
        with patch.object(adapter, "_TIMEOUT", 0.1), self.assertRaises(RuntimeError):
            adapter.choose(INITIAL, ALLOWED)


if __name__ == "__main__":
    unittest.main()
