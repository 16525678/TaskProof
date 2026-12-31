"""DeepSeek-only Studio. Replay never opens a network connection."""

from __future__ import annotations

import threading
from functools import lru_cache

from . import cloud08 as cloud
from . import openexp as exp
from . import rounds
from .deepseek08 import ProviderError
from .runtime import canonical, checksum, ensure, file_digest, read

MODES = ("recorded", "online")


def validate_config(c):
    ensure(
        c["mode"] in MODES
        and c["arm"] == cloud.MODEL
        and type(c["first"]) is int
        and 1 <= c["first"] <= 3,
        "DeepSeek fixture selection",
    )
    if c["mode"] == "online":
        ensure(c["first"] == 1, "Online begins at round one")


class Session:
    """No key in a request model, cookie or database. At most 12 completions per launch."""

    def __init__(self, key):
        self.__key = key
        self.lock = threading.Lock()
        self.left = 12

    def generate(self, state):
        task = state["config"]["task"]
        earlier = state["steps"]
        feedback = rounds.feedback(earlier, state["config"]["policy"])
        with self.lock:
            if self.left < 1:
                raise ProviderError("Session budget exhausted")
            self.left -= 1
        return as_record(
            cloud.generate(self.__key, exp.messages(task, feedback), exp.LIMIT),
            "deepseek:online",
        )

    def close(self):
        with self.lock:
            self.__key = None
            self.left = 0


def summary():
    from .pins_ds import SUMMARY

    file = cloud.ROOT / "summary.json"
    ensure(file_digest(file) == SUMMARY, "DeepSeek summary changed")
    data = read(file)
    ensure(data["model"] == cloud.MODEL, "Wrong model")
    return data


def get_file(name):
    stats = summary()
    f = cloud.ROOT / (name + ".json")
    ensure(file_digest(f) == stats["sha256"][f.name], "Result file changed")
    return read(f)


@lru_cache(maxsize=1)
def calls():
    rows = {p.stem: read(p) for p in (cloud.ROOT / "calls").glob("*.json")}
    ensure(
        checksum(rows) == summary()["usage"]["calls_sha256"], "DeepSeek output changed"
    )
    return rows


def as_record(row, source):
    return {
        "source": source,
        "prompt": row["prompt"],
        "answer": row["answer"],
        "meta": {k: v for k, v in row.items() if k not in ("prompt", "answer")},
    }


def archived(state):
    c = state["config"]
    pairs = get_file("retries")
    pair = next(x for x in pairs if (x["task"], x["first"]) == (c["task"], c["first"]))
    archived = pair[c["policy"]]["steps"]
    i = len(state["steps"])
    ensure(i < len(archived), "End of recorded trajectory")
    for prev, expected in zip(state["steps"], archived):
        ensure(
            canonical(prev["result"]) == canonical(expected["result"])
            and canonical(prev["answer"]) == canonical(expected["answer"]),
            "History drift",
        )
    row = calls()[archived[i]["job"]]
    ensure(archived[i]["prompt"] == row["prompt"], "Unmatched source")
    return as_record(row, "deepseek:recorded")


def draft(state, record):
    c = state["config"]
    validate_config(c)
    steps = state["steps"]
    if c["mode"] == "recorded":
        ensure(
            canonical(record) == canonical(archived(state)), "Archived answer mismatch"
        )
    else:
        ensure(record["source"] == "deepseek:online", "Not an online answer")
    feedback = rounds.feedback(steps, c["policy"])
    messages = exp.messages(c["task"], feedback)
    ensure(
        not ({"prompt", "answer"} & set(record["meta"])), "Invalid provider metadata"
    )
    cloud.validate(
        {**record["meta"], "prompt": record["prompt"], "answer": record["answer"]},
        messages,
        exp.LIMIT,
    )
    turn = rounds.propose(
        c["task"],
        exp.SEEDS[c["first"] - 1],
        steps,
        c["policy"],
        record["answer"],
        record["source"],
    )
    turn.pop("seed")
    turn.update(meta=record["meta"], repeat=(c["first"] - 1 + len(steps)) % 3 + 1)
    new = [*steps, turn]
    return {**state, "steps": new, "status": rounds.status(new)}


def extra():
    from .pins_ds import FOLLOWUP, LIVE

    p = cloud.ROOT / "recovery"
    live = cloud.ROOT / "browser_live" / "live.json"
    ensure(
        file_digest(p / "summary.json") == FOLLOWUP and file_digest(live) == LIVE,
        "Supplement changed",
    )
    result = read(p / "summary.json")
    ensure(file_digest(p / "rows.json") == result["rows_sha256"], "Follow-up changed")
    rows = read(p / "rows.json")
    more = {file.stem: read(file) for file in (p / "calls").glob("*.json")}
    ensure(checksum(more) == result["calls_sha256"], "Retry corpus changed")
    event = read(live)["events"][-1]["state"]["steps"][0]
    ensure(event["source"] == "deepseek:online", "Live evidence missing")
    more["08-web-live"] = {
        **event["meta"],
        "prompt": event["prompt"],
        "answer": event["answer"],
    }
    return result, rows, more


def rows_view():
    out = []
    all_calls = {**calls(), **extra()[2]}
    for name, row in sorted(all_calls.items()):
        a = row["answer"]
        out.append(
            {
                "id": name,
                "model": row["model"],
                "text": a["text"],
                "reason": a["reason"],
                "input": a["input_tokens"],
                "output": a["output_tokens"],
                "ms": a["ms"],
                "prompt": row["prompt"],
                "at": row["at"],
            }
        )
    return out


def overview():
    data = summary()
    add, rows, _ = extra()
    overview = rows_view()
    ensure(
        len(overview)
        == data["usage"]["all"]["generations"] + add["usage"]["generations"] + 1
        and {r["model"] for r in overview} == {cloud.MODEL},
        "Mixed or duplicated records",
    )
    return {
        **data,
        "followup": add,
        "recovery": [
            {
                "id": r["id"],
                "reason": r["reason"],
                "blind": r["blind"]["result"]["status"],
                "feedback": r["feedback"]["result"]["status"],
            }
            for r in rows
        ],
        "total": {
            "generations": len(overview),
            "input_tokens": sum(r["input"] for r in overview),
            "output_tokens": sum(r["output"] for r in overview),
            "ms": sum(r["ms"] for r in overview),
        },
    }
