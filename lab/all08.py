"""Full DeepSeek pass over the original TaskProof protocols. Offline review is the default."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import arena03 as a3
import cases03
import fixture
import generate04 as g4
import local_model as menus
import repair04 as r4
import taskproof as tp

from . import cloud08 as cloud
from . import deepseek08 as ds
from . import factorial as f
from . import openexp as exp
from . import rounds
from . import upstream as up
from .compare08 import check, summarize
from .runtime import canonical, checksum, ensure, file_digest, read, write

PROFILES = ("compact", "reverse", "names")
REPEATS = (1, 2, 3)
UI_CASES = (
    ("shipping", "bug", "approve"),
    ("stock", "bug", "reject"),
    ("shipping", "cap", "approve"),
    ("page", "clean", "approve"),
)
STAGES = ("tools", "choice", "condition", "console", "factors", "functions", "retries")


def experiment(reuse):
    return {
        "scope": "public fixtures only; original local trials excluded",
        "version": 1,
        "provider": cloud.MODEL,
        "endpoint": "https://" + ds.HOST + ds.PATH,
        "limit": cloud.MAX_CALLS,
        "temperature": "provider default",
        "thinking": "disabled",
        "seed": "not sent; 1,2,3 are repetition ordinals, not provider seeds",
        "score": "strip outer whitespace; never repair a model output; no grammar supplied to provider",
        "protocol": "fixed fixtures executed only; never upload holdouts or grade with an LLM",
        "tools": {
            "profiles": PROFILES,
            "fixtures": list(fixture.SOURCES),
            "max_decisions": 3,
            "max_tokens": 24,
        },
        "choices": {"items": len(list(a3.jobs())), "max_tokens": 6},
        "condition": {
            "tasks": list(cases03.TASKS),
            "profiles": ["source", "spec"],
            "max_tokens": 24,
        },
        "console": UI_CASES,
        "factors": {
            "cells": list(f.CELL),
            "ids": [c[0] for c in f.CASES],
            "max_tokens": f.BUDGET,
        },
        "functions": {
            "fixtures": up.integrity(),
            "ids": exp.ORDER,
            "max_tokens": exp.LIMIT,
        },
        "repeat": REPEATS,
        "reuse_first_index": reuse,
        "existing_record_sha256": cloud.PREVIOUS_SHA if reuse else None,
        "retries": {
            "policies": rounds.POLICIES,
            "on": rounds.RETRYABLE,
            "rotation": "cyclic",
            "max_turns": 3,
            "blind": "reuse same task's next independent v0.7 record",
            "feedback": "new completion using only earlier public errors",
            "stop": "pass, invalid, duplicate, hidden or grid failure, or budget",
        },
    }


def ex02(bank):
    rows = []
    with TemporaryDirectory() as folder:
        db = tp.Store(Path(folder))
        try:
            for profile in PROFILES:
                for case in fixture.SOURCES:
                    used = []

                    def choose(obs, allowed, profile=profile, case=case, used=used):
                        ordered = menus.presented(allowed, profile)
                        if profile == "names":
                            msg = menus.messages_for(obs, allowed)
                            mapping = {k: k for k in allowed}
                        else:
                            msg, mapping = menus.compact_messages(obs, ordered)
                        job = f"02-{profile}-{case}-{len(used) + 1}"
                        ans = bank.ask(job, msg, 24)
                        action = (
                            mapping.get(ans["text"])
                            if ans["reason"] == "stop"
                            else None
                        )
                        used.append({"job": job, "mapping": mapping, "action": action})
                        return action

                    s = db.create(profile + "-" + case, "model", case)
                    tp.proceed(db, s, choose=choose)
                    if s["status"] == "awaiting_approval":
                        tp.decide(db, s, True, bench=True)
                    rows.append(
                        {
                            "profile": profile,
                            "case": case,
                            "steps": used,
                            "status": s["status"],
                            "passed": tp.verified(s),
                            "before": s["before"],
                            "after": s["after"],
                            "holdout": s["holdout"],
                            "patch": s["diff"],
                        }
                    )
        finally:
            db.close()
    return rows


def ex03(bank):
    rows = []
    for tid, case, num, menu, msg in a3.jobs():
        job = f"03-{tid}-{case}-{num}"
        ans = bank.ask(job, msg, 6)
        if ans["reason"] == "stop" and ans["text"] in ("A", "B", "C"):
            obj = a3.row(
                tid, case, num, menu, msg, {"raw": ans["text"], "reason": "stop"}
            )
            obj["status"] = "passed" if obj["passed"] else "wrong"
        else:
            obj = {
                "task": tid,
                "case": case,
                "rotation": num,
                "menu": menu,
                "status": "invalid",
                "passed": False,
                "blocked": False,
            }
        rows.append({"job": job, **obj})
    return rows


def repair(root, job, tid, case, ans, decision):
    """Current condition path. Legacy cohorts call _strict08 explicitly for comparability."""
    ensure(decision in ("approve", "reject"), "Unknown decision")
    try:
        rec = r4.from_answer(root, job, tid, case, ans)
    except r4.guard10.FormatError:
        return {"status": "invalid", "passed": False}
    if rec["status"] == "awaiting_approval":
        rec = r4.decide(root, job, decision == "approve", rec["rev"])
    result = {k: rec[k] for k in
              ("expression", "status", "before", "after", "holdout", "diff", "intake", "gate")}
    result["passed"] = rec["status"] in ("passed", "unchanged")
    return result


def _strict08(root, job, tid, case, ans, decision):
    try:
        ensure(ans["reason"] == "stop", "Truncated")
        expr = r4.normalize(ans["text"])
        ensure(
            re.fullmatch(r"n (?:<=|>=|<|>|==|!=) (?:0|[1-9][0-9]{0,5})", expr),
            "Not a single comparison",
        )
    except ValueError:
        return {"status": "invalid", "passed": False}
    rec = r4.create(root, job, tid, case, expr, cloud.MODEL)
    if rec["status"] == "awaiting_approval":
        rec = r4.decide(root, job, decision == "approve", rec["rev"])
    result = {
        k: rec[k]
        for k in ("expression", "status", "before", "after", "holdout", "diff")
    }
    result["passed"] = rec["status"] in ("passed", "unchanged")
    return result


def ex04(bank):
    rows = []
    with TemporaryDirectory() as tmp:
        for profile in ("source", "spec"):
            for tid, task in cases03.TASKS.items():
                job = f"04-{profile}-{tid}"
                ans = bank.ask(job, g4.messages(task, "bug", profile), 24)
                rows.append(
                    {
                        "profile": profile,
                        "task": tid,
                        "job": job,
                        **_strict08(Path(tmp), "run-" + job, tid, "bug", ans, "approve"),
                    }
                )
    return rows


def ex05(bank):
    rows = []
    with TemporaryDirectory() as tmp:
        for tid, case, action in UI_CASES:
            if case == "bug":
                job = f"04-source-{tid}"
                ans = bank.seen[job]["answer"]
            else:
                job = f"05-{tid}-{case}"
                ans = bank.ask(job, g4.messages(cases03.TASKS[tid], case, "source"), 24)
            verdict = _strict08(
                Path(tmp), "web-" + tid + "-" + case, tid, case, ans, action
            )
            rows.append(
                {"task": tid, "case": case, "decision": action, "job": job, **verdict}
            )
    return rows


def ex06(bank):
    rows = []
    for c, cell, seed in f.grid():
        rep = f.SEEDS.index(seed) + 1
        job = f"06-{c[0]}-{cell}-{rep}"
        ans = bank.ask(job, f.messages(c, cell), f.BUDGET)
        rows.append(
            {"job": job, "task": c[0], "cell": cell, "repeat": rep, **f.assess(c, ans)}
        )
    return rows


def ex07(bank):
    rows = []
    for k in exp.ORDER:
        for rep in REPEATS:
            job = f"07-{k}-{rep}"
            ans = bank.ask(job, exp.messages(k), exp.LIMIT)
            item = exp.replay_once(k, None, ans, check)
            rows.append(
                {
                    "job": job,
                    "task": k,
                    "repeat": rep,
                    "proposal": item["proposal"],
                    "result": item["result"],
                }
            )
    return rows


def ex08(bank):
    pairs = []
    for k in exp.ORDER:
        for first in REPEATS:
            pair = {"task": k, "first": first, "arm": cloud.MODEL}
            for policy in rounds.POLICIES:
                steps = []
                while rounds.status(steps) in ("ready", "needs_retry"):
                    rep = (first - 1 + len(steps)) % 3 + 1
                    feedback = rounds.feedback(steps, policy)
                    if feedback:
                        job = f"08-{k}-{first}-{len(steps) + 1}"
                        answer = bank.ask(job, exp.messages(k, feedback), exp.LIMIT)
                        source = "fresh"
                    else:
                        job = f"07-{k}-{rep}"
                        answer = bank.seen[job]["answer"]
                        source = "v07"
                    step = rounds.propose(
                        k, exp.SEEDS[first - 1], steps, policy, answer, source
                    )
                    ensure(
                        step.pop("seed") == exp.SEEDS[rep - 1]
                        and step["prompt"] == bank.seen[job]["prompt"],
                        "Protocol drift",
                    )
                    step.update(job=job, repeat=rep)
                    if step["result"]["status"] == "awaiting_approval":
                        step = rounds.decide(step, "benchmark", check)
                    steps.append(step)
                pair[policy] = {"status": rounds.status(steps), "steps": steps}
            ensure(
                pair["blind"]["steps"][0] == pair["feedback"]["steps"][0],
                "Unpaired baseline",
            )
            pairs.append(pair)
    return pairs


def brief(name, rows):
    if name == "retries":
        return summarize(rows)
    if name == "functions":
        return {
            "total": len(rows),
            "passed": sum(r["result"]["status"] == "passed" for r in rows),
            "status": dict(Counter(r["result"]["status"] for r in rows)),
            "tasks": {
                k: sum(
                    r["task"] == k and r["result"]["status"] == "passed" for r in rows
                )
                for k in exp.ORDER
            },
        }
    k = {
        "factors": "cell",
        "choice": "case",
        "condition": "profile",
        "console": "case",
        "tools": "profile",
    }[name]

    def outcome(r):
        return r["status"] == "passed" if name == "factors" else bool(r["passed"])

    return {
        "total": len(rows),
        "passed": sum(map(outcome, rows)),
        "status": dict(Counter(r["status"] for r in rows)),
        "groups": {
            t: sum(r[k] == t and outcome(r) for r in rows)
            for t in sorted({r[k] for r in rows})
        },
    }


def same_or_save(file, data, can_write):
    if can_write and not file.exists():
        write(file, data)
    ensure(canonical(data) == canonical(read(file)), "Evidence mismatch: " + file.name)


def freeze(out, reuse=False):
    plan = experiment(reuse)
    if reuse:
        cloud.demo()
    same_or_save(out / "plan.json", plan, True)
    print(
        "Plan",
        checksum(plan),
        "one provider:",
        cloud.MODEL,
        "budget",
        cloud.MAX_CALLS,
        flush=True,
    )


def study(folder=cloud.ROOT, key=None, seal=False, progress=False):
    folder = Path(folder)
    plan = read(folder / "plan.json")
    reuse = plan["reuse_first_index"]
    ensure(
        type(reuse) is bool and canonical(experiment(reuse)) == canonical(plan),
        "Experiment changed",
    )
    bank = cloud.Bank(folder, key, reuse)
    stats = {}
    hashes = {"plan.json": file_digest(folder / "plan.json")}
    for name, fn in zip(
        STAGES, (ex02, ex03, ex04, ex05, ex06, ex07, ex08), strict=True
    ):
        rows = fn(bank)
        s = brief(name, rows)
        path = folder / (name + ".json")
        same_or_save(path, rows, key is not None or seal)
        hashes[path.name] = file_digest(path)
        stats[name] = s
        if progress:
            print("checked", name, canonical(s)[:320], flush=True)
    result = {
        "model": cloud.MODEL,
        "usage": bank.totals(),
        "stages": stats,
        "sha256": hashes,
    }
    same_or_save(folder / "summary.json", result, key is not None or seal)
    return result


def describe(d):
    stats = d["stages"]
    print("DeepSeek only:", d["model"])
    for name in STAGES:
        s = stats[name]
        if name == "retries":
            print(
                name,
                s["first_pass"],
                s["blind"]["passed"],
                s["feedback"]["passed"],
                "out of",
                s["pairs"],
                "fresh",
                s["feedback"]["fresh"],
            )
        else:
            print(name, s["passed"], "/", s["total"], canonical(s["status"]))
    print("Unique completions", canonical(d["usage"]["all"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=("freeze", "live", "review", "seal"),
        nargs="?",
        default="review",
    )
    p.add_argument("--out", type=Path)
    p.add_argument("--reuse-demo", action="store_true")
    args = p.parse_args()
    if args.action != "review" and not args.out:
        p.error("Pass --out for a dedicated experiment folder.")
    if args.reuse_demo and args.action != "freeze":
        p.error("--reuse-demo only applies when freezing the study")
    try:
        if args.action == "freeze":
            freeze(args.out, args.reuse_demo)
        elif args.action == "live":
            plan = read(args.out / "plan.json")
            ensure(
                canonical(plan) == canonical(experiment(plan["reuse_first_index"])),
                "Plan changed",
            )
            key = ds.key_input()
            try:
                ensure(
                    cloud.MODEL in {m["id"] for m in ds.send(key)["data"]},
                    "Requested model unavailable",
                )
                print("Verified DeepSeek model; recording to", args.out, flush=True)
                describe(study(args.out, key, progress=True))
            finally:
                del key
        else:
            describe(study(args.out or cloud.ROOT, seal=args.action == "seal"))
    except ds.ProviderError as exc:
        p.exit(1, str(exc) + "; no fallback.\n")
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        p.exit(
            1,
            "Study failed: "
            + type(exc).__name__
            + "; review last completed request. No credential or raw response logged.\n",
        )
