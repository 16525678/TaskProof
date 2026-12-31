"""Pure retry policy shared by the paired study and by the approval UI."""

from __future__ import annotations

from . import openexp as exp
from . import upstream as up
from .runtime import checksum, ensure

BUDGET = 3
RETRYABLE = ("public_failed", "unchanged_error")
POLICIES = ("blind", "feedback")


def seeds(first):
    ensure(type(first) is int and first in exp.SEEDS, "Unknown starting seed")
    i = exp.SEEDS.index(first)
    return exp.SEEDS[i:] + exp.SEEDS[:i]


def status(steps):
    if not steps:
        return "ready"
    last = steps[-1]["result"]["status"]
    if last in RETRYABLE:
        return "needs_retry" if len(steps) < BUDGET else "exhausted"
    return last


def feedback(steps, policy):
    ensure(policy in POLICIES, "Unknown policy")
    ensure(status(steps) in ("ready", "needs_retry"), "Not eligible for a retry")
    ensure(all(s["result"]["status"] in RETRYABLE for s in steps), "Attempt after stop")
    if policy == "blind":
        return []
    # Construct a new, allowlisted structure. Never forward holdouts, grids or gold.
    return [
        {
            "candidate": s["proposal"]["replacement"],
            "public_errors": exp.public_misses(s["result"]["public"])[:2],
        }
        for s in steps
    ]


def envelope(key, first, steps, policy):
    f = feedback(steps, policy)
    return {
        "task": key,
        "seed": seeds(first)[len(steps)],
        "feedback": f,
        "prompt": checksum(exp.messages(key, f)),
    }


def result(code, public=None):
    return {"status": code, "public": public, "holdout": None, "grid": None}


def _decode(key, answer, source):
    return (
        up.proposal(key, answer["text"])
        if source == "script"
        else exp.decode(key, answer)
    )


def propose(key, first, steps, policy, answer, source):
    e = envelope(key, first, steps, policy)
    p = _decode(key, answer, source)
    if p is None:
        r = result("invalid")
    elif any(
        old["proposal"]["candidate_sha256"] == p["candidate_sha256"] for old in steps
    ):
        # A duplicate is not another candidate execution.
        r = result("repeated")
    elif not p["diff"]:
        # Only the already known fault is shown. No patch was applied.
        r = result("unchanged_error", up.before(key))
    else:
        r = result("awaiting_approval")
    return {
        **e,
        "source": source,
        "answer": answer,
        "proposal": p,
        "decision": None,
        "result": r,
    }


def decide(step, decision, verify=up.verify):
    ensure(
        step["result"]["status"] == "awaiting_approval" and step["decision"] is None,
        "No pending approval",
    )
    key = step["task"]
    p = _decode(key, step["answer"], step["source"])
    ensure(p and p["diff"] and p == step["proposal"], "Proposal changed after preview")
    ensure(decision in ("approve", "reject", "benchmark"), "Unknown decision")
    return {
        **step,
        "decision": decision,
        "result": result("rejected") if decision == "reject" else verify(p),
    }
