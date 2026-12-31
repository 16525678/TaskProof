"""Release qualification. No inference, no network and no persistent user queue."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import repair04 as review
from . import guard10 as guard
from .runtime import checksum, ensure, file_digest, read, write

ROOT = Path(__file__).resolve().parents[1]
OLDER = ROOT / "experiment09"
OUT = ROOT / "experiment10"
PIVOTS = (19, 43, 117, 256, 1031, 2049, 32768, 66001, 125001, 499903, 981633, 999990)
GOOD = ("passed", "unchanged")
CASES = ("04-source-page", "04-spec-page", "05-page-clean", "06-pixel-both-3", "06-pixel-tests-1")


def matrix():
    """Freeze the v0.9 per-expression interval oracle, not just aggregate counts."""
    data = read(OLDER / "mutations.json")
    good = misses = 0
    for row in data:
        result = guard.plan(guard.TASKS[row["task"]], row["expression"])
        ensure(result["equivalent"] is row["equivalent"] and result["witness"] == row["witness"],
               f"Grid disagreement: {row['task']} {row['expression']}")
        good += int(result["equivalent"])
        misses += int(not row["equivalent"] and row["decisions"]["holdout"]["accept"])
    ensure((len(data), good, misses) == (2688, 40, 24), "Wrong grid")
    return dict(total=len(data), equivalent=good, wrong=len(data)-good,
                previous_misses=misses, false_accept=0, false_reject=0, wrong_witness=0)


def stress():
    """New rules with known answers derived directly from construction."""
    out = []
    for b in PIVOTS:
        for prefix in (True, False):
            op = "<" if prefix else ">="
            ref = f"n {op} {b}"
            task = {"yes": 7, "no": 3, "sources": {"clean": ref},
                    "public": [(x, 7 if (x < b) == prefix else 3)
                               for x in (1, b-1, b, b+1, 999998)]}
            samples = [(ref, None), (f"n {'<=' if prefix else '>'} {b-1}", None),
                       (f"n {op} {b-1}", b-1), (f"n {op} {b+1}", b),
                       (f"1 <= n < {b}", 0) if prefix else (f"{b} <= n <= 999999", 1000000),
                       (f"2 != n < {b}", 2) if prefix else (f"{b} <= n != {b+5}", b+5),
                       (f"n {'!=' if prefix else '=='} {b}", b+1)]
            for expr, first in samples:
                plan = guard.plan(task, review.normalize(expr))
                witness = None
                if first is not None:
                    yes = (first < b) == prefix
                    witness = dict(n=first, expected=7 if yes else 3, actual=3 if yes else 7)
                ensure(plan["witness"] == witness and plan["equivalent"] == (first is None),
                       f"New boundary mismatch: {ref} {expr}")
                out.append(dict(reference=ref, expression=expr, witness=witness,
                                four_only=plan["four_passed"] == 4, accepted=plan["equivalent"]))
    good = sum(x["accepted"] for x in out)
    gaps = sum(x["four_only"] and not x["accepted"] for x in out)
    ensure((len(out), good, gaps) == (168, 48, 24), "Unexpected stress result")
    return dict(tasks=len(PIVOTS)*2, total=len(out), equivalent=good, wrong=len(out)-good,
                four_only_misses=gaps, final_misses=0, false_reject=0), out


def inputs():
    old = read(OLDER / "history.json")
    jobs = {}
    for group in ("first", "retry"):
        for row in old[group]:
            job = row["job"]
            record = guard.get_record(job)
            ensure((record.task, record.text, record.reason, bool(record.parent)) ==
                   (row["task"], row["answer"], "stop", group == "retry"), "Archive join failed")
            jobs[job] = dict(id=job, task=record.task, case=record.case, raw=record.text,
                             group=group, parent=record.parent, history=row["history"],
                             truth=row["equivalent"], witness=row["witness"])
    ensure(len(jobs) == 120 and jobs.keys() == guard.archive().keys(), "Record set")
    for i, row in enumerate(read(OLDER / "results.json")["missed_by_holdout"]):
        job = f"cap-{i+1:02d}"
        jobs[job] = dict(id=job, task=row["task"], case="bug", raw=row["expression"],
                         group="missed", parent=None, history="ten_passed",
                         truth=False, witness=row["witness"])
    for job, expr, n in (("zero", "1 <= n <= 50", 0), ("hole", "2 != n <= 50", 2)):
        jobs[job] = dict(id=job, task="page", case="bug", raw=expr, group="manual",
                         parent=None, history="manual", truth=False, witness=dict(n=n, expected=1, actual=0))
    return jobs


def count(task, expr, tests):
    observe, _ = guard._pred(expr)
    return sum((task["yes"] if observe(x) else task["no"]) == y for x, y in tests)


def predicted(record):
    """Pure expected projection. It never executes code or rewrites a trace."""
    task = guard.TASKS[record["task"]]
    raw = record["raw"]
    generated = record["group"] in ("first", "retry")
    try:
        expr = guard.effective(review.normalize(raw), generated=generated)
    except ValueError:
        ensure(record["truth"] is None and generated, "Unexpected invalid condition")
        return dict(record, status="invalid", initial=None, patch=False, approved=False,
                    effective=None, gate=None, before=None, public=None, holdout=None, rev=None)
    old = task["sources"][record["case"]]
    patch = old != expr
    before = count(task, old, task["public"])
    public = count(task, expr, task["public"])
    hidden = count(task, expr, task["hidden"]) if public == 5 else None
    gate = guard.plan(task, expr)
    ensure(gate["equivalent"] is record["truth"] and gate["witness"] == record["witness"],
           f"Qualifying answer disagrees with v0.9 oracle: {record['id']}")
    success = public == hidden == 5 and gate["equivalent"]
    status = ("passed" if patch else "unchanged") if success else "failed"
    return dict(record, status=status, initial="awaiting_approval" if patch else status,
                patch=patch, approved=patch, effective=expr, gate=gate, before=before,
                public=public, holdout=hidden, rev=1+int(patch))


def exercise(root, item):
    """Run on an empty temporary queue and compare the committed row with its reload."""
    job = item["id"]
    try:
        if item["group"] in ("first", "retry"):
            start = review.from_record(root, job, job)
            ensure(start["intake"]["source"] == guard.get_record(job).proof(), "Wrong source")
        else:
            start = review.create(root, job, item["task"], item["case"], item["raw"])
    except guard.FormatError:
        try:
            review.load(root, job)
        except review.MissingError:
            return dict(item, status="invalid", initial=None, patch=False, approved=False,
                        effective=None, gate=None, before=None, public=None, holdout=None, rev=None)
        raise ValueError("Invalid job was persisted")
    ensure(start == review.load(root, job) and start["intake"]["raw"] == item["raw"],
           "Input did not survive reload")
    result = start
    if start["diff"]:
        ensure(start["status"] == "awaiting_approval" and not start["approved"]
               and all(start[k] is None for k in ("after", "holdout", "gate")), "Approval bypass")
        result = review.decide(root, job, True, start["rev"])
    ensure(review.load(root, job) == result, "Receipt mismatch")
    suite = result["after"] or result["before"]
    return dict(item, status=result["status"], initial=start["status"], patch=bool(start["diff"]),
                approved=result["approved"], effective=result["expression"], gate=result["gate"],
                before=result["before"]["passed"], public=suite["passed"],
                holdout=result["holdout"]["passed"] if result["holdout"] else None, rev=result["rev"])


def summarize(traces):
    def take(group):
        return [x for x in traces.values() if x["group"] == group]
    first, retry, missed = map(take, ("first", "retry", "missed"))
    counts = Counter(x["status"] for x in first)
    before = sum(x["history"] in GOOD for x in first)
    recovered = [x["id"] for x in first if x["status"] in GOOD and x["history"] not in GOOD]
    residual = [x["id"] for x in first if x["status"] not in GOOD]
    ensure((len(first), before, recovered, residual) == (110, 105, list(CASES[:3]), list(CASES[3:])),
           "首答结果与发布门槛不符")
    ensure(counts == {"passed": 107, "unchanged": 1, "invalid": 1, "failed": 1},
           "Do not count no-ops as repairs")
    feedback = [traces["08-feedback-" + job] for job in residual]
    ensure(all(x["parent"] == job and x["status"] == "passed" and x["approved"]
               for x, job in zip(feedback, residual)), "Retry not separately approved")
    ensure(len(missed) == 24 and all(x["public"] == x["holdout"] == 5
           and x["status"] == "failed" and x["approved"] for x in missed), "Gate failed")
    grid = matrix()
    novel, examples = stress()
    summary = dict(version="1.0.0", model=guard.MODEL, new_api_calls=0, archive_size=226,
                   condition_records=len(first)+len(retry), first=dict(n=len(first), previous=before,
                   accepted=counts["passed"]+counts["unchanged"], outcomes=dict(counts),
                   recovered=recovered, residual=residual),
                   retry=dict(n=len(retry), outcomes=dict(Counter(x["status"] for x in retry))),
                   paired=dict(extra_archived_feedback=len(feedback), accepted_after_one_retry=110),
                   run=dict(inputs=len(traces), rows=sum(x["initial"] is not None for x in traces.values()),
                            approvals=sum(x["approved"] for x in traces.values()), missed_rejected=len(missed)),
                   grid=grid, stress=novel, trace_sha256=checksum(traces), stress_sha256=checksum(examples),
                   protocol_sha256=file_digest(OUT / "protocol.md"),
                   sources={p: file_digest(OLDER/p) for p in ("mutations.json", "history.json", "results.json")})
    return summary, examples


def verify(*, execute=False, save=False, progress=False):
    ensure(execute or not save, "不能用预测结果覆盖执行记录")
    jobs = inputs()
    expected = {key: predicted(row) for key, row in jobs.items()}
    summary, extra = summarize(expected)
    if execute:
        actual = {}
        with TemporaryDirectory(prefix="taskproof-release-") as temp:
            root = Path(temp)
            for i, (job, item) in enumerate(jobs.items(), 1):
                actual[job] = exercise(root, item)
                ensure(actual[job] == expected[job], f"Execution mismatch: {job}")
                if progress and (i % 20 == 0 or i == len(jobs)):
                    print(f"{i}/{len(jobs)} reviewed", flush=True)
            ensure(len(review.list_jobs(root)) == summary["run"]["rows"], "Incomplete queue")
        if save:
            write(OUT/"trace.json", actual)
            write(OUT/"stress.json", extra)
            write(OUT/"summary.json", summary)
    for name, value in (("trace", expected), ("stress", extra), ("summary", summary)):
        ensure(checksum(read(OUT/(name+".json"))) == checksum(value), "Wrong artifact: "+name)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    for flag in ("check", "write", "replay"):
        group.add_argument("--"+flag, action="store_true")
    args = p.parse_args()
    result = verify(execute=not args.check, save=args.write, progress=True)
    print("verified projections" if args.check else "executed and verified",
          "DeepSeek Flash: 105 -> 108/110; +2 paired archive retries; new API calls: 0")
    print(result["run"], result["grid"], result["stress"])


if __name__ == "__main__":
    main()
