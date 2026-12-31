"""Run six fixed one-location mutations of verified openpyxl 3.1.5 snippets.

A model or reviewer can supply a typed replacement, never a file or a Python
program. Only a freshly rendered copy of a pinned function reaches the child.
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import difflib
import hashlib
import importlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from .runtime import canonical, checksum, ensure, file_digest, read

VENDOR = Path(__file__).resolve().parent / "vendor" / "openpyxl-3.1.5"
MANIFEST = "f153154b3c8531dad9d51b8a81fde902a334a4adb103cdf471c10eaf263f7399"
# Arguments are fixed JSON primitives. Each suite is evaluated by the reference
# function, not by a duplicate formula or the same model that proposed the change.
SPECS = {
    "sheet": {
        "label": "工作表引用",
        "goal": "用单引号包裹工作表名，名称内每个英文单引号都要写两次。其他字符不变。",
        "left": '        sheetname = sheetname.replace("\'", ',
        "right": ")",
        "true": "\"''\"",
        "broken": '"\'"',
        "format": "一个双引号括起来的字符串，其中只有 0 到 4 个英文单引号。",
        "grammar": r'''root ::= "\"" "'"? "'"? "'"? "'"? "\""''',
        "public": [["May"], ["O'Neil"], ["A B"], ["Q1"], ["'"]],
        "hidden": [["A''B"], ["'east'"], [""], ["报表'总表"], ["x'y'z"]],
    },
    "index": {
        "label": "列名转序号",
        "goal": "列名不区分大小写。将输入转换为适合全大写字典的文本，再逆序换算列号。",
        "left": "    col = reversed(",
        "right": ")",
        "true": "col.upper()",
        "broken": "col",
        "format": "填写 col 或在 col 上调用一次无参大小写转换方法。",
        "grammar": """root ::= "col" (".upper()" | ".lower()" | ".swapcase()" | ".casefold()" | ".title()")?""",
        "public": [["A"], ["AZ"], ["b"], ["tX"], ["ZZZ"]],
        "hidden": [["aB"], ["XfD"], ["xyz"], ["AaA"], ["zz"]],
    },
    "letters": {
        "label": "序号转列名",
        "goal": "把正数列号转成由 A 至 Z 的全部字母组成的 Excel 列名。修复 divmod 的除数。",
        "left": "        col_idx, remainder = divmod(col_idx, ",
        "right": ")",
        "true": "26",
        "broken": "25",
        "format": "填写 2 至 26 之间的一个十进制整数。",
        "grammar": """root ::= [2-9] | "1" [0-9] | "2" [0-6]""",
        "public": [[1], [26], [27], [52], [703]],
        "hidden": [[28], [78], [702], [18278], [16384]],
    },
    "pixels": {
        "label": "字号转像素",
        "goal": "根据输入的 DPI 换算像素数；一英寸等于 72 磅，结果有小数时必须向上取整。",
        "left": "    return int(",
        "right": ")",
        "true": "math.ceil(value * dpi / 72)",
        "broken": "math.floor(value * dpi / 72)",
        "format": "填写一元舍入函数对 value * dpi / 正整数 的调用表达式。可用 math.ceil、math.floor、math.trunc、round。",
        "grammar": '''root ::= ("math.ceil" | "math.floor" | "math.trunc" | "round") "(value * dpi / " [1-9] [0-9]? [0-9]? ")"''',
        "public": [[12], [10], [11, 120], [0], [5, 72]],
        "hidden": [[0.125, 96], [16, 144], [0.3, 72], [9, 111], [72, 73]],
    },
    "iso": {
        "label": "时间戳精度",
        "goal": "有小数秒的日期时间导出 ISO 字符串时，固定保留三位小数，不要做四舍五入。",
        "left": "        return dt.isoformat(timespec=",
        "right": ")",
        "true": '"milliseconds"',
        "broken": '"microseconds"',
        "format": "填写 datetime.isoformat 接受的双引号字符串常量。",
        "grammar": r'''root ::= "\"" ("auto" | "seconds" | "hours" | "minutes" | "milliseconds" | "microseconds") "\""''',
        "public": [
            [2025, 1, 1, 0, 0, 0, 0],
            [2025, 3, 12, 13, 20, 55, 123456],
            [2024, 2, 29, 6, 30, 4, 1],
            [2020, 7, 7, 0, 0, 1, 500000],
            [2025, 12, 31, 23, 59, 59, 999999],
        ],
        "hidden": [
            [2015, 3, 14, 1, 59, 26, 535897],
            [2022, 9, 1, 20, 0, 0, 999],
            [2024, 8, 1, 0, 0, 0, 1000],
            [2024, 1, 1, 1, 1, 1, 789012],
            [2025, 6, 30, 12, 0, 0, 0],
        ],
    },
    "clock": {
        "label": "时间转日比例",
        "goal": "将一天内的时间写成天数的小数。加总秒数时，先将 microsecond 换成秒。",
        "left": "        + ",
        "right": "",
        "true": "value.microsecond / 10**6",
        "broken": "value.microsecond / 10**3",
        "format": "填写 value.microsecond / 正整数，或 value.microsecond / 10**一位正整数。",
        "grammar": """root ::= "value.microsecond / " ( "10**" [1-9] | [1-9] [0-9]? [0-9]? [0-9]? [0-9]? [0-9]? [0-9]? )""",
        "public": [
            [0, 0, 0, 0],
            [12, 0, 0, 0],
            [0, 0, 1, 500000],
            [1, 30, 0, 250000],
            [23, 59, 59, 700000],
        ],
        "hidden": [
            [12, 0, 0, 1],
            [6, 45, 37, 3401],
            [3, 3, 3, 333333],
            [23, 59, 59, 999999],
            [12, 26, 15, 81000],
        ],
    },
}
PRELUDE = """import math
from string import ascii_uppercase
__decimal_to_alpha = [""] + list(ascii_uppercase)
__alpha_to_decimal = {letter:pos for pos, letter in enumerate(ascii_uppercase, 1)}
__powers = (1, 26, 676)
SECS_PER_DAY = 86400
"""
WORKER = """import json,sys,datetime
sys.path.append('.')
import candidate
data=json.load(sys.stdin)
func=getattr(candidate,data['fn'])
items=[]
for args in data['arguments']:
    if data['key']=='iso':args=[datetime.datetime(*args)]
    if data['key']=='clock':args=[datetime.time(*args)]
    try:
        items.append(func(*args))
    except (ValueError,IndexError,KeyError,TypeError,ZeroDivisionError,OverflowError) as e:
        items.append({'error':type(e).__name__})
