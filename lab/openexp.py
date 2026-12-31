"""Constrained repairs on six one-site mutations, with pinned source evidence."""

from __future__ import annotations

import argparse
import ast
import json
from functools import lru_cache
from pathlib import Path

from . import upstream as up
from .runtime import (
    MODELS,
    canonical,
    checksum,
    ensure,
    file_digest,
    model,
    read,
    validate_answer,
    validate_meta,
    write,
)

ROOT = Path(__file__).resolve().parents[1] / "evidence07"
SEEDS = (17, 42, 83)
TEMP = 0.35
LIMIT = 40
AUTOMATIC = "fixture-only"
ORDER = list(up.SPECS)


def render_fault(key):
    task = up.SPECS[key]
    src = up.program(key, task["broken"])
    # Remove docstrings, do not pass the gold file, replacement or oracle to the prompt.
    tree = ast.parse(src)
    f = tree.body[0]
    if ast.get_docstring(f):
        f.body.pop(0)
    return ast.unparse(tree)


def public_misses(rows):
    return [
        {"args": x["input"], "expected": x["expected"], "actual": x["actual"]}
        for x in rows["cases"]
        if not x["ok"]
    ]


def messages(key, feedback=()):
    s = up.SPECS[key]
    public = up.before(key)
    chunks = [
        "修复一个 Python 函数的回归。只返回需要替换的表达式，不要解释。",
        "要求：" + s["goal"],
        "现有代码：\n" + render_fault(key),
        "要改的片段：" + s["broken"],
        "格式：" + s["format"],
        "原件公开失败：" + canonical(public_misses(public)[:2]),
    ]
    for failed in feedback:
        chunks.append(
            "前次候选："
            + failed["candidate"]
            + "。复测仍失败："
            + canonical(failed["public_errors"][:2])
        )
    if feedback:
        chunks.append("使用上面公开的反例重新计算，不要重复未通过的答案。")
    chunks.append("替换表达式：")
    return [{"role": "user", "content": "\n".join(chunks)}]


def request(llm, key, seed, feedback=()):
    return llm.infer(
        messages(key, feedback),
        up.SPECS[key]["grammar"],
        seed=seed,
        temperature=TEMP,
        max_tokens=LIMIT,
    )


def decode(key, answer):
    validate_answer(answer, LIMIT)
    if answer["reason"] != "stop":
        return None
    try:
        expr = up.expression(key, answer["text"])
    except ValueError:
        return None
    return up.proposal(key, expr)


def expected_plan():
    return {
        "version": 7,
        "protocol": AUTOMATIC,
        "fixtures": up.integrity(),
        "seeds": SEEDS,
        "models": MODELS,
        "temperature": TEMP,
        "limit": LIMIT,
        "top_p": 0.95,
        "top_k": 40,
        "repeat_penalty": 1,
        "tasks": {
            k: {
                "name": s["label"],
                "prompt": checksum(messages(k)),
                "baseline": up.before(k),
                "gbnf": s["grammar"],
                "grid_size": len(json.loads(up.sweep_args(k))),
            }
            for k, s in up.SPECS.items()
        },
    }


def schedule():
    for k in ORDER:
        for seed in SEEDS:
            yield k, seed


def freeze(folder):
    path = folder / "plan.json"
    plan = expected_plan()
    if path.exists():
        ensure(
            canonical(read(path)) == canonical(plan), "Experiment definition changed"
        )
    else:
        write(path, plan)
    print("openpyxl", up.MANIFEST, "plan", checksum(plan), flush=True)
    return plan


def replay_once(key, seed, answer, verify=up.verify):
    p = decode(key, answer)
    if not p:
        result = {"status": "invalid", "public": None, "holdout": None, "grid": None}
    elif not p["diff"]:
        result = {
            "status": "unchanged_error",
            "public": up.before(key),
            "holdout": None,
            "grid": None,
        }
    else:
        result = verify(p)
    return {
        "task": key,
        "seed": seed,
        "prompt": checksum(messages(key)),
        "answer": answer,
        "proposal": p,
        "result": result,
    }


def validate(key, data, plan, complete=True):
    ensure(
        type(data) is dict and set(data) == {"meta", "plan", "rows"},
        "Invalid file shape",
    )
    validate_meta(data["meta"], key)
    ensure(data["plan"] == checksum(plan), "Mismatched experiment")
    rows = data["rows"]
    jobs = list(schedule())
    ensure(
        type(rows) is list
        and (len(rows) == len(jobs) if complete else len(rows) <= len(jobs)),
        "Wrong row count",
    )

    # Replay each distinct normalized candidate in fresh isolated interpreters.
    @lru_cache(maxsize=64)
    def once(k, value):
        return up.verify(up.proposal(k, value))

    def replay(p):
        return once(p["task"], p["replacement"])

    for job, row in zip(jobs, rows):
        ensure(
            canonical(row) == canonical(replay_once(*job, row["answer"], replay)),
            f"Cannot reproduce {key} {job}",
        )
    return rows


