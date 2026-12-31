"""The only network client for the new experiment: fixed official DeepSeek endpoint."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from pathlib import Path

from . import deepseek08 as ds
from .runtime import (
    canonical,
    checksum,
    ensure,
    file_digest,
    read,
    validate_answer,
    write,
)

MODEL = "deepseek-flash"
ROOT = Path(__file__).resolve().parents[1] / "deepseek"
PREVIOUS_SHA = "342e9842ef2a086538799f7a0d6e34e9305ad8a50474aa4c0a1810a3a86c804a"
DEMO_ID = "07-index-1"
MAX_CALLS = 245


def body(messages, limit):
    ensure(type(limit) is int and 1 <= limit <= 40, "Invalid token limit")
    ensure(
        type(messages) is list
        and 0 < len(messages) <= 2
        and len(canonical(messages).encode()) < 6000,
        "Unexpected prompt size",
    )
    ensure(
        all(
            set(m) == {"role", "content"}
            and m["role"] in ("system", "user")
            and type(m["content"]) is str
            for m in messages
        ),
        "Unexpected message shape",
    )
    return {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": limit,
    }


def generate(key, messages, limit):
    data = body(messages, limit)
    start = time.monotonic()
    when = datetime.now(UTC).isoformat()
    response = ds.send(key, data)
    latency = round((time.monotonic() - start) * 1000)
    choice = response["choices"][0]
    raw = choice["message"]["content"]
    if raw is None:
        raw = ""
    ensure(
        type(raw) is str
        and len(raw) < 1400
        and not re.search(r"sk-[a-zA-Z0-9_-]{15,}", raw),
        "Invalid output",
    )
    usage = response["usage"]
    a = {
        "text": raw.strip(),
        "reason": choice["finish_reason"],
        "ms": latency,
        "input_tokens": usage["prompt_tokens"],
        "output_tokens": usage["completion_tokens"],
    }
    rec = {
        "at": when,
        "model": response["model"],
        "http_status": 200,
        "prompt": checksum(messages),
        "body": checksum(data),
        "total_tokens": usage["total_tokens"],
        "answer": a,
    }
    validate(rec, messages, limit)
    return rec


def validate(r, messages, limit):
    ensure(
        type(r) is dict
        and set(r)
        == {"at", "model", "http_status", "prompt", "body", "total_tokens", "answer"},
        "Unexpected provider fields",
    )
    ensure(
        r["http_status"] == 200
        and r["model"] == MODEL
        and r["prompt"] == checksum(messages)
        and r["body"] == checksum(body(messages, limit)),
        "Model, endpoint or prompt drift",
    )
    ensure(
        datetime.fromisoformat(r["at"]).tzinfo is not None, "Missing timestamp offset"
    )
    a = r["answer"]
    validate_answer(a, limit)
    ensure(
        a["text"] == a["text"].strip()
        and not re.search(r"sk-[a-zA-Z0-9_-]{15,}", a["text"]),
        "Unacceptable text",
    )
    ensure(
        type(r["total_tokens"]) is int
        and r["total_tokens"] == a["input_tokens"] + a["output_tokens"],
        "Usage mismatch",
    )


def demo():
    ensure(file_digest(ds.PUBLISHED) == PREVIOUS_SHA, "Original demonstration changed")
    row = read(ds.PUBLISHED)["record"]
    r = {
        "at": row["at"],
        "model": row["reported"],
        "http_status": row["http_status"],
        "prompt": row["prompt"],
        "body": row["request_sha256"],
        "total_tokens": row["total_tokens"],
        "answer": row["answer"],
    }
    validate(r, ds.payload(MODEL)["messages"], ds.CAP)
    return r


class Bank:
    """Cache by planned trial ID, NOT by text. Identical prompts get independent HTTP calls."""

    def __init__(self, folder, key=None, reuse=False):
        self.path = Path(folder) / "calls"
        self.key = key
        self.reuse = reuse
        self.seen = {}
        self.new = 0
        self.existing = 0

    def ask(self, job, messages, limit):
        ensure(
            re.fullmatch(r"[0-9a-z_-]{3,70}", job) and job not in self.seen,
            "Repeated job",
        )
        ensure(len(self.seen) < MAX_CALLS, "Study request budget exceeded")
        name = self.path / (job + ".json")
        if name.exists():
            row = read(name)
            self.existing += 1
        elif self.key is not None:
            if self.reuse and job == DEMO_ID:
                row = demo()
            else:
                row = generate(self.key, messages, limit)
                self.new += 1
            validate(row, messages, limit)
            write(name, row)
            row = read(name)
        else:
            raise ValueError("Missing recorded trial: " + job)
        validate(row, messages, limit)
        if self.reuse and job == DEMO_ID:
            ensure(canonical(row) == canonical(demo()), "Expected an exact reuse")
        self.seen[job] = row
        if self.key is not None and (len(self.seen) % 10 == 0 or job.startswith("08-")):
            print(
                "checked",
                len(self.seen),
                "new",
                self.new,
                "last",
                job,
                "tokens",
                row["total_tokens"],
                flush=True,
            )
        return row["answer"]

    def totals(self):
        ensure(
            {p.stem for p in self.path.glob("*.json")} == set(self.seen),
            "Extra or missing records",
        )
        ids = list(self.seen)

        def stats(group):
            return {
                "generations": len(group),
                **{
                    k: sum(self.seen[name]["answer"][k] for name in group)
                    for k in ("input_tokens", "output_tokens", "ms")
                },
            }

        return {
            "all": stats(ids),
            "by_stage": {
                s: stats([name for name in ids if name.startswith(s + "-")])
                for s in ("02", "03", "04", "05", "06", "07", "08")
            },
            "reused_demo": self.reuse,
            "calls_sha256": checksum(self.seen),
        }
