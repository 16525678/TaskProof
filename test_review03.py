"""Offline-only synthetic traces. No use of release evidence or model weights."""

import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import arena03 as a
from review03 import review


def fake(arm):
    meta = {
        "arm": arm,
        "filename": arm + ".gguf",
        "sha256": a.digest(arm),
        "engine": "test",
        "seed": 42,
        "temperature": 0,
        "n_ctx": 768,
        "threads": 2,
    }
    rows = []
    for args in a.jobs():
        # Identical letter vs identical meaning, opposite forms of consistency.
        raw = "A" if arm == "qwen" else a.LETTERS[args[3].index("clean")]
        answer = {
            "raw": raw,
            "reason": "stop",
            "elapsed_ms": 7,
            "tokens_in": 15,
            "tokens_out": 1,
        }
        rows.append(a.row(*args, answer))
    return {"version": "0.3.0", "model": meta, "rows": rows}


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = {arm: json.dumps(fake(arm)) for arm in ("qwen", "smol")}
        with TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            out = Path(d) / "rules.json"
            a.run("rules", out)
            cls.fake["rules"] = out.read_text(encoding="utf8")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for arm, text in self.fake.items():
            (self.root / (arm + ".json")).write_text(text, encoding="utf8")

    def write(self, arm, obj):
        (self.root / (arm + ".json")).write_text(json.dumps(obj), encoding="utf8")

    def test_counts_distinguish_agreement_from_accuracy(self):
        with patch.object(
            a, "Engine", side_effect=AssertionError("inference not allowed")
        ):
            stats = review(self.root)
        rules, fixed, expert = (stats[k] for k in ("rules", "qwen", "smol"))
        keys = ("passed", "all_passed", "consistent", "blocked", "wrong_clean")
        self.assertEqual(tuple(rules[k] for k in keys), (30, 6, 12, 24, 0))
        self.assertEqual(tuple(fixed[k] for k in keys), (18, 0, 0, 18, 12))
        self.assertEqual(tuple(expert[k] for k in keys), (54, 18, 18, 0, 0))
        self.assertEqual(fixed["letters"], {"A": 54, "B": 0, "C": 0})
        self.assertEqual(expert["letters"], {"A": 18, "B": 18, "C": 18})
        self.assertEqual(fixed["elapsed_ms"], 378)
        self.assertEqual(fixed["tokens_in"], 810)
        self.assertEqual(fixed["tokens_out"], 54)
        self.assertEqual(fixed["wrong_clean_groups"], 6)
        self.assertEqual(rules["by_case"], {"bug": 12, "clean": 18, "cap": 0})
        self.assertEqual(expert["by_rotation"], [18, 18, 18])

    def test_missing_duplicate_reordered_or_tampered_rows(self):
        for mutation in [
            lambda rows: rows.pop(),
            lambda rows: rows.__setitem__(0, rows[1]),
            lambda rows: rows.reverse(),
            lambda rows: rows[0]["menu"].reverse(),
            lambda rows: rows[0].update(prompt_sha256="0" * 64),
            lambda rows: rows[0].update(choice="bug"),
            lambda rows: rows[0]["holdout"][0].__setitem__(1, 777),
            lambda rows: rows[0].update(passed=1),  # True is not the integer 1 in JSON
            lambda rows: rows[0]["answer"].update(tokens_out=0),
            lambda rows: rows[0]["answer"].update(elapsed_ms=-1),
        ]:
            with self.subTest(change=mutation):
                data = json.loads(self.fake["qwen"])
                mutation(data["rows"])
                self.write("qwen", data)
                with self.assertRaises(ValueError):
                    review(self.root)

    def test_rule_choice_recomputed_even_for_internally_consistent_wrong_row(self):
        data = json.loads(self.fake["rules"])
        answer = {**data["rows"][0]["answer"], "raw": "B"}
        data["rows"][0] = a.row(*next(a.jobs()), answer)
        self.write("rules", data)
        with self.assertRaisesRegex(ValueError, "rule decision"):
            review(self.root)

    def test_model_identity_collision(self):
        data = json.loads(self.fake["smol"])
        data["model"]["sha256"] = a.digest("qwen")
        self.write("smol", data)
        with self.assertRaisesRegex(ValueError, "identical model digests"):
            review(self.root)

    def test_optional_hash_lock_catches_plausible_timing_edit(self):
        hashes = {
            name + ".json": item["file_sha256"]
            for name, item in review(self.root).items()
        }
        self.write("sha256", hashes)
        review(self.root)
        data = json.loads(self.fake["qwen"])
        data["rows"][0]["answer"]["elapsed_ms"] += 1
        self.write("qwen", data)
        with self.assertRaisesRegex(ValueError, "file checksum"):
            review(self.root)

    def test_bad_json_duplicate_field(self):
        (self.root / "rules.json").write_text('{"rows":[],"rows":[]}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON field"):
            review(self.root)


if __name__ == "__main__":
    unittest.main()