def bench(folder, arm, path):
    plan = freeze(folder)
    file = folder / (arm + ".json")
    data = read(file) if file.exists() else None
    if data is not None:
        if len(validate(arm, data, plan, False)) == len(list(schedule())):
            return
    with model(arm, path) as llm:
        if data is None:
            data = {"meta": llm.meta, "plan": checksum(plan), "rows": []}
        ensure(data["meta"] == llm.meta, "Resume requires the same model")
        for k, seed in list(schedule())[len(data["rows"]) :]:
            a = request(llm, k, seed)
            row = replay_once(k, seed, a)
            data["rows"].append(row)
            write(file, data)
            print(
                arm,
                len(data["rows"]),
                k,
                seed,
                a["text"],
                row["result"]["status"],
                a["ms"],
                flush=True,
            )
    print("OK", arm, len(data["rows"]), flush=True)


def make_controls():
    rows = []
    for k, s in up.SPECS.items():
        p = up.proposal(k, s["true"])
        r = up.verify(p)
        ensure(
            r["status"] == "passed" and up.before(k)["passed"] < 5,
            "Invalid positive control",
        )
        rows.append({"id": k, "proposal": p, "result": r})
    for label, k, v, want in [
        ("near_miss", "pixels", "math.ceil(value * dpi / 73)", "hidden_failed"),
        ("alternative", "clock", "value.microsecond / 1000000", "passed"),
        ("bad_case", "index", "col.swapcase()", "public_failed"),
    ]:
        p = up.proposal(k, v)
        r = up.verify(p)
        ensure(r["status"] == want, label)
        rows.append({"id": label, "proposal": p, "result": r})
    return rows


def summarize(rows):
    def count(sub):
        return sum(r["result"]["status"] == "passed" for r in sub)

    cells = {k: [r for r in rows if r["task"] == k] for k in ORDER}
    return {
        "trials": len(rows),
        "passed": count(rows),
        "per_task": {k: count(g) for k, g in cells.items()},
        "all_seeds": sum(count(g) == len(SEEDS) for g in cells.values()),
        "at_least_one": sum(count(g) > 0 for g in cells.values()),
        "statuses": {
            s: sum(r["result"]["status"] == s for r in rows)
            for s in (
                "passed",
                "unchanged_error",
                "invalid",
                "public_failed",
                "hidden_failed",
                "grid_failed",
            )
        },
        "input_tokens": sum(r["answer"]["input_tokens"] for r in rows),
        "output_tokens": sum(r["answer"]["output_tokens"] for r in rows),
        "ms": sum(r["answer"]["ms"] for r in rows),
    }


def review(folder=ROOT, seal=False):
    folder = Path(folder)
    plan = expected_plan()
    ensure(canonical(plan) == canonical(read(folder / "plan.json")), "Plan drift")
    controls = make_controls()
    cfile = folder / "controls.json"
    if seal and not cfile.exists():
        write(cfile, controls)
    ensure(canonical(controls) == canonical(read(cfile)), "Control drift")
    summary = {
        "plan": checksum(plan),
        "controls": len(controls),
        "arms": {},
        "grid_size": sum(t["grid_size"] for t in plan["tasks"].values()),
        "sha256": {
            x: file_digest(folder / x)
            for x in ["plan.json", "controls.json", "base.json", "coder.json"]
        },
    }
    for key in MODELS:
        d = read(folder / (key + ".json"))
        rows = validate(key, d, plan)
        summary["arms"][key] = summarize(rows)
    dest = folder / "summary.json"
    if seal and not dest.exists():
        write(dest, summary)
    ensure(canonical(summary) == canonical(read(dest)), "Summary or digest mismatch")
    return summary


def describe(s):
    print(
        "openpyxl 3.1.5 | six intentionally mutated functions | grid inputs:",
        s["grid_size"],
    )
    for k, d in s["arms"].items():
        print(
            k,
            "passed",
            d["passed"],
            "/",
            d["trials"],
            "all three seeds",
            d["all_seeds"],
            "/ 6",
        )
    print("Control records verified:", s["controls"], "(not model outputs).")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=["freeze", "review", "seal", *MODELS],
        nargs="?",
        default="review",
    )
    p.add_argument("--out", type=Path)
    p.add_argument("--model", type=Path)
    a = p.parse_args()
    if a.action in ("review", "seal"):
        describe(review(a.out or ROOT, a.action == "seal"))
    else:
        if not a.out:
            p.error(
                "Specify --out for model runs; avoid the published evidence directory."
            )
        if a.action == "freeze":
            freeze(a.out)
        else:
            bench(a.out, a.action, a.model)
