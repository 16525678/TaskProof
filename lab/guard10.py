"""Production checks for TaskProof 1.0's nonnegative-integer condition templates.

A model is never used as a judge. All comparisons here operate on data, not code.
The independent child process in repair04 executes the approved template.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import operator
import re
from types import MappingProxyType

import cases03
from . import factorial
from .fourpoint09 import select_points
from .runtime import ensure

CONTRACT = "tp.nonnegative/v1"
MODEL = "deepseek-flash"
MAX_CONSTANT = 999_999
FAR = MAX_CONSTANT + 1
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}
REVERSE = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
ONE = r"(?:0|[1-9][0-9]{0,5})"
REL = r"(?:<=|>=|<|>|==|!=)"
FORM = re.compile(rf"(?:n {REL} {ONE}|{ONE} {REL} n(?: {REL} {ONE})?)")
# Keep the six frozen research cases byte-for-byte unchanged. Add the other eight
# in the production catalogue rather than mutating the old research protocol.
NAMES = {"parcel": "包裹附加费", "seat": "会议室安排", "lending": "借阅期限",
         "quality": "抽检判定", "kilowatt": "用电档位", "bundle": "图书配送",
         "pixel": "图像宽度", "queue": "排队通道"}


def _task(case):
    key, spec, op, threshold, yes, no = case
    def suite(hidden):
        return [(n, factorial.fee(case, op, threshold, n))
                for n in factorial.probes(case, hidden)]
    cap = (f"{threshold} {REVERSE[op]} n <= {threshold*3}" if op.startswith(">")
           else f"1 <= n {op} {threshold}")
    return {"name": NAMES[key], "spec": spec, "fn": "check_" + key,
            "yes": yes, "no": no, "public": suite(False), "hidden": suite(True),
            "sources": {"bug": factorial.original(case), "clean": f"n {op} {threshold}", "cap": cap}}


TASKS = {**cases03.TASKS, **{c[0]: _task(c) for c in factorial.CASES}}


class FormatError(ValueError):
    """No executable condition was obtained. Never silently add missing terms."""


def effective(normalized, *, generated=False):
    """Erase only provably redundant guards; no reference or hidden examples used."""
    if not isinstance(normalized, str) or not FORM.fullmatch(normalized):
        raise FormatError("条件不属于支持的整数比较语法。")
    parts = normalized.split()
    if len(parts) == 3:
        if generated and parts[0] != "n":
            return f"n {REVERSE[parts[1]]} {parts[0]}"
        return normalized
    a, left, _, right, b = parts
    if left in (">", ">=") and right in (">", ">="):
        a, left, right, b = b, REVERSE[right], REVERSE[left], a
    if left not in ("<", "<=") or right not in ("<", "<="):
        if generated:
            raise FormatError("模型连比必须是同向的整数区间。")
        return normalized  # Existing manual syntax; all its cut points are checked.
    if a == "0" and left == "<=":
        return f"n {right} {b}"
    return f"{a} {left} n {right} {b}" if generated else normalized


def _pred(expression):
    ensure(type(expression) is str and FORM.fullmatch(expression), "Unexpected comparison")
    tokens = expression.split(" ")
    operands = [None if word == "n" else int(word) for word in tokens[::2]]
    operations = [OPS[word] for word in tokens[1::2]]
    def observe(x):
        values = [x if v is None else v for v in operands]
        return all(op(values[i], values[i+1]) for i, op in enumerate(operations))
    return observe, [x for x in operands if x is not None]


def plan(task, expression):
    """Derive the public transition, then partition every candidate constant.

    Each comparison is constant between consecutive sorted cuts in {0,k,k+1}.
    The first unequal region begins at its left endpoint. This also handles legacy
    manual comparisons with != and two bounds, for which four probes alone are
    NOT complete. Nothing here consumes the holdout table.
    """
    yes, no = task["yes"], task["no"]
    ensure(yes != no, "Indistinguishable branches")
    public = task["public"]
    ensure(all(type(x) is int and type(y) is int and y in (yes, no) for x, y in public),
           "Invalid public labels")
    q = select_points([(x, y == yes) for x, y in public], FAR)
    _, before, pivot, _ = q
    reference, ref_constants = _pred(task["sources"]["clean"])
    ensure(len(ref_constants) == 1 and task["sources"]["clean"].split()[1] in ("<", "<=", ">", ">="),
           "Missing single threshold contract")
    ensure(all(reference(n) == y for n, y in q.items())
           and all(reference(n) == (y == yes) for n, y in public),
           "Public labels disagree with the contract")
    candidate, constants = _pred(expression)
    tests = sorted(set(q) | {v for k in constants for v in (k, k+1)})
    rows = []
    for n in tests:
        # Reference values are determined by the labelled transition, never the proposal.
        expected = yes if q[0 if n < pivot else pivot] else no
        actual = yes if candidate(n) else no
        rows.append(dict(input=n, expected=expected, actual=actual, ok=actual == expected))
    failed = [r for r in rows if not r["ok"]]
    witness = None
    if failed:
        first = failed[0]
        witness = dict(n=first["input"], expected=first["expected"], actual=first["actual"])
    quartet = [r for r in rows if r["input"] in q]
    return dict(contract=CONTRACT, pivot=pivot, probes=list(q),
                four_passed=sum(x["ok"] for x in quartet), checked=len(rows),
                passed=len(rows)-len(failed), failed=len(failed), cases=rows,
                witness=witness, equivalent=not failed)


def suite_result(task, expression, suite):
    """Recompute the complete expected receipt when opening an old review."""
    predicate, _ = _pred(expression)
    rows = []
    for n, expected in suite:
        actual = task["yes"] if predicate(n) else task["no"]
        rows.append(dict(input=n, expected=expected, actual=actual, ok=actual == expected))
    failed = sum(not row["ok"] for row in rows)
    return dict(passed=len(rows)-failed, failed=failed, exit_code=int(failed > 0), cases=rows)


def execute(task, expression, program, run):
    """Cross-check every arithmetic prediction against the actual isolated program."""
    report = plan(task, expression)
    suite = [(r["input"], r["expected"]) for r in report["cases"]]
    actual = run(task, program, suite)
    ensure(actual["cases"] == report["cases"] and actual["passed"] == report["passed"]
           and actual["failed"] == report["failed"]
           and actual["exit_code"] == int(not report["equivalent"]),
           "边界验证与独立进程不一致，未提交结果。")
    return report


@dataclass(frozen=True)
class Source:
    job: str
    task: str
    case: str
    text: str
    reason: str
    prompt: str
    parent: str | None

    def brief(self):
        return {"record_id": self.job, "task_id": self.task, "case": self.case,
                "text": self.text, "parent": self.parent, "model": MODEL}

    def proof(self):
        return {"record_id": self.job, "model": MODEL, "prompt_sha256": self.prompt,
                "parent": self.parent, "reason": self.reason}


@lru_cache(maxsize=1)
def archive():
    """Only genuinely recorded free-form conditions, joined by exact pinned IDs."""
    from .service08 import rows_view
    initial, later = {}, []
    records = rows_view()  # validates the manifests and full call banks
    ensure(len(records) == len({r["id"] for r in records}) == 226, "Archive mismatch")
    for r in records:
        key = r["id"]
        ensure(r["model"] == MODEL, "Unexpected provider")
        if key.startswith("08-"):
            if re.fullmatch(r"08-(blind|feedback)-0[456]-.+", key):
                later.append(r)
            continue
        if not key.startswith(("04-", "05-", "06-")):
            continue
        parts = key.split("-")
        if parts[0] == "04":
            task, case = parts[2], "bug"
        elif parts[0] == "05":
            task, case = parts[1], parts[2]
        else:
            task, case = parts[1], "bug"
        ensure(task in TASKS and case in TASKS[task]["sources"], "Invalid archive association")
        initial[key] = Source(key, task, case, r["text"], r["reason"], r["prompt"], None)
    ensure(len(initial) == 110 and len(later) == 10, "Incomplete condition archive")
    for r in later:
        key = r["id"]
        parent = initial[key.split("-", 2)[2]]
        initial[key] = Source(key, parent.task, parent.case, r["text"], r["reason"],
                              r["prompt"], parent.job)
    return MappingProxyType(initial)


def get_record(job):
    if not isinstance(job, str) or job not in archive():
        raise FormatError("只能选择已核验的 DeepSeek 条件记录。")
    return archive()[job]


def intake(text, normalized, expression, *, source=None, generated=False):
    raw_hash = hashlib.sha256(text.encode("utf8")).hexdigest()
    return {"raw": text, "raw_sha256": raw_hash, "normalized": normalized,
            "effective": expression, "changed": normalized != expression,
            "domain": "n >= 0", "kind": "recorded" if source else "generated" if generated else "manual",
            "source": source.proof() if source else None}
