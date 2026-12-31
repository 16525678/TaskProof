from __future__ import annotations

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab import openexp as exp
from lab import upstream as up


class UpstreamTests(TestCase):
    def test_license_pins_and_each_literal_edit(self):
        manifest = up.require_manifest()
        self.assertEqual(set(up.SPECS), set(manifest["functions"]))
        self.assertEqual(manifest["version"], "3.1.5")
        for k, s in up.SPECS.items():
            original = up.snapshot(k)
            self.assertEqual(up.program(k, s["true"]), original)
            self.assertEqual(
                up.check_patch(k, s["true"], up.diff(k, s["true"])), original
            )
            self.assertEqual(
                sum(
                    a != b
                    for a, b in zip(
                        original.splitlines(),
                        up.program(k, s["broken"]).splitlines(),
                        strict=True,
                    )
                ),
                1,
            )
            self.assertLess(up.before(k)["passed"], 5)

    def test_changed_manifest_ignored_nowhere(self):
        with TemporaryDirectory() as d:
            (Path(d) / "manifest.json").write_text("{}")
            with self.assertRaises(ValueError):
                up.require_manifest(Path(d))

    def test_valid_character_does_not_mean_valid_program(self):
        for k, v in [
            ("sheet", '"\\"'),
            ("index", "col.upper(1)"),
            ("letters", "1"),
            ("pixels", "math.ceil(value * dpi / 0)"),
            ("iso", '"day"'),
            ("clock", "value.microsecond / 10**99999"),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                up.program(k, v)
        for k in up.SPECS:
            with self.assertRaises(ValueError):
                up.expression(k, up.SPECS[k]["true"] + "\n")
        with self.assertRaises(ValueError):
            up.snapshot("../outside")

    def test_noncanonical_program_does_not_reach_subprocess(self):
        with patch.object(up.subprocess, "run") as runner:
            with self.assertRaises(ValueError):
                up._run(
                    "letters", up.snapshot("letters") + "\n", "[]", "get_column_letter"
                )
            self.assertEqual(runner.call_count, 0)

    def test_patch_tamper_even_when_digest_present(self):
        p = up.proposal("index", "col.upper()")
        p["diff"] += "\n"
        with self.assertRaises(ValueError):
            up.verify(p)
        with self.assertRaises(ValueError):
            up.check_patch("index", p["replacement"], p["diff"])

    def test_timeouts_are_not_failures_of_the_task(self):
        with patch.object(
            up.subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 8)
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                up.answers("sheet", '"' + "''" + '"', "hidden")

    def test_isolated_reference_domain(self):
        sizes = {k: len(json.loads(up.sweep_args(k))) for k in up.SPECS}
        self.assertEqual(sum(sizes.values()), 64585)
        self.assertEqual(sizes["index"], 2 * 18278)
        self.assertEqual(sizes["letters"], 18278)

    def test_grid_handles_equivalent_not_literal(self):
        p = up.proposal("clock", "value.microsecond / 1000000")
        self.assertNotEqual(
            p["candidate_sha256"],
            up.require_manifest()["functions"]["clock"]["snippet_sha256"],
        )
        r = up.verify(p)
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["grid"]["failed"], 0)

    def test_hidden_false_positive(self):
        r = up.verify(up.proposal("pixels", "math.ceil(value * dpi / 73)"))
        self.assertEqual(
            (r["public"]["passed"], r["holdout"]["passed"], r["status"]),
            (5, 4, "hidden_failed"),
        )
        self.assertIsNone(r["grid"])

    def test_different_string_length_fails(self):
        r = up.verify(up.proposal("sheet", '"' + "'''" + '"'))
        self.assertEqual(r["status"], "public_failed")
        self.assertIsNone(r["holdout"])

    def test_input_and_protocol_boundaries(self):
        for k, s in up.SPECS.items():
            text = exp.messages(k)[0]["content"]
            self.assertNotIn("hidden", text)
            self.assertNotIn("sha256", text)
            self.assertIn(s["goal"], text)
            self.assertIn(s["broken"], text)

    def test_duplicate_original_and_truncated_are_not_accepted(self):
        key = "sheet"
        a = {
            "text": up.SPECS[key]["broken"],
            "reason": "stop",
            "input_tokens": 123,
            "output_tokens": 3,
            "ms": 5,
        }
        bad = dict(a, reason="length")
        with patch.object(up, "verify", side_effect=AssertionError) as f:
            self.assertEqual(
                exp.replay_once(key, 42, a, f)["result"]["status"], "unchanged_error"
            )
            self.assertIsNone(exp.decode(key, bad))
            self.assertEqual(f.call_count, 0)

    def test_no_wrong_key(self):
        self.assertRaises(ValueError, up.expression, "letters", "1+1")
        for value in [
            "None",
            "math.ceil(value * dpi / 00)",
            "math.ceil(value * dpi / 9999)",
        ]:
            self.assertRaises(ValueError, up.expression, "pixels", value)
