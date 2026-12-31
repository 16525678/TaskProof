"""Closed shipping-fee fixture. Only the three built-in programs may run."""

import json
import os
import subprocess
import sys
import tempfile


SPEC = "订单金额以整数分计，满 10000 分（含）免运费，否则收取 800 分运费。"

ORIGINAL = """\
def shipping_fee(amount_cents: int) -> int:
    if amount_cents > 10000:
        return 0
    return 800
"""
FIXED = ORIGINAL.replace("> 10000", ">= 10000")
CAPPED = ORIGINAL.replace("amount_cents > 10000", "10000 <= amount_cents <= 50000")
SOURCES = {"bug": ORIGINAL, "clean": FIXED, "cap": CAPPED}

PUBLIC_CASES = ((0, 800), (9999, 800), (10000, 0), (10001, 0), (50000, 0))
HOLDOUT_CASES = ((1, 800), (9998, 800), (10002, 0), (49999, 0), (50001, 0))

_RUNNER = """
import json
import sys

cases = []
for amount, expected in json.loads(sys.argv[1]):
    actual = shipping_fee(amount)
    ok = actual == expected
    cases.append(dict(input=amount, expected=expected, actual=actual, ok=ok))
    if not ok:
        print(f"shipping_fee({amount}): expected {expected}, got {actual}", file=sys.stderr)
print(json.dumps(cases))
sys.exit(0 if all(case["ok"] for case in cases) else 1)
"""


def check(source: str, *, hidden: bool = False) -> dict:
    """Run a trusted variant in a fresh process; reject even whitespace edits."""
    # The public lookup table is not the execution allowlist.
    if type(source) is not str or source not in (ORIGINAL, FIXED, CAPPED):
        raise ValueError("Only the exact ORIGINAL, FIXED and CAPPED fixtures are allowed.")
    if type(hidden) is not bool:
        raise ValueError("hidden must be a boolean.")
    suite = HOLDOUT_CASES if hidden else PUBLIC_CASES

    # Windows needs SystemRoot for system assemblies. Inherit no other settings.
    env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    with tempfile.TemporaryDirectory(prefix="taskproof-") as workdir:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-c", source + _RUNNER, json.dumps(suite)],
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=5,
            check=False,
        )
    cases = json.loads(proc.stdout)
    passed = sum(case["ok"] for case in cases)
    return {
        "exit_code": proc.returncode,
        "passed": passed,
        "failed": len(cases) - passed,
        "cases": cases,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def valid_run(result: object, *, hidden: bool = False) -> bool:
    """Validate a complete transcript, not whether the program passed or which ran."""
    if type(hidden) is not bool or type(result) is not dict:
        return False
    if result.keys() != {"exit_code", "passed", "failed", "cases", "stdout", "stderr"}:
        return False
    if any(type(result[k]) is not int for k in ("exit_code", "passed", "failed")):
        return False
    if type(result["stdout"]) is not str or type(result["stderr"]) is not str:
        return False

    suite = HOLDOUT_CASES if hidden else PUBLIC_CASES
    cases = result["cases"]
    if type(cases) is not list or len(cases) != len(suite):
        return False
    rows, errors = [], []
    for case, (amount, expected) in zip(cases, suite):
        if type(case) is not dict or case.keys() != {"input", "expected", "actual", "ok"}:
            return False
        if any(type(case[k]) is not int for k in ("input", "expected", "actual")):
            return False
        if (case["input"], case["expected"]) != (amount, expected):
            return False
        actual = case["actual"]
        ok = actual == expected
        if case["ok"] is not ok:
            return False
        if not ok:
            # Only these two discrepancies can arise from the closed fixtures.
            if amount not in (10000, 50001) or actual != 800:
                return False
            errors.append(f"shipping_fee({amount}): expected {expected}, got {actual}\n")
        rows.append(dict(input=amount, expected=expected, actual=actual, ok=ok))

    return (
        result["exit_code"] == int(bool(errors))
        and result["failed"] == len(errors)
        and result["passed"] == len(suite) - len(errors)
        and result["stdout"] == json.dumps(rows) + "\n"
        and result["stderr"] == "".join(errors)
    )
