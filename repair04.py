"""TaskProof 1.0: review one generated, bounded integer comparison (v0.4 queue).

This is a restricted program family, not a sandbox for general Python. Never
run model text directly. Derive the only executable source from a validated
comparison tree and trusted template, then run that file in a fresh process.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import keyword
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from cases03 import source
from lab import guard10
from lab.guard10 import TASKS

ROOT = Path(__file__).resolve().parent / "runs04"
_OPS = {
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.Eq: "==",
    ast.NotEq: "!=",
}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
# Bound each child, including interpreter startup under Windows process contention.
# No automatic retries: a timeout still rolls back the current decision.
_TIMEOUT = 12 if os.name == "nt" else 5
_RUNNER = """import json, sys
from target import {fn} as subject
suite = json.load(sys.stdin)
actual = [subject(n) for n, _ in suite]
print(json.dumps(actual))
sys.exit(int(any(a != row[1] for a, row in zip(actual, suite))))
"""


class ConflictError(ValueError):
    """A job already exists or changed since the review was opened."""


class MissingError(ValueError):
    """No matching job."""


def _integer(n):
    return type(n) is int and 0 <= n <= 999999


def normalize(expression: str) -> str:
    """Accept n <op> k, k <op> n, or k <op> n <op> k, nothing else."""
    if type(expression) is not str or not re.fullmatch(
        r"[ n0-9<>=!]{1,64}", expression
    ):
        raise ValueError("条件只能包含 n、十进制整数、比较符和空格，长度不超过 64。")
    try:
        node = ast.parse(expression.strip(), mode="eval").body
    except (SyntaxError, ValueError) as exc:
        raise ValueError("比较条件语法无效。") from exc
    if not isinstance(node, ast.Compare) or len(node.ops) not in (1, 2):
        raise ValueError("仅接受一个比较或以 n 为中项的连比。")
    terms = []
    for item in [node.left, *node.comparators]:
        if isinstance(item, ast.Name) and item.id == "n":
            terms.append("n")
        elif isinstance(item, ast.Constant) and _integer(item.value):
            terms.append(str(item.value))
        else:
            raise ValueError("比较项必须为 n 或 0 到 999999 的整数。")
    if terms.count("n") != 1 or (len(terms) == 3 and terms[1] != "n"):
        raise ValueError("必须恰有一个 n，连比时 n 必须居中。")
    pieces = [terms[0]]
    for op, right in zip(node.ops, terms[1:]):
        if type(op) not in _OPS:
            raise ValueError("暂不支持这个比较符。")
        pieces.extend((_OPS[type(op)], right))
    return " ".join(pieces)


def _render(task, expr):
    fn, yes, no = task["fn"], task["yes"], task["no"]
    if (
        not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", fn)
        or keyword.iskeyword(fn)
        or not _integer(yes)
        or not _integer(no)
    ):
        raise ValueError("题目模板无效。")
    cond = normalize(expr)
    expected = f"def {fn}(n: int) -> int:\n    return {yes} if {cond} else {no}\n"
    if source(task, cond) != expected:
        raise ValueError("题目模板与受限语法不一致。")
    return expected


def _condition(task, code):
    if type(code) is not str or len(code) > 256:
        raise ValueError("源码长度或类型无效。")
    expr = code.partition(" if ")[2].partition(" else ")[0]
    if _render(task, expr) != code:
        raise ValueError("源码超出固定函数模板。")
    return expr


def _diff(a, b):
    return "".join(
        difflib.unified_diff(
            a.splitlines(keepends=True),
            b.splitlines(keepends=True),
            fromfile="a/target.py",
            tofile="b/target.py",
        )
    )


def apply_patch(task, original: str, patch: str) -> str:
    """Strict parser for the single-hunk, one-line changes this tool emits."""
    _condition(task, original)
    if type(patch) is not str or len(patch) > 1024:
        raise ValueError("补丁类型或长度无效。")
    if not patch:
        return original
    lines = patch.splitlines(keepends=True)
    header, old = original.splitlines(keepends=True)
    if (
        len(lines) != 6
        or lines[:3] != ["--- a/target.py\n", "+++ b/target.py\n", "@@ -1,2 +1,2 @@\n"]
        or lines[3] != " " + header
        or lines[4] != "-" + old
        or not lines[5].startswith("+")
    ):
        raise ValueError("补丁的文件、变更范围或原文不匹配。")
    candidate = header + lines[5][1:]
    _condition(task, candidate)
    if _diff(original, candidate) != patch:
        raise ValueError("补丁非规范，拒绝应用。")
    return candidate


def _run(task, code, suite):
    """The child imports only the closed, reconstructed two-line module."""
    clean = _render(task, _condition(task, code))
    if not 1 <= len(suite) <= 128 or not all(
        type(n) is int and 0 <= n <= 1_000_001 and _integer(y) for n, y in suite
    ):
        raise ValueError("测试数据无效。")
    env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    with tempfile.TemporaryDirectory(prefix="tp04-") as sandbox:
        base = Path(sandbox)
        (base / "target.py").write_text(clean, encoding="ascii", newline="\n")
        # -I removes cwd; only add our own fresh directory for importing target.
        runner = "import sys\nsys.path.insert(0, '.')\n" + _RUNNER.format(fn=task["fn"])
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", "-c", runner],
                cwd=sandbox,
                env=env,
                input=json.dumps(suite),
                capture_output=True,
                encoding="utf-8",
                timeout=_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("独立测试进程超时，未写入审批结果。") from exc
    if result.returncode not in (0, 1) or result.stderr or len(result.stdout) > 2048:
        raise ValueError("独立测试进程异常。")
    values = json.loads(result.stdout)
    if (
        type(values) is not list
        or len(values) != len(suite)
        or not all(_integer(v) and v in (task["yes"], task["no"]) for v in values)
    ):
        raise ValueError("独立测试输出无效。")
    rows = [
        {"input": n, "expected": y, "actual": v, "ok": y == v}
        for (n, y), v in zip(suite, values)
    ]
    passed = sum(r["ok"] for r in rows)
    failed = len(rows) - passed
    if result.returncode != int(bool(failed)):
        raise ValueError("验收结果与进程退出码不一致。")
    return {
        "passed": passed,
        "failed": failed,
        "exit_code": result.returncode,
        "cases": rows,
    }


def _task(task_id, case):
    if type(task_id) is not str or task_id not in TASKS:
        raise ValueError("未知业务题。")
    task = TASKS[task_id]
    if type(case) is not str or case not in task["sources"]:
        raise ValueError("未知代码版本。")
    return task


def _check_id(job):
    if type(job) is not str or not _ID.fullmatch(job):
        raise ValueError(
            "ID 必须以字母或数字开头，限 40 位字母、数字、下划线或连字符。"
        )


def _stamp():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _digest(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def _serialize(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@contextmanager
def _db(root, write=False):
    """One local reviewer queue; serialize approvals before running any candidate."""
    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(root / "reviews.sqlite3", timeout=15, isolation_level=None)
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reviews (job TEXT COLLATE NOCASE PRIMARY KEY, "
            "rev INTEGER NOT NULL, body TEXT NOT NULL, checksum TEXT NOT NULL)"
        )
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def _validate_artifacts(s):
    task = _task(s["task_id"], s["case"])
    old = _render(task, task["sources"][s["case"]])
    proposed = apply_patch(task, old, s["diff"])
    if (
        s["source"] != old
        or s["candidate"] != proposed
        or s["name"] != task["name"]
        or s["spec"] != task["spec"]
        or _condition(task, proposed) != s["expression"]
        or s["source_sha256"] != _digest(old)
        or s["candidate_sha256"] != _digest(proposed)
        or s["patch_sha256"] != _digest(s["diff"])
        or s["task_sha256"] != _digest(_serialize(task))
    ):
        raise ValueError("补丁、题目或源码摘要已变化。")
    if "contract" in s:
        _validate_contract(s, task)
    elif "gate" in s or "intake" in s or s.get("origin") == "deepseek:recorded":
        raise ValueError("验收记录缺少协议。")
    return task


def _validate_contract(s, task):
    """Verify new result fields, including the exact recording-to-patch binding."""
    if s["contract"] != guard10.CONTRACT:
        raise ValueError("未知验收协议。")
    intake = s.get("intake")
    if type(intake) is not dict or intake.get("kind") not in ("manual", "generated", "recorded", "literal"):
        raise ValueError("缺少条件来源。")
    raw = intake.get("raw")
    normalized = normalize(raw)
    kind = intake["kind"]
    source = None
    if kind == "recorded":
        identity = intake.get("source")
        if type(identity) is not dict:
            raise ValueError("缺少原始调用编号。")
        source = guard10.get_record(identity.get("record_id"))
        if (s["task_id"], s["case"], raw, s["origin"], source.reason) != (
                source.task, source.case, source.text, "deepseek:recorded", "stop"):
            raise ValueError("调用记录和提案不一致。")
    if ((s["origin"] == "deepseek:recorded") != (kind == "recorded")
            or (kind == "generated" and s["origin"] != guard10.MODEL)):
        raise ValueError("条件来源标识不一致。")
    generated = kind in ("recorded", "generated")
    value = normalized if kind == "literal" else guard10.effective(normalized, generated=generated)
    expected = guard10.intake(raw, normalized, value, source=source, generated=generated)
    if kind == "literal":
        expected["kind"] = "literal"
    if value != s["expression"] or _serialize(intake) != _serialize(expected):
        raise ValueError("输入或规范化结果已变化。")
    status = s["status"]
    # A checksum alone cannot show that a record is internally consistent.
    # Recompute all recorded test cases, not only their pass counts. New objects
    # are not serialized until they have an original test receipt.
    expect_rev = 2 if s["approved"] or status == "rejected" else 1
    if (type(s["approved"]) is not bool or type(s["rev"]) is not int
            or s["rev"] != expect_rev
            or (status in ("awaiting_approval", "rejected") and not s["diff"])):
        raise ValueError("修订号、补丁和审批状态不匹配。")
    before = guard10.suite_result(task, task["sources"][s["case"]], task["public"])
    after = guard10.suite_result(task, value, task["public"]) if s["approved"] else None
    current = after or before
    holdout = None
    if status in ("passed", "unchanged", "failed") and not current["failed"]:
        holdout = guard10.suite_result(task, value, task["hidden"])
    for label, required in (("before", before), ("after", after), ("holdout", holdout)):
        if label not in s or _serialize(s[label]) != _serialize(required):
            raise ValueError("测试明细与题目或条件不一致。")
    if status in ("passed", "unchanged", "failed"):
        report = guard10.plan(task, value)
        if _serialize(report) != _serialize(s.get("gate")):
            raise ValueError("边界验收证据不一致。")
        suite = s["after"] if s["approved"] else s["before"]
        reject = (not report["equivalent"] or not suite or suite["failed"]
                  or not s.get("holdout") or s["holdout"]["failed"])
        verdict = "failed" if reject else "passed" if s["approved"] else "unchanged"
        if (status != verdict or s["approved"] != bool(s["diff"])
                or (not s["approved"] and s["after"] is not None)):
            raise ValueError("验收状态与审批或测试不符。")
    elif (status not in ("awaiting_approval", "rejected") or s.get("gate") is not None
          or s["approved"] or s["after"] is not None or s["holdout"] is not None):
        raise ValueError("禁止在审批前或拒绝后记录候选结果。")


def _decode(row):
    if row is None:
        raise MissingError("任务不存在。")
    job, rev, body, digest = row
    if _digest(body) != digest:
        raise ValueError("审批记录校验失败。")
    s = json.loads(body)
    if s["id"] != job or s["rev"] != rev:
        raise ValueError("审批版本或任务名不匹配。")
    _validate_artifacts(s)
    return s


def _fetch(db, job):
    return _decode(
        db.execute(
            "SELECT job,rev,body,checksum FROM reviews WHERE job=?", (job,)
        ).fetchone()
    )


def load(root, job):
    _check_id(job)
    with _db(root) as db:
        return _fetch(db, job)


def list_jobs(root):
    with _db(root) as db:
        return [
            _decode(row)
            for row in db.execute(
                "SELECT job,rev,body,checksum FROM reviews ORDER BY rowid DESC"
            )
        ]


def _event(s, action, detail):
    s["events"].append(
        {"seq": len(s["events"]) + 1, "action": action, "detail": detail}
    )
    s["detail"] = detail


def _record_test(s, kind, task, program, suite):
    result = _run(task, program, suite)
    s[kind] = result
    label = {
        "before": "原件公开测试",
        "after": "候选公开复测",
        "holdout": "独立保留测试",
    }[kind]
    _event(s, kind, f"{label}：{result['passed']}/{len(suite)}。")


def _finish(s, task):
    current = s["after"] if s["approved"] else s["before"]
    code = s["candidate"] if s["approved"] else s["source"]
    # No hidden test or gate can run on a patch before approval. A no-op checks only its original.
    s["gate"] = guard10.execute(task, s["expression"], code, _run)
    if current["failed"]:
        s["status"] = "failed"
        _event(s, "fail", "公开测试未过，不交付。")
        return
    _record_test(s, "holdout", task, code, task["hidden"])
    if s["holdout"]["failed"]:
        s["status"] = "failed"
        _event(s, "fail", "公开测试通过，但保留测试失败，拒绝交付。")
        return
    if not s["gate"]["equivalent"]:
        s["status"] = "failed"
        w = s["gate"]["witness"]
        _event(s, "fail", f"公开和保留均通过，边界复核失败：n={w['n']}，"
                         f"预期 {w['expected']}，实际 {w['actual']}。拒绝交付。")
        return
    s["status"] = "passed" if s["approved"] else "unchanged"
    _event(
        s,
        "finish",
        "候选通过两组测试。" if s["approved"] else "原件通过两组测试，无需修改。",
    )


def from_record(root, job, record_id):
    """Load the original answer server-side. Clients supply neither code nor approval."""
    r = guard10.get_record(record_id)
    if r.reason != "stop":
        raise guard10.FormatError("回答未完整结束，请重新生成。")
    return create(root, job, r.task, r.case, r.text, "deepseek:recorded", _record=r)


def from_answer(root, job, task_id, case, answer):
    if (not isinstance(answer, dict) or answer.get("reason") != "stop"
            or answer.get("model") != guard10.MODEL):
        raise guard10.FormatError("仅接收完整的 DeepSeek 条件输出。")
    return create(root, job, task_id, case, answer.get("text"), guard10.MODEL,
                  _generated=True)


def create(root, job, task_id, case, expression, origin="manual", *,
           _record=None, _generated=False, _literal_replay=False):
    """Build a proposal; run only the original code before approval."""
    _check_id(job)
    if (
        type(origin) is not str
        or not 1 <= len(origin) <= 128
        or not origin.isprintable()
        or not origin.strip()
    ):
        raise ValueError("来源必须是 1 至 128 个可打印字符。")
    task = _task(task_id, case)
    if origin == "deepseek:recorded" and _record is None:
        raise guard10.FormatError("归档来源必须按编号载入。")
    raw = expression
    generated = _generated or _record is not None
    try:
        normalized = normalize(raw)
        expression = normalized if _literal_replay else guard10.effective(normalized, generated=generated)
    except ValueError as exc:
        if generated:
            raise guard10.FormatError("模型未给出完整合法的 n 比较条件；请重新生成，不自动补写变量。") from exc
        raise
    intake = guard10.intake(raw, normalized, expression, source=_record, generated=generated)
    if _literal_replay:
        intake["kind"] = "literal"
    old = _render(task, task["sources"][case])
    new = _render(task, expression)
    patch = _diff(old, new)
    with _db(root, write=True) as db:
        if db.execute("SELECT 1 FROM reviews WHERE job=?", (job,)).fetchone():
            raise ConflictError("任务已存在，请更换 ID。")
        now = _stamp()
        s = {
            "id": job,
            "task_id": task_id,
            "name": task["name"],
            "spec": task["spec"],
            "case": case,
            "expression": expression,
            "contract": guard10.CONTRACT,
            "intake": intake,
            "gate": None,
            "origin": origin,
            "source": old,
            "candidate": new,
            "diff": patch,
            "source_sha256": _digest(old),
            "candidate_sha256": _digest(new),
            "patch_sha256": _digest(patch),
            "task_sha256": _digest(_serialize(task)),
            "rev": 1,
            "approved": False,
            "status": "awaiting_approval",
            "before": None,
            "after": None,
            "holdout": None,
            "events": [],
            "created_at": now,
            "updated_at": now,
        }
        if apply_patch(task, old, patch) != new:
            raise ValueError("候选副本与补丁不一致。")
        _event(s, "create", "规范化条件并验证补丁。")
        _record_test(s, "before", task, old, task["public"])
        if patch:
            _event(s, "propose", "等待确认；未执行候选。")
        else:
            _event(s, "keep", "无实质修改，仅验收原件。")
            _finish(s, task)
        _validate_artifacts(s)
        body = _serialize(s)
        db.execute(
            "INSERT INTO reviews VALUES (?,?,?,?)", (job, 1, body, _digest(body))
        )
    return s


def decide(root, job, approve, expected_rev):
    """Compare-and-swap review. Failed execution rolls back to the prior state."""
    _check_id(job)
    if type(approve) is not bool or type(expected_rev) is not int or expected_rev < 1:
        raise ValueError("需提供布尔审批结果和正整数修订号。")
    with _db(root, write=True) as db:
        s = _fetch(db, job)
        if (
            s["rev"] != expected_rev
            or s["status"] != "awaiting_approval"
            or not s["diff"]
        ):
            raise ConflictError("任务已更新或无需审批，请刷新。")
        # Pending jobs created before v1 retain the precise proposal approved by the reviewer.
        if "contract" not in s:
            old_value = s["expression"]
            info = guard10.intake(old_value, old_value, old_value)
            info["kind"] = "literal"
            s.update(contract=guard10.CONTRACT, intake=info, gate=None)
        if approve:
            task = _validate_artifacts(s)
            s["approved"] = True
            _event(s, "approve", "已确认当前修订，仅运行候选副本。")
            _record_test(s, "after", task, s["candidate"], task["public"])
            _finish(s, task)
        else:
            s["status"] = "rejected"
            _event(s, "reject", "提案已拒绝，未执行候选。")
        s["rev"] += 1
        s["updated_at"] = _stamp()
        _validate_artifacts(s)
        body = _serialize(s)
        cursor = db.execute(
            "UPDATE reviews SET rev=?,body=?,checksum=? WHERE job=? AND rev=?",
            (s["rev"], body, _digest(body), job, expected_rev),
        )
        if cursor.rowcount != 1:
            raise ConflictError("审批修订冲突。")
    return s


def main(argv=None):
    p = argparse.ArgumentParser(description="TaskProof · 受限条件生成与独立验收")
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--json", action="store_true")
    subs = p.add_subparsers(dest="action", required=True)
    subs.add_parser("list")
    saved = subs.add_parser("record", help="从已校验的 DeepSeek 记录创建提案，不会自动批准")
    saved.add_argument("job")
    saved.add_argument("--record-id", required=True)
    for cmd in ("propose", "show", "approve", "reject"):
        parser = subs.add_parser(cmd)
        parser.add_argument("job")
        if cmd == "propose":
            parser.add_argument("--task", choices=tuple(TASKS), required=True)
            parser.add_argument(
                "--case", choices=("bug", "clean", "cap"), required=True
            )
            parser.add_argument("--expr", required=True)
        elif cmd == "show":
            parser.add_argument("--patch", action="store_true")
        else:
            parser.add_argument("--rev", type=int, required=True)
    args = p.parse_args(argv)
    try:
        if args.action == "list":
            result = list_jobs(args.root)
        elif args.action == "record":
            result = from_record(args.root, args.job, args.record_id)
        elif args.action == "propose":
            result = create(args.root, args.job, args.task, args.case, args.expr)
        elif args.action == "show":
            result = load(args.root, args.job)
        else:
            result = decide(args.root, args.job, args.action == "approve", args.rev)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"任务未完成：{exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.action == "show" and args.patch:
        sys.stdout.buffer.write(result["diff"].encode("utf-8"))
    else:
        for s in result if args.action == "list" else [result]:
            print(
                f"id={s['id']} task={s['task_id']} case={s['case']} status={s['status']} rev={s['rev']}"
            )
            if args.action != "list":
                if s.get("intake"):
                    t = s["intake"]
                    ref = (t["source"] or {}).get("record_id", t["kind"])
                    print(f"intake: {ref} raw={t['raw']!r} effective={t['effective']!r} domain=n>=0")
                if s["diff"]:
                    print(s["diff"], end="")
                for key in ("before", "after", "holdout"):
                    t = s[key]
                    if t:
                        print(
                            f"{key}: passed={t['passed']} failed={t['failed']} exit_code={t['exit_code']}"
                        )
                        for row in t["cases"]:
                            if not row["ok"]:
                                print(
                                    f"  n={row['input']}: expected={row['expected']} actual={row['actual']}"
                                )
                if s.get("gate"):
                    check = s["gate"]
                    print(f"gate: quartet={check['four_passed']}/4 checked={check['checked']} "
                          f"equivalent={check['equivalent']} first={check['witness']}")
                print(s["detail"])
    return int(args.action in ("propose", "record", "approve") and result["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
