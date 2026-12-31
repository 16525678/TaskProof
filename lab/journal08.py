"""Append-only SQLite event history, bounded transitions and independent JSON replay."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from . import compare08 as study
from . import openexp as exp
from . import rounds
from . import service08 as provider
from . import upstream as up
from .runtime import (
    MODELS,
    canonical,
    checksum,
    ensure,
    file_digest,
    read,
    validate_answer,
    validate_meta,
)

SCRIPTS = {
    "guided": ("math.floor(value * dpi / 71)", "math.ceil(value * dpi / 72)"),
    "near": ("math.ceil(value * dpi / 73)",),
}
MODES = (*SCRIPTS, "archive", "live", *provider.MODES)
FORMAT = "TaskProof/studio-1"
HERE = Path(__file__).resolve().parents[1]
ID = r"[a-f0-9]{32}"


class Conflict(ValueError):
    pass


class Missing(ValueError):
    pass


def validate_config(c):
    ensure(
        type(c) is dict and set(c) == {"mode", "arm", "task", "first", "policy"},
        "Invalid session fields",
    )
    ensure(c["mode"] in MODES and c["task"] in exp.ORDER, "Unknown source or task")
    ensure(c["policy"] in rounds.POLICIES, "Unknown strategy")
    if c["mode"] in provider.MODES:
        provider.validate_config(c)
        return
    rounds.seeds(c["first"])
    if c["mode"] in SCRIPTS:
        ensure(
            c["task"] == "pixels"
            and c["arm"] == "script"
            and c["first"] == 17
            and c["policy"] == "feedback",
            "Teaching scenario is fixed",
        )
    else:
        ensure(c["arm"] in MODELS, "Unknown model")


def start(config):
    validate_config(config)
    key = config["task"]
    s = up.SPECS[key]
    return {
        "config": config,
        "title": s["label"],
        "goal": s["goal"],
        "before": up.before(key),
        "source_code": up.program(key, s["broken"]),
        "broken": s["broken"],
        "steps": [],
        "status": "ready",
    }


def request(state):
    c = state["config"]
    return {
        "arm": c["arm"],
        **rounds.envelope(c["task"], c["first"], state["steps"], c["policy"]),
    }


def script(state):
    c = state["config"]
    text = SCRIPTS[c["mode"]][len(state["steps"])]
    return {
        "answer": {"text": text},
        "meta": None,
        "prompt": request(state)["prompt"],
        "source": "script",
    }


def archive(state, folder=study.ROOT):
    c = state["config"]
    req = request(state)
    fn = folder / "traces.json"
    from .release08 import load_summary

    summary = load_summary(8, folder)
    ensure(file_digest(fn) == summary["sha256"]["traces.json"], "Trace file changed")
    row = next(
        (
            row
            for row in read(fn)
            if row["arm"] == c["arm"]
            and row["task"] == c["task"]
            and row["first"] == c["first"]
        ),
        None,
    )
    ensure(row is not None, "Unknown archive")
    steps = row[c["policy"]]["steps"]
    index = len(state["steps"])
    ensure(index < len(steps), "Archive ended")
    for prev, orig in zip(state["steps"], steps):
        ensure(
            canonical(prev["answer"]) == canonical(orig["answer"])
            and canonical(prev["result"]) == canonical(orig["result"]),
            "Archive history differs",
        )
    saved = steps[index]
    ensure(
        req["prompt"] == saved["prompt"] and req["seed"] == saved["seed"],
        "Archive prompt mismatch",
    )
    meta_file = c["arm"] + ".json"
    ensure(
        file_digest(folder / meta_file) == summary["sha256"][meta_file],
        "Model metadata file changed",
    )
    meta = read(folder / meta_file)["meta"]
    return {
        "answer": saved["answer"],
        "meta": meta,
        "prompt": saved["prompt"],
        "source": "archive:" + saved["source"],
    }


def live(state):
    req = request(state)
    env = os.environ.copy()
    # Isolate the model runtime from the temporary Web dependencies.
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", "lab.worker08"],
        input=canonical(req).encode("utf8"),
        env=env,
        cwd=HERE,
        capture_output=True,
        timeout=240,
        check=False,
    )
    if proc.returncode or len(proc.stdout) > 8192:
        raise RuntimeError("The pinned local model did not complete a generation.")
    return json.loads(proc.stdout)


def draft(state, record):
    c = state["config"]
    ensure(state["status"] in ("ready", "needs_retry"), "Not ready")
    ensure(
        type(record) is dict and set(record) == {"answer", "meta", "source", "prompt"},
        "Unrecognized record",
    )
    if c["mode"] in provider.MODES:
        return provider.draft(state, record)
    ensure(request(state)["prompt"] == record["prompt"], "Wrong prompt")
    if c["mode"] in SCRIPTS:
        ensure(canonical(record) == canonical(script(state)), "Wrong teaching script")
    else:
        validate_answer(record["answer"], exp.LIMIT)
        validate_meta(record["meta"], c["arm"])
        if c["mode"] == "archive":
            ensure(canonical(record) == canonical(archive(state)), "Wrong archive")
        else:
            ensure(record["source"] == "live", "Wrong origin")
    turn = rounds.propose(
        c["task"],
        c["first"],
        state["steps"],
        c["policy"],
        record["answer"],
        record["source"],
    )
    turn["meta"] = record["meta"]
    steps = state["steps"] + [turn]
    return {**state, "steps": steps, "status": rounds.status(steps)}


def resolve(state, data, verify=up.verify):
    ensure(
        type(data) is dict
        and set(data) == {"approve", "patch_sha256"}
        and type(data["approve"]) is bool,
        "Invalid approval",
    )
    ensure(state["status"] == "awaiting_approval", "No open proposal")
    current = state["steps"][-1]
    if current["proposal"]["patch_sha256"] != data["patch_sha256"]:
        raise Conflict("Stale patch")
    done = rounds.decide(current, "approve" if data["approve"] else "reject", verify)
    steps = state["steps"][:-1] + [done]
    return {**state, "steps": steps, "status": rounds.status(steps)}


def event(job, kind, payload, state, previous=None, when=None):
    body = {
        "job": job,
        "kind": kind,
        "payload": payload,
        "state": state,
        "rev": 1 if not previous else previous["rev"] + 1,
        "prior": None if not previous else previous["sha256"],
        "at": when if when else datetime.now(UTC).isoformat(),
    }
    return {**body, "sha256": checksum(body)}


def public(e):
    return {
        **e["state"],
        "id": e["job"],
        "rev": e["rev"],
        "head": e["sha256"],
        "updated": e["at"],
    }


def valid_id(job):
    ensure(type(job) is str and re.fullmatch(ID, job), "Invalid id")


def verify_bundle(bundle):
    ensure(
        set(bundle) == {"format", "events", "head"} and bundle["format"] == FORMAT,
        "Wrong format",
    )
    events = bundle["events"]
    ensure(type(events) is list and 1 <= len(events) <= 7, "Bad event count")
    job = events[0]["job"]
    valid_id(job)
    prev = None
    for e in events:
        kind = e["kind"]
        data = e["payload"]
        if prev is None:
            ensure(kind == "start", "No start event")
            state = start(data)
        elif kind == "draft":
            state = draft(prev["state"], data)
        elif kind == "decision":
            state = resolve(prev["state"], data)
        else:
            raise ValueError("Unknown event")
        ensure(datetime.fromisoformat(e["at"]).tzinfo is not None, "Timezone missing")
        expect = event(job, kind, data, state, prev, e["at"])
        ensure(canonical(e) == canonical(expect), "Unreproducible event")
        prev = e
    ensure(bundle["head"] == prev["sha256"], "Head mismatch")
    return public(prev)


class Journal:
    def __init__(self, root):
        self.db = Path(root) / "studio08.sqlite3"

    @contextlib.contextmanager
    def open(self):
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.db, timeout=5)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS turns(job TEXT NOT NULL, rev INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(job,rev))"
            )
            yield db

    def history(self, job):
        valid_id(job)
        with self.open() as db:
            events = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM turns WHERE job=? ORDER BY rev", (job,)
                )
            ]
        if not events:
            raise Missing("No such task")
        prior = None
        for i, e in enumerate(events, 1):
            ensure(
                e["job"] == job
                and e["rev"] == i
                and e["prior"] == prior
                and e["sha256"]
                == checksum({k: v for k, v in e.items() if k != "sha256"}),
                "Broken journal",
            )
            prior = e["sha256"]
        return {"format": FORMAT, "events": events, "head": prior}

    def head(self, job, rev=None):
        e = self.history(job)["events"][-1]
        if rev is not None and (type(rev) is not int or rev != e["rev"]):
            raise Conflict("Stale revision")
        return e

    def recent(self):
        with self.open() as db:
            names = db.execute(
                "SELECT job FROM turns GROUP BY job ORDER BY max(rowid) DESC LIMIT 30"
            ).fetchall()
        rows = []
        for (name,) in names:
            obj = public(self.head(name))
            rows.append(
                {
                    k: obj[k]
                    for k in ("id", "rev", "config", "updated", "title", "status")
                }
            )
        return rows

    def append(self, e):
        valid_id(e["job"])
        with self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                "SELECT data FROM turns WHERE job=? ORDER BY rev DESC LIMIT 1",
                (e["job"],),
            ).fetchone()
            last = json.loads(cur[0]) if cur else None
            if (last["sha256"] if last else None) != e["prior"] or (
                last["rev"] if last else 0
            ) != e["rev"] - 1:
                raise Conflict("Concurrent action already recorded")
            db.execute(
                "INSERT INTO turns(job,rev,data) VALUES(?,?,?)",
                (e["job"], e["rev"], canonical(e)),
            )
        return public(e)

    def create(self, config):
        return self.append(event(uuid.uuid4().hex, "start", config, start(config)))

    def advance(self, job, rev, remote=None):
        old = self.head(job, rev)
        s = old["state"]
        if s["status"] not in ("ready", "needs_retry"):
            raise Conflict("Not ready")
        mode = s["config"]["mode"]
        if mode == "recorded":
            data = provider.archived(s)
        elif mode == "online":
            if remote is None:
                raise Conflict("Online inference disabled")
            # Before forwarding feedback, reconstruct prior approved local checks.
            verified = verify_bundle(self.history(job))
            if verified["head"] != old["sha256"]:
                raise Conflict("Concurrent update")
            data = remote.generate(s)
        else:
            data = (
                script if mode in SCRIPTS else archive if mode == "archive" else live
            )(s)
        return self.append(event(job, "draft", data, draft(s, data), old))

    def decide(self, job, rev, data):
        old = self.head(job, rev)
        if old["state"]["status"] != "awaiting_approval":
            raise Conflict("Pending approval required")
        return self.append(
            event(job, "decision", data, resolve(old["state"], data), old)
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    a = p.parse_args()
    try:
        state = verify_bundle(read(a.file))
        print(
            "Verified",
            state["id"],
            "r" + str(state["rev"]),
            state["config"]["mode"],
            state["status"],
            state["head"],
        )
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        p.exit(1, "Invalid evidence: " + str(exc) + "\n")
