"""Contract, anti-leakage and reconstruction tests use synthetic answers only."""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import cases03
from lab import factorial as fx
from lab import review06 as rev
from lab.runtime import MODELS, checksum, model, read, write


def answer(text):
    return {
        "text": text,
        "reason": "stop",
        "ms": 1,
        "input_tokens": 100,
        "output_tokens": 8,
    }


def stubinfo(name):
    return {
        "key": name,
        "filename": MODELS[name][0],
        "sha256": MODELS[name][1],
        "engine": "test-double",
        "n_ctx": 1536,
        "n_threads": 2,
        "device": "CPU",
    }


def full(key, good):
    rows = []
    for case, cell, seed in fx.grid():
        a = answer(f"n {case[2]} {case[3]}" if good(cell) else fx.original(case))
        rows.append(fx.make_row(case, cell, seed, a))
    return {"meta": stubinfo(key), "plan": checksum(fx.design()), "rows": rows}


class FactorialTests(unittest.TestCase):
    def test_holdout_names_inputs_and_balance(self):
        self.assertTrue(set(c[0] for c in fx.CASES).isdisjoint(cases03.TASKS))
        self.assertEqual(len(list(fx.grid())), 96)
        for c in fx.CASES:
            self.assertEqual(len(set(fx.probes(c, False) + fx.probes(c, True))), 10)
            self.assertEqual(sum(a != b for x, a, b in fx.examples(c)), 1)
            self.assertEqual(len({checksum(fx.messages(c, key)) for key in fx.CELL}), 4)
        for op in ("<", ">", "<=", ">="):
            self.assertEqual(sum(x[2] == op for x in fx.CASES), 2)

    def test_interventions_only_add_the_right_fragment(self):
        for c in fx.CASES:

            def lines(k):
                return fx.messages(c, k)[0]["content"].splitlines()

            both = lines("both")
            for k, (s, t) in fx.CELL.items():
                rest = [
                    l
                    for l in both
                    if (s or not l.startswith("原件"))
                    and (t or not l.startswith("公开测试"))
                ]
                self.assertEqual(rest, lines(k))
                self.assertNotIn("1000001", " ".join(rest))

    def test_region_witness_against_exhaustive_small_domain(self):
        for truth in ("<=", ">=", "<", ">"):
            c = ("test", "...", truth, 9, 3, 7)
            for k in (0, 1, 7, 8, 9, 10, 11, 17):
                for op in fx.OP:
                    x = fx.assess(c, answer(f"n {op} {k}"))
                    expected = all(
                        fx.OP[op](n, k) == fx.OP[truth](n, 9) for n in range(25)
                    )
                    self.assertEqual(expected, x["status"] == "passed")
                    if not expected:
                        n, y, a = x["witness"]
                        self.assertNotEqual(y, a)
                        self.assertNotEqual(fx.OP[op](n, k), fx.OP[truth](n, 9))

    def test_equivalent_condition_is_not_a_string_match(self):
        self.assertEqual(
            fx.assess(fx.CASES[0], answer("n >= 4201"))["status"], "passed"
        )

    def test_malformed_and_truncated_are_counted_in_denominator(self):
        for a in (
            answer("n + 1"),
            answer("n >= 1000000"),
            dict(answer("n > 4200"), reason="length"),
        ):
            self.assertEqual(fx.assess(fx.CASES[0], a)["status"], "invalid")

    def test_factorial_pair_statistics(self):
        src = rev.aggregate(full("base", lambda k: k in ("source", "both"))["rows"])
        self.assertEqual([v["pp"] for v in src["contrasts"].values()], [100, 0, 0])
        self.assertEqual(
            src["contrasts"]["source"]["leave_one_task_out_pp"], [100, 100]
        )
        both = rev.aggregate(full("base", lambda k: k == "both")["rows"])
        self.assertEqual([v["pp"] for v in both["contrasts"].values()], [50, 50, 100])

    def test_study_rejects_missing_duplicate_reordered_identity_or_forged_row(self):
        d = full("base", lambda _: True)
        for attr in ["order", "count", "model", "row", "seed", "usage"]:
            f = json.loads(json.dumps(d))
            if attr == "order":
                f["rows"][1] = f["rows"][0]
            if attr == "count":
                f["rows"].pop()
            if attr == "model":
                f["meta"]["sha256"] = "0" * 64
            if attr == "row":
                f["rows"][2]["result"]["status"] = "wrong"
            if attr == "seed":
                f["rows"][1]["seed"] = 0
            if attr == "usage":
                f["rows"][0]["answer"]["ms"] = True
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                fx.validate(f, "base")

    def test_sealed_timing_drift(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            write(p / "plan.json", fx.design())
            for k in MODELS:
                write(p / (k + ".json"), full(k, lambda _: True))
            write(p / "summary.json", rev.evaluate(p))
            rev.review(p)
            obj = read(p / "base.json")
            obj["rows"][0]["answer"]["ms"] += 1
            write(p / "base.json", obj)
            with self.assertRaises(ValueError):
                rev.review(p)

    def test_resume_includes_first_missing_cell_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            obj = full("base", lambda _: True)
            last = obj["rows"].pop()
            write(p / "base.json", obj)
            calls = []

            class Fake:
                meta = stubinfo("base")

                def infer(self, *args, **kwargs):
                    calls.append(kwargs)
                    return last["answer"]

            @contextmanager
            def open_fake(*args):
                yield Fake()

            with patch.object(fx, "model", open_fake):
                fx.run("base", p)
                fx.run("base", p)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["seed"], 83)

    def test_refuse_unidentified_model_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fake.gguf"
            p.write_bytes(b"not-a-model")
            with self.assertRaises(ValueError), model("coder", p):
                self.fail("unexpected load")
