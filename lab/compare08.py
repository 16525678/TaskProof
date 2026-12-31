"""Offline replay and paired blind-vs-feedback runs on v0.7 seeds."""

from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import openexp as exp
from . import rounds
from . import upstream as up
from .runtime import (
    MODELS,
    canonical,
    checksum,
    ensure,
    file_digest,
    model,
    read,
    validate_meta,
    write,
)

ROOT = exp.ROOT.parent / "evidence08"


def jobs():
    for key in exp.ORDER:
        for first in exp.SEEDS:
            yield key, first


def initial(folder):
    """Require exact aligned one-shot data. Full fixture replay also runs in audit.py."""
    summary = read(folder / "summary.json")
    plan = exp.expected_plan()
    ensure(
        canonical(read(folder / "plan.json")) == canonical(plan)
        and summary["plan"] == checksum(plan),
        "v0.7 plan mismatch",
    )
    records = {}
    for arm in MODELS:
        name = arm + ".json"
        ensure(
            file_digest(folder / name) == summary["sha256"][name],
            "v0.7 artifact changed",
        )
        data = read(folder / name)
        validate_meta(data["meta"], arm)
        ensure(
            data["plan"] == checksum(plan) and len(data["rows"]) == len(list(jobs())),
            "Incomplete source",
        )
        for (k, seed), r in zip(jobs(), data["rows"]):
            ensure(
                (r["task"], r["seed"], r["prompt"])
                == (k, seed, checksum(exp.messages(k))),
                "Misaligned record",
            )
            records[arm, k, seed] = r
    return records


def design(folder):
    return {
        "version": 8,
        "prior_sha256": file_digest(folder / "summary.json"),
        "policies": rounds.POLICIES,
        "starting_seeds": exp.SEEDS,
        "rotation": "cyclic",
        "tasks": exp.ORDER,
        "budget": rounds.BUDGET,
        "retry_on": rounds.RETRYABLE,
        "duplicate": "stop-before-execution",
        "prompt": "first two public mismatches per earlier failed candidate, in case order",
        "sampling": "same as v0.7; blind reuses paired rows, feedback reuses first only",
        "protocol": exp.AUTOMATIC,
        "models": MODELS,
        "temperature": exp.TEMP,
        "limit": exp.LIMIT,
    }


def freeze(out, prior):
    initial(prior)
    d = design(prior)
    name = out / "plan.json"
    if not name.exists():
        write(name, d)
    ensure(canonical(d) == canonical(read(name)), "Design changed")
    print("plan", checksum(d), flush=True)
    return d


@lru_cache(maxsize=100)
def compute(key, value):
    return up.verify(up.proposal(key, value))


def check(p):
    return compute(p["task"], p["replacement"])


def paired(arm, records, get_new):
    """No fresh inference in the blind arm; each first attempt is shared exactly."""
    rows = []
    for key, first in jobs():
        pair = {"arm": arm, "task": key, "first": first}
        for policy in rounds.POLICIES:
            steps = []
            while rounds.status(steps) in ("ready", "needs_retry"):
                req = rounds.envelope(key, first, steps, policy)
                old = records[arm, key, req["seed"]]
                if not req["feedback"]:
                    ensure(old["prompt"] == req["prompt"], "Archive request mismatch")
                    answer = old["answer"]
                    source = "v07"
                else:
                    answer = get_new(
                        {"arm": arm, "first": first, "turn": len(steps) + 1, **req}
                    )
                    source = "fresh"
                step = rounds.propose(key, first, steps, policy, answer, source)
                if step["result"]["status"] == "awaiting_approval":
                    step = rounds.decide(step, "benchmark", check)
                if source == "v07":
                    ensure(
                        canonical(old["proposal"]) == canonical(step["proposal"]),
                        "Prior patch mismatch",
                    )
                    if step["result"]["status"] != "repeated":
                        ensure(
                            canonical(old["result"]) == canonical(step["result"]),
                            "Prior verdict mismatch",
                        )
                steps.append(step)
            pair[policy] = {"status": rounds.status(steps), "steps": steps}
        ensure(
            pair["blind"]["steps"][0] == pair["feedback"]["steps"][0], "Unpaired start"
        )
        rows.append(pair)
    return rows


