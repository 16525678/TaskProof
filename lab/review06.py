"""Offline reconstruction of paired ablations; never performs inference."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from .factorial import CASES, CELL, ROOT, SEEDS, design, validate
from .runtime import MODELS, canonical, checksum, ensure, file_digest, read, write

# Coefficients over spec, source-only, tests-only, both. Difference in differences
# is on the same probability scale, not half the interaction contrast.
CONTRASTS = {
    "source": (-0.5, 0.5, -0.5, 0.5),
    "tests": (-0.5, -0.5, 0.5, 0.5),
    "interaction": (1, -1, -1, 1),
}


def diff(counts, coeff):
    return sum(n * w for n, w in zip(counts, coeff, strict=True)) / len(SEEDS)


def aggregate(rows):
    per_task = {t[0]: {k: [] for k in CELL} for t in CASES}
    for r in rows:
        per_task[r["task"]][r["cell"]].append(r)
    counts = {
        k: {c: sum(x["result"]["status"] == "passed" for x in v) for c, v in d.items()}
        for k, d in per_task.items()
    }
    cells = {}
    for key in CELL:
        chunk = [r for r in rows if r["cell"] == key]
        groups = [d[key] for d in per_task.values()]
        h = Counter(r["result"]["status"] for r in chunk)
        cells[key] = {
            "n": len(chunk),
            "passed": h["passed"],
            "invalid": h["invalid"],
            "wrong": h["wrong"],
            "equal_to_original": sum(r["result"]["copied"] for r in chunk),
            "unanimous_pass": sum(c[key] == len(SEEDS) for c in counts.values()),
            "same_text": sum(
                len({r["answer"]["text"] for r in g}) == 1 for g in groups
            ),
            "tokens_in": sum(r["answer"]["input_tokens"] for r in chunk),
            "tokens_out": sum(r["answer"]["output_tokens"] for r in chunk),
            "elapsed_ms": sum(r["answer"]["ms"] for r in chunk),
            "public_only_false_positives": sum(
                r["result"]["public_pass"] == 5 and r["result"]["status"] != "passed"
                for r in chunk
            ),
        }
    contrasts = {}
    for term, coeff in CONTRASTS.items():
        deltas = [diff([c[k] for k in CELL], coeff) for c in counts.values()]
        leave = [(sum(deltas) - d) / (len(deltas) - 1) for d in deltas]
        contrasts[term] = {
            "pp": round(100 * sum(deltas) / len(deltas), 3),
            "leave_one_task_out_pp": [
                round(min(leave) * 100, 3),
                round(max(leave) * 100, 3),
            ],
            "tasks_positive_zero_negative": [
                sum(d > 0 for d in deltas),
                sum(d == 0 for d in deltas),
                sum(d < 0 for d in deltas),
            ],
        }
    return {"n": len(rows), "cells": cells, "by_task": counts, "contrasts": contrasts}


def evaluate(folder):
    plan = read(folder / "plan.json")
    ensure(canonical(plan) == canonical(design()), "Design has changed.")
    analysis = {}
    for key in MODELS:
        data = read(folder / (key + ".json"))
        rows = validate(data, key)
        analysis[key] = {"metadata": data["meta"], **aggregate(rows)}
    ensure(
        len({e["metadata"]["engine"] for e in analysis.values()}) == 1,
        "Different llama.cpp bindings",
    )
    return {
        "design": checksum(plan),
        "arms": analysis,
        "sha256": {
            f.name: file_digest(f)
            for f in (folder / "plan.json", folder / "base.json", folder / "coder.json")
        },
    }


def review(folder=ROOT):
    folder = Path(folder)
    summary = evaluate(folder)
    ensure(
        canonical(read(folder / "summary.json")) == canonical(summary),
        "Summary or file digest drift",
    )
    return summary


def describe(summary):
    for k, s in summary["arms"].items():
        print(k, s["n"], "trials")
        for cell, row in s["cells"].items():
            print(
                " ",
                cell,
                "pass",
                row["passed"],
                "/",
                row["n"],
                "all 3",
                row["unanimous_pass"],
                "equal to old",
                row["equal_to_original"],
            )
        print(
            "  paired contrasts in percentage points (source/tests/interaction):",
            *(x["pp"] for x in s["contrasts"].values()),
        )
    print(
        "OK: design, paired prompts, model identities, decisions, witnesses and totals verified; no new inference."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=ROOT)
    parser.add_argument(
        "--seal",
        action="store_true",
        help="Write summary.json once, only after complete inference.",
    )
    a = parser.parse_args()
    if a.seal:
        ensure(
            not (a.folder / "summary.json").exists(), "This summary is already sealed."
        )
        write(a.folder / "summary.json", evaluate(a.folder))
    describe(review(a.folder))
