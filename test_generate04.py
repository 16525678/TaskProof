from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock
import generate04 as gen
import repair04 as rp


class Generation(unittest.TestCase):
    def test_two_inputs(self):
        task = gen.TASKS["shipping"]
        for name in ("source", "spec"):
            text = gen.messages(task, "bug", name)[0]["content"]
            self.assertNotIn("50001", text)
            self.assertNotIn("clean", text)
            self.assertEqual("n > 10000" in text, name == "source")
            self.assertIn(task["spec"], text)

    def test_model_cannot_approve(self):
        m = MagicMock()
        m.meta = {"arm": "qwen", "sha256": "1" * 64}
        m.ask.return_value = {"raw": "n > 9999", "reason": "stop"}
        with TemporaryDirectory() as d:
            s = gen.propose(m, Path(d), "probe", "shipping", "bug")["proposal"]
            self.assertEqual(s["status"], "awaiting_approval")
            self.assertIsNone(s["after"])
            self.assertNotIn(s["expression"], gen.TASKS["shipping"]["sources"].values())
            self.assertEqual(rp.decide(d, "probe", True, 1)["status"], "passed")

    def test_closed_on_error(self):
        for answer, why in [("n < 6", "length"), ("n + 1", "stop"), ("", "stop")]:
            m = MagicMock()
            m.ask.return_value = {"raw": answer, "reason": why}
            with self.subTest(answer=answer), TemporaryDirectory() as d:
                with self.assertRaises(ValueError):
                    gen.propose(m, d, "p", "shipping", "bug")
                self.assertEqual(list(Path(d).iterdir()), [])
