"""Paired 2x2 factorial study. Split test inputs from the original source."""

from __future__ import annotations

import argparse
import operator
import re
from pathlib import Path

from .runtime import (
    MODELS,
    canonical,
    checksum,
    ensure,
    model,
    read,
    validate_answer,
    validate_meta,
    write,
)

# No overlap in function names, thresholds, business problems or text with v0.3.
# Balanced: each boundary operator occurs twice.
CASES = (
    (
        "parcel",
        "包裹体积 n 立方厘米，超过 4200 才加收 320 分，否则加收 0 分。",
        ">",
        4200,
        320,
        0,
    ),
    ("seat", "预约人数 n 达到 16 人时需要 2 间会议室，否则需要 1 间。", ">=", 16, 2, 1),
    ("lending", "图书借阅 n 天，至多 21 天返回 0，超过期限返回 1。", "<=", 21, 0, 1),
    ("quality", "抽检发现 n 个瑕疵，少于 7 个才返回 1，其他情况返回 0。", "<", 7, 1, 0),
    (
        "kilowatt",
        "用电 n 度，只有超过 275 度才进入档位 3，否则为档位 2。",
        ">",
        275,
        3,
        2,
    ),
    ("bundle", "购买 n 本书，至少 32 本运送方式为 9，否则为 4。", ">=", 32, 9, 4),
    (
        "pixel",
        "图像宽度 n 像素，不超过 1536 返回 1，否则需缩小并返回 0。",
        "<=",
        1536,
        1,
        0,
    ),
    ("queue", "前面等待人数 n 不到 13 人时走通道 2，否则走通道 5。", "<", 13, 2, 5),
)
CELL = {"spec": (0, 0), "source": (1, 0), "tests": (0, 1), "both": (1, 1)}
SEEDS = (17, 42, 83)
TEMP = 0.35
BUDGET = 24
GRAMMAR = """root ::= "n " op " " number
op ::= "<=" | ">=" | "<" | ">" | "==" | "!="
number ::= "0" | [1-9] [0-9]? [0-9]? [0-9]? [0-9]? [0-9]?"""
OP = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}
FLIP = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
ROOT = Path(__file__).resolve().parents[1] / "evidence06"


def original(case):
    return f"n {FLIP[case[2]]} {case[3]}"


def probes(case, hidden):
    t = case[3]
    return (
        (1, t - 3, t + 4, 2 * t + 11, 1000001)
        if hidden
        else (0, t - 1, t, t + 1, 2 * t)
    )


def fee(case, op, k, x):
    return case[4] if OP[op](x, k) else case[5]


def examples(case):
    _, _, op, k, _, _ = case
    return [
        (x, fee(case, op, k, x), fee(case, FLIP[op], k, x)) for x in probes(case, False)
    ]


def messages(case, cell):
    tid, spec, _, _, yes, no = case
    src, tests = CELL[cell]
    parts = ["补全 Python 条件。n 是非负整数。只输出条件。", "需求：" + spec]
    if src:
        parts.append(f"原件：def {tid}(n): return {yes} if {original(case)} else {no}")
    if tests:
        parts.append(
            "公开测试 n:期望/实际 "
            + " ".join(f"{x}:{a}/{b}" for x, a, b in examples(case))
        )
    parts.append(f"目标：return {yes} if [条件] else {no}")
    parts.append("条件：")
    return [{"role": "user", "content": "\n".join(parts)}]


def grid():
    # Rotate order across task IDs; seed is paired within every task.
    for i, case in enumerate(CASES):
        keys = list(CELL)
        turn = i % 4
        for cell in keys[turn:] + keys[:turn]:
            for seed in SEEDS:
                yield case, cell, seed


def design():
    data = [
        {
            "task": c[0],
            "spec": c[1],
            "truth": [c[2], c[3]],
            "old": original(c),
            "yes": c[4],
            "no": c[5],
            "public": probes(c, False),
            "held_out": probes(c, True),
            "inputs": {key: checksum(messages(c, key)) for key in CELL},
        }
        for c in CASES
    ]
    return dict(
        schema=6,
        models=MODELS,
        tasks=data,
        temperature=TEMP,
        top_p=0.95,
        top_k=40,
        repeat_penalty=1,
        seeds=SEEDS,
        max_tokens=BUDGET,
        grammar=GRAMMAR,
        cells=CELL,
        unit="task",
        metric="complete integer-domain agreement; unparseable is failure",
        order=[(c[0], k, i) for c, k, i in grid()],
    )


