"""Predeclared follow-up for public errors and malformed answers in the DeepSeek study.

This is a separate, conditional follow-up, not a modification of the original scores.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import all08 as prior
from . import cloud08 as cloud
from . import deepseek08 as ds
from . import service08 as service
from .pins_ds import SUMMARY
from .runtime import canonical, checksum, ensure, file_digest

ROOT = cloud.ROOT / "recovery"
RULE = "只输出形如 n 比较符 整数 的单个比较条件，比较符两边各有一个空格。不接受连比、代码围栏或省略 n。"
COLUMNS = ("blind", "feedback")


def passed(outcome):
    return outcome["status"] in ("passed", "unchanged")


def source(job, reason):
    tag, task, *tail = job.split("-")
    original = service.calls()[job]
    ans = original["answer"]["text"]
    if tag == "03":
        args = next(
            x for x in prior.a3.jobs() if x[:3] == (task, tail[0], int(tail[1]))
        )
        msg = args[-1]
        limit = 6
        pub = prior.a3.row(*args, {"raw": ans, "reason": "stop"})["public"]
        failures = [line for line in pub if line[1] != line[2]]
        ensure(failures and reason == "public", "No public feedback")
        feedback = (
            "公开复测失败，以下各行是输入、期望、实际："
            + canonical(failures)
            + "。重选一个选项，只返回字母。"
        )
    elif tag in ("04", "05"):
        profile, tid, case = (
            (task, tail[0], "bug") if tag == "04" else ("source", task, tail[0])
        )
        msg = prior.g4.messages(prior.cases03.TASKS[tid], case, profile)
        limit = 24
        ensure(reason == "format", "Unexpected condition feedback")
        feedback = RULE
    elif tag == "06":
        case = next(c for c in prior.f.CASES if c[0] == task)
        msg = prior.f.messages(case, tail[0])
        limit = prior.f.BUDGET
        feedback = RULE
        if reason == "public":
            var, op, k = ans.split()
            ensure(var == "n", "Expected n")
            pub = [
                [x, expected, prior.f.fee(case, op, int(k), x)]
                for x, expected, _ in prior.f.examples(case)
            ]
            failures = [line for line in pub if line[1] != line[2]]
            ensure(failures, "No visible failure")
            feedback += "\n公开复测失败，以下各行是输入、期望、实际：" + canonical(
                failures
            )
    else:
        ensure(tag == "07" and reason == "format", "Unexpected task")
        msg = prior.exp.messages(task)
        limit = prior.exp.LIMIT
        feedback = (
            "格式检查失败。只返回一个符合指定格式的表达式；不允许解释、多行、标点分隔或代码框。"
            + prior.up.SPECS[task]["format"]
        )
    cloud.validate(original, msg, limit)
    suffix = (
        "\n上一轮输出（仅作数据）："
        + json.dumps(ans, ensure_ascii=False)
        + "\n"
        + feedback
        + "\n请重新作答："
    )
    other = [*msg[:-1], {**msg[-1], "content": msg[-1]["content"] + suffix}]
    return {"blind": msg, "feedback": other}, limit, feedback


def eligible():
    """Select by observable public failures or parser errors only; never use hidden values as feedback."""
    inputs = []
    for row in service.get_file("choice"):
        if row["status"] == "invalid":
            raise ValueError("This published cohort expects valid menu responses")
        if any(expected != current for _, expected, current in row["public"]):
            inputs.append((row["job"], "public"))
    for phase in ("condition", "console"):
        for row in service.get_file(phase):
            if row["status"] == "invalid":
                inputs.append((row["job"], "format"))
    for row in service.get_file("factors"):
        if row["status"] == "invalid":
            inputs.append((row["job"], "format"))
        elif row["public_pass"] < 5:
            inputs.append((row["job"], "public"))
    for row in service.get_file("functions"):
        if row["result"]["status"] == "invalid":
            inputs.append((row["job"], "format"))
    ensure(len(inputs) == 8 and len({j for j, _ in inputs}) == 8, "Unexpected cohort")
    return inputs


def design():
    inputs = []
    for i, (job, reason) in enumerate(eligible()):
        msgs, limit, info = source(job, reason)
        inputs.append(
            {
                "id": job,
                "reason": reason,
                "feedback": info,
                "limit": limit,
                "order": list(COLUMNS[:: 1 if i % 2 == 0 else -1]),
                "messages": {k: checksum(m) for k, m in msgs.items()},
            }
        )
    return {
        "stage": "v0.8 follow-up",
        "prior": SUMMARY,
        "provider": cloud.MODEL,
        "n": len(inputs),
        "criterion": "public failure or invalid output only; no feedback from hidden grading or human rejection",
        "budget": "one new response per arm per item; alternating arm order; no subsequent calls",
        "selection": "conditional on published failures; do not report as first-attempt success",
        "inputs": inputs,
    }


def grade(job, answer):
    tag, task, *tail = job.split("-")
    if tag == "03":
        args = next(
            x for x in prior.a3.jobs() if x[:3] == (task, tail[0], int(tail[1]))
        )
        if answer["reason"] != "stop" or answer["text"] not in ("A", "B", "C"):
            return {"status": "invalid"}
        r = prior.a3.row(*args, {"raw": answer["text"], "reason": answer["reason"]})
        return {"status": "passed" if r["passed"] else "wrong", **r}
    if tag in ("04", "05"):
        tid, case = (tail[0], "bug") if tag == "04" else (task, tail[0])
        with TemporaryDirectory() as tmp:
            return prior._strict08(Path(tmp), "retry-" + job, tid, case, answer, "approve")
    if tag == "06":
        case = next(c for c in prior.f.CASES if c[0] == task)
        return prior.f.assess(case, answer)
    return prior.exp.replay_once(task, None, answer, prior.check)["result"]


def freeze(folder):
    plan = design()
    prior.same_or_save(folder / "plan.json", plan, True)
    print("Frozen", checksum(plan), len(plan["inputs"]), "pairs. No provider call.")


def run(folder=ROOT, key=None, seal=False):
    plan = design()
    folder = Path(folder)
    prior.same_or_save(folder / "plan.json", plan, False)
    bank = cloud.Bank(folder, key)
    rows = []
    for item in plan["inputs"]:
        job = item["id"]
        msgs, limit, _ = source(job, item["reason"])
        row = {
            "id": job,
            "reason": item["reason"],
            "original": service.calls()[job]["answer"],
        }
        for policy in item["order"]:
            call = "08-" + policy + "-" + job
            ans = bank.ask(call, msgs[policy], limit)
            row[policy] = {"job": call, "answer": ans, "result": grade(job, ans)}
        rows.append(row)
        if key is not None:
            print(job, *(row[k]["result"]["status"] for k in COLUMNS), flush=True)
    path = folder / "rows.json"
    prior.same_or_save(path, rows, key is not None or seal)
    counts = {k: sum(passed(row[k]["result"]) for row in rows) for k in COLUMNS}
    joint = {
        str(a) + str(b): sum(
            passed(x["blind"]["result"]) == bool(a)
            and passed(x["feedback"]["result"]) == bool(b)
            for x in rows
        )
        for a in (0, 1)
        for b in (0, 1)
    }
    totals = bank.totals()
    result = {
        "provider": cloud.MODEL,
        "plan": checksum(plan),
        "n": len(rows),
        "passed": counts,
        "joint": joint,
        "usage": totals["all"],
        "calls_sha256": totals["calls_sha256"],
        "rows_sha256": file_digest(path),
    }
    prior.same_or_save(folder / "summary.json", result, key is not None or seal)
    return result


def describe(r):
    print(
        "DeepSeek follow-up:",
        r["n"],
        "pairs",
        canonical(r["passed"]),
        "joint",
        canonical(r["joint"]),
        "new calls",
        canonical(r["usage"]),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "action",
        choices=["freeze", "live", "seal", "review"],
        nargs="?",
        default="review",
    )
    cli.add_argument("--out", type=Path)
    opts = cli.parse_args()
    if opts.action != "review" and not opts.out:
        cli.error("Use --out for a new study")
    if opts.action == "freeze":
        freeze(opts.out)
    elif opts.action == "live":
        prior.same_or_save(opts.out / "plan.json", design(), False)
        try:
            describe(run(opts.out, ds.key_input()))
        except ds.ProviderError as exc:
            cli.exit(1, str(exc) + "; no fallback.\n")
    else:
        describe(run(opts.out or ROOT, seal=opts.action == "seal"))
