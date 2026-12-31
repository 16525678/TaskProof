"""Single-decision evaluation on trusted integer predicates. No external service."""

from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
import sys
import time
import operator
from pathlib import Path
from cases03 import TASKS, source

LETTERS = "ABC"
ORDER = ("clean", "cap", "bug")
OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
DEFAULTS = {
    "qwen": Path(
        "F:/gpt/spatial-llm-4d/.e3va-runtime/qwen2.5-0.5b-instruct-q4_k_m.gguf"
    ),
    "smol": Path("F:/gpt/tmp/tp345/SmolLM2-135M-Instruct-Q4_K_M.gguf"),
}


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def compute(task, expr, n):
    def value(node):
        if type(node) is ast.Constant and type(node.value) is int:
            return node.value
        if type(node) is ast.Name and node.id == "n":
            return n
        raise ValueError("not an integer comparison")

    x = ast.parse(expr, mode="eval").body
    if (
        type(x) is not ast.Compare
        or not 1 <= len(x.ops) <= 2
        or not all(type(op) in OPS for op in x.ops)
    ):
        raise ValueError("invalid comparison")
    vals = list(map(value, [x.left, *x.comparators]))
    good = all(OPS[type(op)](a, b) for a, b, op in zip(vals, vals[1:], x.ops))
    return task["yes"] if good else task["no"]


def records(task, case, group):
    return [[n, y, compute(task, task["sources"][case], n)] for n, y in task[group]]


def score(rows):
    return sum(y == a for n, y, a in rows)


def prompt(task, case, menu):
    test = " ".join(f"{n}:{y}/{a}" for n, y, a in records(task, case, "public"))
    options = "\n".join(
        f"{letter}. {task['sources'][pick]}" for letter, pick in zip(LETTERS, menu)
    )
    return [
        {
            "role": "user",
            "content": f"""n 是非负整数。{task["spec"]}
{source(task, task["sources"][case])}公开测试 n:期望/实际 {test}
选符合需求的条件。只答 A、B 或 C。
{options}""",
        }
    ]


def jobs():
    for task_id, t in TASKS.items():
        for case in t["sources"]:
            for k in range(3):
                menu = list(ORDER[k:] + ORDER[:k])
                yield task_id, case, k, menu, prompt(t, case, menu)


class Engine:
    def __init__(self, name, model=None):
        if not model and not os.getenv("TASKPROOF_" + name.upper()):
            model = DEFAULTS[name]
            if Path("F:/gpt/spatial-llm-4d/.e3va-runtime/lib").is_dir():
                sys.path.append("F:/gpt/spatial-llm-4d/.e3va-runtime/lib")
        path = Path(model or os.environ["TASKPROOF_" + name.upper()])
        if not path.is_file() or path.suffix.lower() != ".gguf":
            raise ValueError("Supply a local instruction GGUF via --model.")
        import llama_cpp

        self.api = llama_cpp
        with path.open("rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        self.meta = dict(
            arm=name,
            filename=path.name,
            sha256=sha,
            engine=llama_cpp.__version__,
            seed=42,
            temperature=0,
            n_ctx=768,
            threads=2,
        )
        self.llm = llama_cpp.Llama(
            model_path=str(path),
            n_ctx=768,
            n_gpu_layers=0,
            n_threads=2,
            n_threads_batch=2,
            seed=42,
            verbose=False,
        )

    def ask(self, messages, gbnf, max_tokens):
        g = self.api.LlamaGrammar.from_string(gbnf, verbose=False)
        start = time.perf_counter()
        r = self.llm.create_chat_completion(
            messages=messages,
            grammar=g,
            temperature=0,
            seed=42,
            repeat_penalty=1.0,
            stream=False,
            max_tokens=max_tokens,
        )
        elapsed = round((time.perf_counter() - start) * 1000)
        c = r["choices"][0]
        return dict(
            raw=c["message"]["content"],
            reason=c["finish_reason"],
            elapsed_ms=elapsed,
            tokens_in=r["usage"]["prompt_tokens"],
            tokens_out=r["usage"]["completion_tokens"],
        )

    def close(self):
        self.llm.close()


def row(tid, case, k, menu, msg, answer):
    task = TASKS[tid]
    raw = answer["raw"]
    if answer["reason"] != "stop" or raw not in tuple(LETTERS):
        raise ValueError("invalid decision")
    chosen = menu[LETTERS.index(raw)]
    public = records(task, chosen, "public")
    hidden = records(task, chosen, "hidden")
    return dict(
        task=tid,
        case=case,
        rotation=k,
        menu=menu,
        prompt_sha256=digest(msg),
        choice=chosen,
        answer=answer,
        public=public,
        holdout=hidden,
        blocked=score(public) == 5 and score(hidden) < 5,
        passed=score(public) == score(hidden) == 5,
    )


def run(name, out, model=None):
    out.parent.mkdir(exist_ok=True, parents=True)
    engine = Engine(name, model) if name != "rules" else None
    try:
        meta = engine.meta if engine else {"arm": "rules"}
        data = {"version": "0.3.0", "model": meta, "rows": []}
        if out.exists():
            prev = json.loads(out.read_text(encoding="utf8"))
            if prev["model"] != meta:
                raise ValueError("Run identity changed; use a different file")
            data = prev
        for i, args in enumerate(jobs()):
            tid, case, k, menu, msg = args
            if i < len(data["rows"]):
                if data["rows"][i] != row(*args, data["rows"][i]["answer"]):
                    raise ValueError("different experiment")
                continue
            if engine:
                a = engine.ask(msg, 'root ::= "A" | "B" | "C"', 6)
            else:
                # Keep if all public cases pass, otherwise pick first public-pass expression.
                good = lambda c: score(records(TASKS[tid], c, "public")) == 5
                pick = case if good(case) else next(c for c in menu if good(c))
                a = dict(
                    raw=LETTERS[menu.index(pick)],
                    reason="stop",
                    elapsed_ms=0,
                    tokens_in=0,
                    tokens_out=0,
                )
            data["rows"].append(row(*args, a))
            tmp = out.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8"
            )
            tmp.replace(out)
            if i % 3 == 2:
                print(
                    name,
                    i + 1,
                    tid,
                    case,
                    [r["answer"]["raw"] for r in data["rows"][-3:]],
                    flush=True,
                )
        print(
            "completed",
            name,
            len(data["rows"]),
            sum(r["passed"] for r in data["rows"]),
            flush=True,
        )
    finally:
        if engine:
            engine.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("arm", choices=["rules", "qwen", "smol"])
    p.add_argument("--model", type=Path)
    p.add_argument("--out", type=Path)
    opt = p.parse_args()
    run(opt.arm, opt.out or Path("runs03") / (opt.arm + ".json"), opt.model)