def assess(case, answer):
    _, _, op, t, _, _ = case
    text = answer["text"]
    match = re.fullmatch(r"n (<=|>=|<|>|==|!=) (0|[1-9][0-9]{0,5})", text)
    if not match or answer["reason"] != "stop":
        return dict(
            status="invalid",
            copied=False,
            public_pass=None,
            hidden_pass=None,
            witness=None,
        )
    prog, k = match[1], int(match[2])

    def same(x):
        return fee(case, op, t, x) == fee(case, prog, k, x)

    # Integer comparisons change truth only at a threshold or the next integer.
    # Representatives cover each singleton and every constant region, even for '!='.
    reps = sorted({0, t - 1, t, t + 1, max(k - 1, 0), k, k + 1})
    counter = next((x for x in reps if not same(x)), None)
    witness = (
        None
        if counter is None
        else [counter, fee(case, op, t, counter), fee(case, prog, k, counter)]
    )
    pub = sum(map(same, probes(case, False)))
    hidden = sum(map(same, probes(case, True)))
    return dict(
        status="passed" if counter is None else "wrong",
        copied=text == original(case),
        public_pass=pub,
        hidden_pass=hidden,
        witness=witness,
    )


def make_row(case, cell, seed, answer):
    validate_answer(answer, BUDGET)
    return {
        "task": case[0],
        "cell": cell,
        "seed": seed,
        "prompt": checksum(messages(case, cell)),
        "answer": answer,
        "result": assess(case, answer),
    }


def validate(d, key, complete=True):
    ensure(
        type(d) is dict
        and set(d) == {"plan", "meta", "rows"}
        and d["plan"] == checksum(design()),
        "Plan or schema mismatch",
    )
    validate_meta(d["meta"], key)
    rows = d["rows"]
    jobs = list(grid())
    ensure(
        type(rows) is list
        and (len(rows) == len(jobs) if complete else len(rows) <= len(jobs)),
        "Unexpected row count",
    )
    for i, (args, r) in enumerate(zip(jobs, rows)):
        ensure(
            canonical(r) == canonical(make_row(*args, r["answer"])), f"Row mismatch {i}"
        )
    return rows


def freeze(out):
    path = out / "plan.json"
    if path.exists():
        ensure(
            canonical(read(path)) == canonical(design()),
            "Refusing to change an existing study",
        )
    else:
        write(path, design())
    print("plan", checksum(design()), "per model", len(list(grid())), flush=True)


def run(key, out, path=None):
    freeze(out)
    dest = out / (key + ".json")
    data = read(dest) if dest.exists() else None
    if data is not None:
        validate(data, key, False)
        if len(data["rows"]) == len(list(grid())):
            return
    with model(key, path) as llm:
        if data is None:
            data = {"meta": llm.meta, "plan": checksum(design()), "rows": []}
        ensure(
            data["meta"] == llm.meta, "Engine changed: choose another output directory"
        )
        for case, cell, seed in list(grid())[len(data["rows"]) :]:
            a = llm.infer(
                messages(case, cell),
                GRAMMAR,
                seed=seed,
                temperature=TEMP,
                max_tokens=BUDGET,
            )
            r = make_row(case, cell, seed, a)
            data["rows"].append(r)
            write(dest, data)
            print(
                key,
                len(data["rows"]),
                case[0],
                cell,
                seed,
                a["text"],
                r["result"]["status"],
                a["ms"],
                flush=True,
            )
    validate(data, key)
    print("OK", key, len(data["rows"]), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("key", choices=["freeze", *MODELS])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", type=Path)
    args = p.parse_args()
    if args.key == "freeze":
        freeze(args.out)
    else:
        run(args.key, args.out, args.model)