def run(arm, records, plan, data, save=None, llm=None):
    ensure(
        set(data) == {"meta", "plan", "events"} and data["plan"] == checksum(plan),
        "Unexpected experiment",
    )
    validate_meta(data["meta"], arm)
    events = data["events"]
    ensure(type(events) is list, "Unexpected event shape")
    i = 0

    def fetch(req):
        nonlocal i
        if i == len(events):
            ensure(llm is not None and save is not None, "Missing fresh generation")
            a = exp.request(llm, req["task"], req["seed"], req["feedback"])
            exp.validate_answer(a, exp.LIMIT)
            events.append({"request": req, "answer": a})
            write(save, data)
            print(
                arm,
                i + 1,
                req["task"],
                req["first"],
                req["turn"],
                a["text"],
                a["ms"],
                flush=True,
            )
        event = events[i]
        ensure(
            set(event) == {"request", "answer"}
            and canonical(event["request"]) == canonical(req),
            "Retry prompt mismatch",
        )
        i += 1
        return event["answer"]

    pairs = paired(arm, records, fetch)
    ensure(i == len(events), "Unconsumed generation")
    return pairs


def bench(out, prior, arm, path=None):
    plan = freeze(out, prior)
    records = initial(prior)
    dest = out / (arm + ".json")
    with model(arm, path) as llm:
        data = (
            read(dest)
            if dest.exists()
            else {"meta": llm.meta, "plan": checksum(plan), "events": []}
        )
        ensure(data["meta"] == llm.meta, "Resume requires same engine")
        pairs = run(arm, records, plan, data, dest, llm)
        write(dest, data)
    print("OK", arm, len(pairs), "pairs", len(data["events"]), "new generations")


def summarize(pairs):
    totals = {
        "pairs": len(pairs),
        "first_pass": sum(
            x["blind"]["steps"][0]["result"]["status"] == "passed" for x in pairs
        ),
    }
    for policy in rounds.POLICIES:
        group = [r[policy] for r in pairs]
        all_steps = [s for r in group for s in r["steps"]]
        fresh = [s["answer"] for s in all_steps if s["source"] == "fresh"]
        totals[policy] = {
            "passed": sum(r["status"] == "passed" for r in group),
            "stops": dict(Counter(r["status"] for r in group)),
            "per_task": {
                k: sum(p[policy]["status"] == "passed" for p in pairs if p["task"] == k)
                for k in exp.ORDER
            },
            "turns": len(all_steps),
            "fresh": len(fresh),
            "retried": sum(len(r["steps"]) > 1 for r in group),
            "approved_turns": sum(s["decision"] == "benchmark" for s in all_steps),
            **{
                k: sum(a[k] for a in fresh)
                for k in ("ms", "input_tokens", "output_tokens")
            },
        }
    totals["joint"] = {
        f"{b}{f}": sum(
            (p["blind"]["status"] == "passed") == bool(b)
            and (p["feedback"]["status"] == "passed") == bool(f)
            for p in pairs
        )
        for b in (0, 1)
        for f in (0, 1)
    }
    return totals


def review(folder=ROOT, seal=False, prior=None):
    out = Path(folder)
    prior = Path(prior) if prior else out.parent / "evidence07"
    plan = design(prior)
    ensure(canonical(read(out / "plan.json")) == canonical(plan), "Plan drift")
    records = initial(prior)
    summary = {"plan": checksum(plan), "arms": {}}
    traces = []
    for arm in MODELS:
        pairs = run(arm, records, plan, read(out / (arm + ".json")))
        summary["arms"][arm] = summarize(pairs)
        traces += pairs
    dest = out / "traces.json"
    if seal and not dest.exists():
        write(dest, traces)
    ensure(canonical(read(dest)) == canonical(traces), "Trace mismatch")
    summary["sha256"] = {
        n: file_digest(out / n)
        for n in ("plan.json", "traces.json", "base.json", "coder.json")
    }
    dest = out / "summary.json"
    if seal and not dest.exists():
        write(dest, summary)
    ensure(canonical(summary) == canonical(read(dest)), "Totals or file hash mismatch")
    return summary


def describe(s):
    for arm, a in s["arms"].items():
        print(
            arm,
            "| first / blind / feedback (of",
            a["pairs"],
            "):",
            a["first_pass"],
            a["blind"]["passed"],
            a["feedback"]["passed"],
            "| fresh retries:",
            a["feedback"]["fresh"],
        )
    print(
        "Verified paired retry traces. Rotations share seeds; not independent trials."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=["freeze", "review", "seal", *MODELS],
        nargs="?",
        default="review",
    )
    p.add_argument("--out", type=Path)
    p.add_argument("--prior", type=Path, default=exp.ROOT)
    p.add_argument("--model", type=Path)
    a = p.parse_args()
    if a.action in ("review", "seal"):
        describe(review(a.out or ROOT, a.action == "seal", a.prior))
    elif a.out is None:
        p.error("use --out for a new folder")
    elif a.action == "freeze":
        freeze(a.out, a.prior)
    else:
        bench(a.out, a.prior, a.action, a.model)
