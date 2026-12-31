"""TaskProof: verify bounded changes with public and withheld cases."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

RELEASE_VERSION = "1.0.0"
VERSION = "0.2.0"  # stable v0.2 shipping-run storage schema

import fixture
import model_adapter

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"


def patch_text(case="bug", candidate="clean"):
    return "".join(
        difflib.unified_diff(
            fixture.SOURCES[case].splitlines(True),
            fixture.SOURCES[candidate].splitlines(True),
            fromfile="a/shipping.py",
            tofile="b/shipping.py",
        )
    )


def validate_id(job):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", job):
        raise ValueError(
            "任务名需以字母或数字开头，限 40 个字母、数字、下划线或连字符。"
        )
    return job


class Store:
    """Single-machine DB; compare-and-swap checkpoints, no lock held during inference."""

    def __init__(self, root=RUNS):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "tasks.sqlite3", timeout=5)
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS jobs "
                "(name TEXT PRIMARY KEY COLLATE NOCASE, rev INTEGER NOT NULL, state TEXT NOT NULL)"
            )

    def close(self):
        self.db.close()

    def load(self, job):
        row = self.db.execute(
            "SELECT state FROM jobs WHERE name=?", (validate_id(job),)
        ).fetchone()
        if not row:
            raise ValueError("没有此任务，请核对任务 ID。")
        s = json.loads(row[0])
        if s.get("version") != VERSION:
            raise ValueError("此任务不是 v0.2 存档，请用原版本读取。")
        return s

    def save(self, state, action, detail, status=None):
        old = state["rev"]
        new = dict(state, rev=old + 1, status=status or state["status"])
        new["events"] = state["events"] + [
            {"seq": old + 1, "action": action, "detail": detail}
        ]
        blob = json.dumps(new, ensure_ascii=False, separators=(",", ":"))
        with self.db:
            if not old:
                try:
                    self.db.execute(
                        "INSERT INTO jobs VALUES (?,?,?)", (state["id"], 1, blob)
                    )
                except sqlite3.IntegrityError:
                    raise ValueError(
                        "任务已存在。请换新 ID，或用 show / resume 读取已有任务。"
                    ) from None
            else:
                changed = self.db.execute(
                    "UPDATE jobs SET rev=?,state=? WHERE name=? AND rev=?",
                    (old + 1, blob, state["id"], old),
                ).rowcount
                if changed != 1:
                    raise ValueError("任务已在其他进程更新，拒绝覆盖。请重新读取。")
        state.update(new)
        return state

    def create(self, job, mode, case="bug"):
        if mode not in ("rules", "model", "local") or case not in fixture.SOURCES:
            raise ValueError("未知决策模式或用例。")
        s = {
            "id": validate_id(job),
            "mode": mode,
            "spec": fixture.SPEC,
            "rev": 0,
            "events": [],
            "inspected": False,
            "status": "running",
            "before": None,
            "after": None,
            "diff": "",
            "approved": False,
            "decisions": 0,
            "case": case,
            "holdout": None,
            "no_change": False,
            "candidate": None,
            "trace": [],
            "model_info": {},
            "version": VERSION,
        }
        return self.save(s, "create", "新建任务，源程序不变；保留用例只交给验收器。")


CANDIDATES = {"propose_boundary_fix": "clean", "propose_cap_fix": "cap"}


def observation(s):
    # Strict public view: no case label, baseline hash, evaluator output or run ID.
    old = s["before"]
    return {
        "spec": fixture.SPEC,
        "source": fixture.SOURCES[s["case"]] if s["inspected"] else None,
        "before": None
        if old is None
        else {"exit_code": old["exit_code"], "cases": [c.copy() for c in old["cases"]]},
        "history": [t["tool"] for t in s["trace"]],
    }


def options(s):
    actions = []
    if not s["inspected"]:
        actions.append("inspect_source")
    if not s["before"]:
        actions.append("run_tests")
    # Identical choices across all fixtures, regardless of pass count.
    if not actions:
        actions.extend(CANDIDATES)
    return actions + ["finish"]


def rule_policy(obs):
    if not obs["source"]:
        return "inspect_source"
    if not obs["before"]:
        return "run_tests"
    return "finish" if obs["before"]["exit_code"] == 0 else "propose_boundary_fix"


def baseline_ok(s):
    a = s.get("before")
    if not fixture.valid_run(a):
        return False
    return a["failed"] == int(s["case"] == "bug")


def proposal_ok(s):
    candidate = s.get("candidate")
    return (
        candidate in CANDIDATES.values()
        and s["case"] != candidate
        and baseline_ok(s)
        and s["inspected"]
        and not s["no_change"]
        and s["spec"] == fixture.SPEC
        and s["diff"] == patch_text(s["case"], candidate)
        and bool(s["trace"])
        and CANDIDATES.get(s["trace"][-1]["tool"]) == candidate
    )


def verified(s):
    """Independently require a full public and unseen pass, including unchanged jobs."""
    if (
        s.get("spec") != fixture.SPEC
        or not s["inspected"]
        or not baseline_ok(s)
        or not fixture.valid_run(s.get("holdout"), hidden=True)
        or s["holdout"]["exit_code"] != 0
    ):
        return False
    if s["no_change"]:
        return (
            not s["diff"]
            and s["candidate"] is None
            and s["after"] is None
            and not s["approved"]
            and s["before"]["exit_code"] == 0
            and bool(s["trace"])
            and s["trace"][-1]["tool"] == "finish"
        )
    return (
        s["approved"]
        and proposal_ok(s)
        and fixture.valid_run(s["after"])
        and s["after"]["exit_code"] == 0
    )


def scores(r):
    return f"{r['passed']}/{len(r['cases'])} 通过，退出码 {r['exit_code']}"


def verify_job(store, s):
    """Crash-resumable stages. No planner call is made once a choice is committed."""
    if s["approved"]:
        if not proposal_ok(s):
            return store.save(s, "fail", "提案、审批或基线不一致。", "failed")
        code = fixture.SOURCES[s["candidate"]]
        if s["after"] is None:
            s["after"] = fixture.check(code)
            if not fixture.valid_run(s["after"]):
                return store.save(s, "fail", "公开复测证据不完整。", "failed")
            store.save(s, "verify", "修复副本公开复测：" + scores(s["after"]))
        if not fixture.valid_run(s["after"]) or s["after"]["exit_code"]:
            return store.save(s, "fail", "公开复测没有通过。", "failed")
    elif s["no_change"] and baseline_ok(s) and s["before"]["exit_code"] == 0:
        code = fixture.SOURCES[s["case"]]
    else:
        return store.save(s, "fail", "缺少复测授权或公开测试仍有错误。", "failed")
    if s["holdout"] is None:
        s["holdout"] = fixture.check(code, hidden=True)
        if not fixture.valid_run(s["holdout"], hidden=True):
            return store.save(s, "fail", "保留测试证据不完整。", "failed")
        store.save(s, "holdout", "独立保留测试：" + scores(s["holdout"]))
    if not verified(s):
        return store.save(
            s, "fail", "保留测试未过或缺少有效证据，拒绝判定完成。", "failed"
        )
    if s["no_change"]:
        return store.save(s, "finish", "两组测试都通过，不改动原实现。", "unchanged")
    return store.save(s, "finish", "公开与保留测试全部通过，修复已验收。", "passed")


def apply_choice(store, s, action):
    if action == "inspect_source":
        s["inspected"] = True
        return store.save(s, action, "查看内置 shipping_fee 的实际实现。")
    if action == "run_tests":
        s["before"] = fixture.check(fixture.SOURCES[s["case"]])
        if not baseline_ok(s):
            return store.save(s, "fail", "基线与任务不匹配，停止执行。", "failed")
        return store.save(s, action, "原件公开测试：" + scores(s["before"]))
    if action in CANDIDATES:
        s["candidate"] = CANDIDATES[action]
        s["diff"] = patch_text(s["case"], s["candidate"])
        if not s["diff"]:
            return store.save(
                s, "fail", "提出的候选与原件相同。未做修改，不能记作修复。", "failed"
            )
        return store.save(
            s, action, "提议变更免邮条件，等待审批。", "awaiting_approval"
        )
    if not s["inspected"] or not baseline_ok(s) or s["before"]["exit_code"] != 0:
        return store.save(
            s, "fail", "决策器提前结束或仍有已知错误，拒绝宣告成功。", "failed"
        )
    s["no_change"] = True
    store.save(s, "no_change", "提议保留原实现。仍需独立保留测试。")
    return verify_job(store, s)


def proceed(store, state, choose=None, *, local=None):
    s = state
    if s["status"] != "running":
        return s
    if s["approved"] or s["no_change"]:
        return verify_job(store, s)
    # Inference is never required for approve, reject, show or completed resumes.
    owned = None
    if choose is None and s["mode"] == "local" and local is None:
        from local_model import LocalModel

        local = owned = LocalModel()
    try:
        info = {}
        if choose is None and s["mode"] == "local":
            info = local.info.copy()
        elif choose is None and s["mode"] == "model":
            info = {
                "engine": "Chat Completions",
                "name": model_adapter.environ.get("TASKPROOF_MODEL", ""),
                "sha256": "",
            }
        if s["model_info"] and s["model_info"] != info:
            raise ValueError("模型标识已变化，请恢复原配置或新建任务。")
        s["model_info"] = info
        while s["decisions"] < 3 and s["status"] == "running":
            obs = observation(s)
            allowed = options(s)
            usage = {}
            begin = time.perf_counter()
            if choose is not None:
                action = choose(obs, allowed.copy())
            elif s["mode"] == "rules":
                action = rule_policy(obs)
            elif s["mode"] == "local":
                action, usage = local.decide(obs, allowed.copy())
            else:
                action, usage = model_adapter.decide(obs, allowed.copy())
            if type(action) is not str or action not in allowed:
                return store.save(s, "fail", "拒绝当前状态以外的工具调用。", "failed")
            elapsed = round(1000 * (time.perf_counter() - begin))
            s["trace"].append(
                {
                    "tool": action,
                    "allowed": usage.get("presented", allowed),
                    "elapsed_ms": elapsed,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "raw_choice": usage.get("raw_choice"),
                    "input_digest": usage.get("input_digest"),
                    "observation": obs,
                }
            )
            s["decisions"] += 1
            apply_choice(store, s, action)
        if s["status"] == "running":
            return store.save(s, "fail", "已到达最大决策次数。", "failed")
        return s
    finally:
        if owned:
            owned.close()


def decide(store, s, approve, *, bench=False):
    if s["status"] != "awaiting_approval":
        raise ValueError("只有等待审批的任务可以被批准或拒绝。")
    if not approve:
        return store.save(s, "reject", "拒绝提案，未运行修复版本。", "rejected")
    if not proposal_ok(s):
        raise ValueError("提案与内置补丁不匹配，拒绝执行。")
    s["approved"] = True
    s["approval_type"] = "benchmark" if bench else "cli"
    store.save(
        s,
        "approve",
        "评测环境：仅放行内置候选副本。"
        if bench
        else "经 CLI 确认，仅执行内置修复副本。",
        "running",
    )
    return proceed(store, s)


def export(store, s):
    from proof_report import render

    folder = store.root / ("run-" + validate_id(s["id"])) / f"rev-{s['rev']:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "evidence.json": json.dumps(s, ensure_ascii=False, indent=2) + "\n",
        "report.html": render(s),
        "before.py.txt": fixture.SOURCES[s["case"]],
    }
    if s["diff"]:
        files["repair.patch"] = s["diff"]
    if s["after"] is not None:
        files["after.py.txt"] = fixture.SOURCES[s["candidate"]]
    for name, text in files.items():
        dest = folder / name
        tmp = folder / (name + "." + uuid.uuid4().hex + ".tmp")
        tmp.write_text(text, encoding="utf8", newline="")
        tmp.replace(dest)
    return folder / "report.html"


def main(argv=None):
    p = argparse.ArgumentParser(description="TaskProof · 受控运费边界修复与独立复测")
    p.add_argument(
        "--version", action="version", version="TaskProof " + RELEASE_VERSION
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("evidence", help="读取并复核已发布的实验结果，无需模型")
    for cmd in ("start", "resume", "approve", "reject", "show"):
        a = sub.add_parser(cmd)
        a.add_argument("job", type=validate_id)
        if cmd == "start":
            a.add_argument(
                "--mode", choices=("rules", "model", "local"), default="rules"
            )
            a.add_argument("--case", choices=tuple(fixture.SOURCES), default="bug")
    args = p.parse_args(argv)
    if args.cmd == "evidence":
        from lab.all08 import describe, study

        print("TaskProof", RELEASE_VERSION)
        from lab import recovery08, service08

        describe(study())
        recovery08.describe(recovery08.run())
        print("Including separate live browser check:", service08.overview()["total"])
        from lab import release10
        result = release10.verify()
        print("1.0: recorded conditions", result["first"], "paired recovery", result["paired"])
        print("No new API calls. Synthetic tests:", result["grid"], result["stress"])
        return 0
    db = Store()
    try:
        if args.cmd == "start":
            state = db.create(args.job, args.mode, args.case)
        else:
            state = db.load(args.job)
        if args.cmd in ("start", "resume"):
            state = proceed(db, state)
        elif args.cmd in ("approve", "reject"):
            state = decide(db, state, args.cmd == "approve")
        print(
            f"id={state['id']} mode={state['mode']} status={state['status']} revision={state['rev']}"
        )
        if state["trace"]:
            print("tools: " + " -> ".join(t["tool"] for t in state["trace"]))
        for key in ("before", "after", "holdout"):
            r = state[key]
            if r is not None:
                print(
                    f"{key}: passed={r['passed']} failed={r['failed']} exit_code={r['exit_code']}"
                )
                if r["stderr"]:
                    print(r["stderr"].strip())
        if state["status"] == "awaiting_approval":
            print(state["diff"])
            print("请检查补丁，再选择 approve 或 reject。")
        print(state["events"][-1]["detail"])
        print(export(db, state))
        return 1 if state["status"] == "failed" else 0
    finally:
        db.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(
            f"任务未完成：{exc}。可使用 show 查看状态，running 任务可用 resume 继续。",
            file=sys.stderr,
        )
        sys.exit(2)