print(json.dumps(items,allow_nan=False))
"""


def require_manifest(base=VENDOR):
    ensure(
        file_digest(base / "manifest.json") == MANIFEST, "Upstream manifest changed."
    )
    manifest = read(base / "manifest.json")
    ensure(
        file_digest(base / "LICENCE.rst") == manifest["license_sha256"], "Licence drift"
    )
    return manifest


def _name(key):
    ensure(type(key) is str and key in SPECS, "Unknown upstream fixture")
    return key


def snapshot(key):
    info = require_manifest()["functions"][_name(key)]
    data = (VENDOR / (key + ".py.txt")).read_bytes()
    ensure(
        hashlib.sha256(data).hexdigest() == info["snippet_sha256"],
        "Snippet content changed",
    )
    return data.decode("utf8")


def expression(key, value):
    """Validate the entire replacement. No arbitrary attribute, call or arithmetic."""
    _name(key)
    ensure(
        type(value) is str
        and 0 < len(value) <= 64
        and value.isascii()
        and value.isprintable(),
        "非法替换文本",
    )
    if key == "sheet":
        good = value in ['"' + "'" * i + '"' for i in range(5)]
    elif key == "index":
        good = re.fullmatch(
            r"col(?:\.(?:upper|lower|swapcase|casefold|title)\(\))?", value
        )
    elif key == "letters":
        good = re.fullmatch(r"[2-9]|1[0-9]|2[0-6]", value)
    elif key == "pixels":
        good = re.fullmatch(
            r"(?:math\.ceil|math\.floor|math\.trunc|round)\(value \* dpi / [1-9][0-9]{0,2}\)",
            value,
        )
    elif key == "iso":
        good = value in [
            json.dumps(x)
            for x in (
                "auto",
                "seconds",
                "hours",
                "minutes",
                "milliseconds",
                "microseconds",
            )
        ]
    else:
        good = re.fullmatch(
            r"value\.microsecond / (?:10\*\*[1-9]|[1-9][0-9]{0,6})", value
        )
    ensure(good, "替换内容与该位置的有限语法不匹配。")
    return value


def program(key, value):
    s = SPECS[_name(key)]
    src = snapshot(key)
    old = s["left"] + s["true"] + s["right"]
    new = s["left"] + expression(key, value) + s["right"]
    lines = src.splitlines(keepends=True)
    ensure(lines.count(old + "\n") == 1, "Expected exactly one original line")
    lines[lines.index(old + "\n")] = new + "\n"
    text = "".join(lines)
    body = ast.parse(text).body
    ensure(
        len(body) == 1 and type(body[0]) is ast.FunctionDef, "Invalid candidate shape"
    )
    return text


def diff(key, value):
    a = program(key, SPECS[key]["broken"])
    b = program(key, value)
    return "".join(
        difflib.unified_diff(
            a.splitlines(True),
            b.splitlines(True),
            fromfile="a/subject.py",
            tofile="b/subject.py",
        )
    )


def check_patch(key, value, patch):
    ensure(
        type(patch) is str and patch == diff(key, value), "差异和已审阅的提案不一致。"
    )
    # The text is a receipt, never an instruction to patch an external file.
    return program(key, value)


@lru_cache(maxsize=6)
def sweep_args(key):
    """Frozen grids, not 58k statistically independent tasks."""
    from itertools import product
    from string import ascii_uppercase

    _name(key)
    if key == "letters":
        rows = [[x] for x in range(1, 18279)]
    elif key == "index":
        rows = []
        for size in (1, 2, 3):
            for chars in product(ascii_uppercase, repeat=size):
                col = "".join(chars)
                rows.extend([[col], [col.lower()]])
    elif key == "pixels":
        rows = [
            [i / 8, d]
            for i in range(0, 801)
            for d in (36, 72, 73, 90, 96, 101, 120, 144, 150, 300)
        ]
    elif key == "sheet":
        rows = [["".join(seq)] for k in range(5) for seq in product("a '表0", repeat=k)]
    else:
        rows = []
        for h, m, sec, mic in product(
            (0, 1, 12, 23),
            (0, 15, 59),
            (0, 1, 30, 59),
            (0, 1, 999, 1000, 1001, 9999, 123456, 500000, 999499, 999999),
        ):
            fields = [h, m, sec, mic]
            rows.append(([2020, 2, 29] if key == "iso" else []) + fields)
    ensure(len({canonical(r) for r in rows}) == len(rows), "Duplicate sweep input")
    return canonical(rows)


def _run(key, source, args_json, name):
    """Private runner receives only canonical source. Verify again at the final boundary."""
    spec = SPECS[_name(key)]
    template = snapshot(key)
    target = spec["left"] + spec["true"] + spec["right"]
    lineno = template.splitlines().index(target)
    lines = source.splitlines()
    ensure(lineno < len(lines), "Missing line")
    line = lines[lineno]
    text = line[len(spec["left"]) : len(line) - len(spec["right"])]
    ensure(source == program(key, text), "Not the canonical program")
    ensure(name == require_manifest()["functions"][key]["name"], "Unexpected function")
    ensure(
        args_json in (canonical(spec["public"]), canonical(spec["hidden"]))
        or args_json == sweep_args(key),
        "Unexpected inputs",
    )
    env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    payload = canonical({"fn": name, "arguments": json.loads(args_json), "key": key})
    with TemporaryDirectory(prefix="taskproof-eval-") as td:
        (Path(td) / "candidate.py").write_text(
            PRELUDE + source, encoding="utf8", newline="\n"
        )
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-X", "utf8", "-c", WORKER],
            cwd=td,
            env=env,
            capture_output=True,
            input=payload.encode("utf8"),
            timeout=8,
        )
    ensure(
        not r.returncode and not r.stderr and len(r.stdout) < 2097152,
        "Isolated worker failed",
    )
    values = json.loads(r.stdout)
    ensure(
        type(values) is list and len(values) == len(json.loads(args_json)),
        "Bad return count",
    )
    return canonical(values)


def answers(key, value, suite):
    ensure(suite in ("public", "hidden", "grid"), "Unknown suite")
    code = program(key, value)
    args = sweep_args(key) if suite == "grid" else canonical(SPECS[key][suite])
    name = require_manifest()["functions"][key]["name"]
    return json.loads(_run(key, code, args, name))


@lru_cache(maxsize=18)
def _reference(key, group, code_hash):
    return canonical(answers(key, SPECS[key]["true"], group))


def reference(key, group):
    return json.loads(_reference(key, group, checksum(snapshot(key))))


@lru_cache(maxsize=6)
def before_json(key):
    return canonical(suite(key, SPECS[key]["broken"], "public"))


def before(key):
    return json.loads(before_json(key))


def sweep(key, value):
    reference_values = reference(key, "grid")
    actual = answers(key, value, "grid")
    gold_hash, actual_hash = checksum(reference_values), checksum(actual)
    failures = []
    if gold_hash != actual_hash:
        failures = [
            i
            for i, (a, b) in enumerate(zip(reference_values, actual, strict=True))
            if canonical(a) != canonical(b)
        ]
    first = failures[0] if failures else None
    return {
        "n": len(actual),
        "failed": len(failures),
        "reference_sha256": gold_hash,
        "output_sha256": actual_hash,
        "counterexample": None
        if first is None
        else {
            "input": json.loads(sweep_args(key))[first],
            "expected": reference_values[first],
            "actual": actual[first],
        },
    }


def suite(key, value, group):
    s = SPECS[key]
    gold = reference(key, group)
    seen = answers(key, value, group)
    rows = []
    for args, expected, actual in zip(s[group], gold, seen, strict=True):
        ensure(type(expected) in (int, float, str), "Reference threw an exception")
        rows.append(
            {
                "input": args.copy(),
                "expected": expected,
                "actual": actual,
                "ok": canonical(expected) == canonical(actual),
            }
        )
    return {"passed": sum(r["ok"] for r in rows), "cases": rows}


def proposal(key, value):
    value = expression(key, value)
    s = SPECS[key]
    old = program(key, s["broken"])
    patch = diff(key, value)
    candidate = check_patch(key, value, patch)
    return {
        "task": key,
        "replacement": value,
        "diff": patch,
        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
        "before_sha256": hashlib.sha256(old.encode()).hexdigest(),
        "candidate_sha256": hashlib.sha256(candidate.encode()).hexdigest(),
    }


def verify(p):
    key = p["task"]
    value = p["replacement"]
    ensure(canonical(p) == canonical(proposal(key, value)), "Invalid proposal")
    public = suite(key, value, "public")
    held = suite(key, value, "hidden") if public["passed"] == 5 else None
    verdict = (
        "public_failed"
        if not held
        else ("passed" if held["passed"] == 5 else "hidden_failed")
    )
    wide = sweep(key, value) if verdict == "passed" else None
    if wide and wide["failed"]:
        verdict = "grid_failed"
    return {"status": verdict, "public": public, "holdout": held, "grid": wide}


def integrity():
    manifest = require_manifest()
    for k, s in SPECS.items():
        ensure(program(k, s["true"]) == snapshot(k), "Reference mismatch")
        ensure(
            len({canonical(x) for x in s["public"] + s["hidden"]}) == 10,
            "Overlapping probe",
        )
    return {
        "manifest": MANIFEST,
        "specs": checksum(SPECS),
        "prelude": checksum(PRELUDE),
        "worker": checksum(WORKER),
        "grids": {k: checksum(sweep_args(k)) for k in SPECS},
        "source": manifest["version"],
    }


def installed():
    import openpyxl

    d = importlib.metadata.distribution("openpyxl")
    info = require_manifest()
    ensure(
        d.version == info["version"] == openpyxl.__version__, "Requires openpyxl 3.1.5"
    )
    cnt = 0
    for k, s in SPECS.items():
        origin = info["functions"][k]
        path = Path(d.locate_file(origin["module"]))
        ensure(
            file_digest(path) == origin["dist_file_sha256"],
            "Local distribution differs",
        )
        module = importlib.import_module(origin["module"][:-3].replace("/", "."))
        ensure(
            Path(module.__file__).resolve() == path.resolve(),
            "Different imported module",
        )
        func = getattr(module, origin["name"])
        lines = path.read_text(encoding="utf8").splitlines(True)
        start, end = origin["lines"]
        ensure("".join(lines[start - 1 : end]) == snapshot(k), "Source lines differ")
        for g in ("public", "hidden", "grid"):
            expected = reference(k, g)
            for args, y in zip(
                s[g] if g != "grid" else json.loads(sweep_args(k)),
                expected,
                strict=True,
            ):
                if k == "iso":
                    args = [dt.datetime(*args)]
                if k == "clock":
                    args = [dt.time(*args)]
                ensure(canonical(func(*args)) == canonical(y), f"Reference drift: {k}")
                cnt += 1
    return cnt


def baseline():
    integrity()
    return {
        k: {
            "before": before(k),
            "reference": {g: reference(k, g) for g in ("public", "hidden")},
        }
        for k, s in SPECS.items()
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check-installed", action="store_true")
    a = p.parse_args()
    for key, t in baseline().items():
        print(key, "mutant public", t["before"]["passed"], "/ 5")
    if a.check_installed:
        print(
            "Installed openpyxl matched",
            installed(),
            "reference outputs and all six source spans.",
        )
