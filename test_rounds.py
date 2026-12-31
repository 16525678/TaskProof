"""Policy tests use disclosed scripted answers, not counted model calls."""

import unittest

from lab import compare08 as c
from lab import rounds as r
from lab import upstream as up
from lab.openexp import messages
from lab.runtime import checksum


def stub(text):
    return {
        "text": text,
        "reason": "stop",
        "input_tokens": 1,
        "output_tokens": 1,
        "ms": 0,
    }


def take(steps, expr, review=True):
    step = r.propose("pixels", 17, steps, "feedback", stub(expr), "test")
    if review and step["result"]["status"] == "awaiting_approval":
        step = r.decide(step, "approve")
    return [*steps, step]


class TestRounds(unittest.TestCase):
    def test_rotations(self):
        self.assertEqual(r.seeds(83), (83, 17, 42))
        self.assertEqual(len(set(c.jobs())), 18)
        with self.assertRaises(ValueError):
            r.seeds(True)

    def test_initial_is_shared(self):
        for k, first in c.jobs():
            self.assertEqual(
                r.envelope(k, first, [], "blind"), r.envelope(k, first, [], "feedback")
            )

    def test_bad_syntax_not_executed(self):
        self.assertEqual(r.status(take([], "not an expression")), "invalid")

    def test_wait(self):
        history = take([], up.SPECS["pixels"]["true"], False)
        self.assertEqual(r.status(history), "awaiting_approval")
        self.assertIsNone(history[0]["result"]["public"])
        with self.assertRaises(ValueError):
            take(history, up.SPECS["pixels"]["broken"])

    def test_reject_removes_retry(self):
        step = take([], up.SPECS["pixels"]["true"], False)[0]
        done = r.decide(step, "reject", lambda _: self.fail())
        self.assertEqual(r.status([done]), "rejected")
        with self.assertRaises(ValueError):
            r.decide(done, "approve")

    def test_tamper(self):
        step = take([], up.SPECS["pixels"]["true"], False)[0]
        step["proposal"]["diff"] += "\n"
        with self.assertRaises(ValueError):
            r.decide(step, "approve", lambda _: self.fail())

    def test_duplicate(self):
        expr = up.SPECS["pixels"]["broken"]
        a = take([], expr)
        self.assertEqual(r.status(a), "needs_retry")
        self.assertEqual(r.status(take(a, expr)), "repeated")

    def test_repair(self):
        steps = take([], "math.floor(value * dpi / 71)")
        self.assertEqual(r.status(steps), "needs_retry")
        self.assertEqual(r.feedback(steps, "blind"), [])
        feedback = r.feedback(steps, "feedback")
        self.assertTrue(1 <= len(feedback[0]["public_errors"]) <= 2)
        self.assertEqual(set(feedback[0]), {"candidate", "public_errors"})
        for e in feedback[0]["public_errors"]:
            self.assertEqual(set(e), {"args", "expected", "actual"})
            self.assertIn(e["args"], up.SPECS["pixels"]["public"])
        self.assertEqual(
            r.envelope("pixels", 17, steps, "feedback")["prompt"],
            checksum(messages("pixels", feedback)),
        )
        result = take(steps, up.SPECS["pixels"]["true"])
        self.assertEqual(r.status(result), "passed")
        self.assertEqual(result[-1]["result"]["grid"]["n"], 8010)

    def test_no_holdout_retry(self):
        history = take([], "math.ceil(value * dpi / 73)")
        self.assertEqual(r.status(history), "hidden_failed")
        with self.assertRaises(ValueError):
            r.feedback(history, "feedback")

    def test_budget(self):
        history = []
        for n in [1, 2, 3]:
            history = take(history, f"round(value * dpi / {n})")
        self.assertEqual(r.status(history), "exhausted")
        with self.assertRaises(ValueError):
            r.envelope("pixels", 17, history, "feedback")

    def test_halt_even_after_an_injected_history(self):
        history = take([], "math.ceil(value * dpi / 73)") + take(
            [], up.SPECS["pixels"]["broken"]
        )
        with self.assertRaises(ValueError):
            r.feedback(history, "feedback")
