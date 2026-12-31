"""Replay generated proposals, verify patches & execute the two test suites offline."""

import json
from pathlib import Path
import tempfile
import argparse

from arena03 import digest
from cases03 import TASKS
from generate04 import GRAMMAR, messages
import repair04 as rp


def must(ok, why):
    if not ok:
        raise ValueError(why)


def controls(root):
    tests = [
        ("different", "bug", "9999 < n", True, "passed"),
        ("extra-limit", "bug", "10000 <= n <= 50000", True, "failed"),
        ("healthy", "clean", "n >= 10000", None, "unchanged"),
        ("veto", "bug", "n >= 10000", False, "rejected"),
        ("remove-limit", "cap", "n >= 10000", True, "passed"),
    ]
    rows = []
    for job, case, expr, decision, status in tests:
        first = rp.create(root, job, "shipping", case, expr, "control")
        if decision is not None:
            must(
                first["status"] == "awaiting_approval"
                and not first["after"]
                and not first["holdout"],
                "early execution",
            )
            last = rp.decide(root, job, decision, first["rev"])
        else:
            last = first
        must(last["status"] == status, job)
        must(
            rp.apply_patch(TASKS["shipping"], first["source"], first["diff"])
            == first["candidate"],
            "bad diff",
        )
        rows.append({"proposal": first, "result": last})
    must(
        rows[1]["result"]["after"]["passed"] == 5
        and rows[1]["result"]["holdout"]["passed"] == 4,
        "missing regression",
    )
    return rows


def stable(state, reference=None):
    skip = {"created_at", "updated_at"}
    # An old serialized state lacks the three v1 fields. Validate new evidence in
    # repair04 before projecting only the new side onto the old schema.
    if reference is not None and "contract" not in reference and "contract" in state:
        skip.update(("gate", "intake", "contract"))
    return {k: v for k, v in state.items() if k not in skip}


def review(folder):
    summaries = {}
    identity = None
    for profile, sub in [("source", "model"), ("spec", "spec")]:
        runs = []
        with tempfile.TemporaryDirectory() as root:
            for tid, task in TASKS.items():
                d = json.loads(
                    (folder / sub / (tid + ".json")).read_text(encoding="utf8")
                )
                must(
                    d.get("profile", "source") == profile
                    and d["policy"] == "isolated-fixture-only",
                    "policy",
                )
                must(
                    d["prompt_sha256"] == digest(messages(task, "bug", profile))
                    and d["grammar_sha256"] == digest(GRAMMAR),
                    "input mismatch",
                )
                identity = identity or d["model"]
                must(identity == d["model"], "mixed engines")
                a = d["answer"]
                must(a["reason"] == "stop", "invalid generation")
                label = identity["arm"] + ":" + identity["sha256"][:16]
                s = rp.create(root, "lab-" + tid, tid, "bug", a["raw"], label)
                must(stable(s, d["proposal"]) == stable(d["proposal"]), "proposal mismatch: " + tid)
                if s["status"] == "awaiting_approval":
                    s = rp.decide(root, s["id"], True, s["rev"])
                must(stable(s, d["result"]) == stable(d["result"]), "mismatch: " + tid)
                runs.append(
                    {
                        "task": tid,
                        "expression": s["expression"],
                        "changed": bool(s["diff"]),
                        "status": s["status"],
                        "novel": s["expression"] not in task["sources"].values(),
                        "input": a["tokens_in"],
                        "output": a["tokens_out"],
                        "ms": a["elapsed_ms"],
                    }
                )
        summaries[profile] = runs
    with tempfile.TemporaryDirectory() as root:
        actual = controls(root)
    original = json.loads((folder / "controls.json").read_text(encoding="utf8"))
    for states, reference in zip(actual, original, strict=True):
        for phase in ("proposal", "result"):
            must(stable(states[phase], reference[phase]) == stable(reference[phase]), "control mismatch")
    return summaries


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--folder", type=Path, default=Path(__file__).parent / "evidence04")
    p.add_argument(
        "--controls", type=Path, help="Write a new control transcript to a fresh path."
    )
    args = p.parse_args()
    if args.controls:
        with tempfile.TemporaryDirectory() as root:
            examples = controls(root)
        with args.controls.open("x", encoding="utf8") as f:
            json.dump(examples, f, ensure_ascii=False, indent=2)
        print(
            "controls:", [(x["result"]["id"], x["result"]["status"]) for x in examples]
        )
    else:
        runs = review(args.folder)
        for key, items in runs.items():
            print(
                key,
                len(items),
                "changed",
                sum(r["changed"] for r in items),
                "passed",
                sum(r["status"] == "passed" for r in items),
                "novel",
                sum(r["novel"] for r in items),
            )
        print("OK: 12 generations replayed, 5 controls verified. No model called.")
