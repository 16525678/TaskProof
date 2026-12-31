"""Fast checks for the letter menu and offline evidence replay."""

import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

import audit
import benchmark
import fixture
import local_model as lm


class ModelTests(TestCase):
    def run_choice(self, profile, token="A", reason="stop"):
        model = object.__new__(lm.LocalModel)
        model.profile = profile
        model.engine = MagicMock()
        model.llm = MagicMock()
        model.llm.create_chat_completion.return_value = {
            "choices": [{"message": {"content": token}, "finish_reason": reason}],
            "usage": {"prompt_tokens": 190, "completion_tokens": 1},
        }
        before = fixture.check(fixture.ORIGINAL)
        obs = {
            "spec": fixture.SPEC,
            "source": fixture.ORIGINAL,
            "before": {k: before[k] for k in ("cases", "exit_code")},
            "history": ["inspect_source", "run_tests"],
        }
        return model.decide(obs, ["propose_boundary_fix", "propose_cap_fix", "finish"])

    def test_same_token_means_a_different_tool_when_reversed(self):
        left, info = self.run_choice("compact")
        right, rev = self.run_choice("reverse")
        self.assertEqual((left, right), ("propose_boundary_fix", "finish"))
        self.assertEqual(info["raw_choice"], rev["raw_choice"])
        self.assertEqual(rev["presented"], info["presented"][::-1])
        self.assertNotEqual(info["input_digest"], rev["input_digest"])
        self.assertEqual(info["prompt_tokens"], 190)

    def test_no_early_menu_changes(self):
        menu = ["inspect_source", "run_tests", "finish"]
        self.assertEqual(lm.presented(menu, "reverse"), menu)

    def test_no_silent_guess(self):
        for token, reason in (("Z", "stop"), ("A", "length"), ("approve", "stop")):
            with self.subTest(token=token), self.assertRaises(RuntimeError):
                self.run_choice("compact", token, reason)

    def test_missing_file_does_not_trigger_fallback(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(ValueError):
            lm.LocalModel()


class AuditTests(TestCase):
    def test_replay_and_reject_extra_observation(self):
        with TemporaryDirectory() as d, redirect_stdout(StringIO()):
            out = Path(d) / "trial"
            rows = benchmark.run(out, ["rules"])
            self.assertEqual(audit.audit(out), (3, 0))
            p = (out / rows[0]["report"]).parent / "evidence.json"
            obj = json.loads(p.read_text(encoding="utf8"))
            obj["trace"][0]["observation"]["case"] = "bug"
            p.write_text(json.dumps(obj), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "public view"):
                audit.audit(out)
