"""Generate one condition, never a whole program or a command. The model cannot approve."""

from pathlib import Path
import argparse
import json
import sys
import tempfile

import repair04 as rp
from cases03 import TASKS, source
from arena03 import Engine, records, digest

GRAMMAR = """root ::= "n " op " " number
op ::= "<=" | ">=" | "<" | ">" | "==" | "!="
number ::= "0" | [1-9] [0-9]? [0-9]? [0-9]? [0-9]? [0-9]?"""


def messages(task, case, profile="source"):
    if profile == "spec":
        return [
            {
                "role": "user",
                "content": f"""按需求补全 Python 条件。n 是非负整数。只输出条件，不要给出解释。
需求：{task["spec"]}
目标：return {task["yes"]} if [条件] else {task["no"]}
条件：""",
            }
        ]
    if profile != "source":
        raise ValueError("Unknown prompt profile")
    samples = " ".join(f"{x}:{y}/{a}" for x, y, a in records(task, case, "public"))
    return [
        {
            "role": "user",
            "content": f"""按需求补全 Python 条件。n 是非负整数。只输出条件，不要给出解释。
需求：{task["spec"]}
原件：{source(task, task["sources"][case])}公开测试 n:期望/实际 {samples}
目标：return {task["yes"]} if [条件] else {task["no"]}
条件：""",
        }
    ]


def propose(engine, root, job, task_id, case, profile="source"):
    task = TASKS[task_id]
    msg = messages(task, case, profile)
    a = engine.ask(msg, GRAMMAR, 24)
    if a["reason"] != "stop":
        raise ValueError("Incomplete response; no candidate created.")
    expr = rp.normalize(a["raw"])
    label = engine.meta["arm"] + ":" + engine.meta["sha256"][:16]
    s = rp.create(root, job, task_id, case, expr, label)
    return {
        "model": engine.meta,
        "prompt_sha256": digest(msg),
        "grammar_sha256": digest(GRAMMAR),
        "answer": a,
        "proposal": s,
    }


def batch(engine, out, profile="source"):
    """Automatic review is restricted to the six synthetic bug fixtures in a disposable DB."""
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        for tid in TASKS:
            obj = propose(engine, Path(tmp), "lab-" + tid, tid, "bug", profile)
            s = obj["proposal"]
            obj["profile"] = profile
            obj["policy"] = "isolated-fixture-only"
            if s["status"] == "awaiting_approval":
                s = rp.decide(Path(tmp), s["id"], True, s["rev"])
            obj["result"] = s
            (out / (tid + ".json")).write_text(
                json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8"
            )
            print(tid, obj["answer"]["raw"], s["status"], s["detail"], flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arm", choices=["qwen", "smol"], default="qwen")
    p.add_argument("--model", type=Path)
    p.add_argument("--prompt", choices=("source", "spec"), default="source")
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("propose")
    x.add_argument("job")
    x.add_argument("--task", choices=TASKS, default="shipping")
    x.add_argument("--case", choices=("bug", "cap", "clean"), default="bug")
    x.add_argument("--root", type=Path, default=rp.ROOT)
    b = sub.add_parser("bench")
    b.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    engine = Engine(a.arm, a.model)
    try:
        if a.cmd == "bench":
            batch(engine, a.out, a.prompt)
        else:
            obj = propose(engine, a.root, a.job, a.task, a.case, a.prompt)
            state = obj["proposal"]
            print(state["id"], state["status"], state["expression"])
            print(state["diff"])
            print(state["detail"])
            if state["status"] == "failed":
                return 1
        return 0
    finally:
        engine.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"Generation stopped: {exc}")
