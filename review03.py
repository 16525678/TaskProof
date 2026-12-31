"""Replay TaskProof 0.3 evidence without loading model weights.

A group is one (business rule, starting implementation) shown under three
cyclic menu rotations. Agreement concerns the expression, not its letter.
This verifies consistency, not authorship or the truth of arbitrary timings.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from arena03 import LETTERS, ORDER, digest, jobs, records, row, score
from cases03 import TASKS

ARMS = ("rules", "qwen", "smol")
DEFAULT = Path(__file__).resolve().parent / "evidence03"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, f"duplicate JSON field: {key}")
        result[key] = value
    return result


def identity(arm, meta):
    need(type(meta) is dict and meta.get("arm") == arm, f"{arm}: identity")
    if arm == "rules":
        need(meta == {"arm": "rules"}, "rules: unexpected metadata")
        return
    config = {"seed": 42, "temperature": 0, "n_ctx": 768, "threads": 2}
    need(
        set(meta) == {*config, "arm", "filename", "sha256", "engine"},
        f"{arm}: metadata fields",
    )
    for key, value in config.items():
        need(type(meta[key]) is int and meta[key] == value, f"{arm}: {key}")
    need(isinstance(meta["engine"], str) and meta["engine"].strip(), f"{arm}: engine")
    need(
        isinstance(meta["filename"], str)
        and re.fullmatch(r"[^/\\\r\n:]+\.gguf", meta["filename"], re.I),
        f"{arm}: filename",
    )
    need(
        isinstance(meta["sha256"], str)
        and re.fullmatch("[a-f0-9]{64}", meta["sha256"]),
        f"{arm}: invalid model SHA-256",
    )


def validate_answer(answer, args, arm, where):
    keys = {"raw", "reason", "elapsed_ms", "tokens_in", "tokens_out"}
    need(type(answer) is dict and set(answer) == keys, where + "answer fields")
    need(
        answer["reason"] == "stop" and answer["raw"] in tuple(LETTERS),
        where + "invalid or incomplete choice",
    )
    counts = [answer[k] for k in ("elapsed_ms", "tokens_in", "tokens_out")]
    need(all(type(x) is int and x >= 0 for x in counts), where + "non-integer usage")
    if arm != "rules":
        _, n_in, n_out = counts
        need(
            n_in > 0 and 1 <= n_out <= 6 and n_in + n_out <= 768, where + "token range"
        )
        return
    need(not any(counts), where + "rules should report zero model usage")
    tid, case, _, menu, _ = args
    # Do not infer the rule's decision from the recorded choice or hidden tests.
    valid = [pick for pick in menu if score(records(TASKS[tid], pick, "public")) == 5]
    expected = case if case in valid else valid[0]
    need(answer["raw"] == LETTERS[menu.index(expected)], where + "rule decision")


def summarize(arm, rows):
    groups = {}
    for r in rows:
        groups.setdefault((r["task"], r["case"]), []).append(r)
    need(len(groups) == 18, f"{arm}: missing task/case combination")
    all_passed = consistent = wrong_clean_groups = 0
    for (tid, case), three in groups.items():
        where = f"{arm}/{tid}/{case}: "
        need([r["rotation"] for r in three] == [0, 1, 2], where + "rotations")
        for i in range(3):
            need(
                Counter(r["menu"][i] for r in three) == Counter(ORDER),
                where + "unbalanced menu",
            )
        all_passed += all(r["passed"] for r in three)
        consistent += len({r["choice"] for r in three}) == 1
        wrong_clean_groups += case == "clean" and any(
            r["choice"] != "clean" for r in three
        )
    answers = [r["answer"] for r in rows]
    letters = Counter(a["raw"] for a in answers)
    passed = [r for r in rows if r["passed"]]
    return {
        "rows": len(rows),
        "groups": len(groups),
        "passed": len(passed),
        "all_passed": all_passed,
        "consistent": consistent,
        "blocked": sum(r["blocked"] for r in rows),
        "wrong_clean": sum(
            r["case"] == "clean" and r["choice"] != "clean" for r in rows
        ),
        "wrong_clean_groups": wrong_clean_groups,
        "letters": {s: letters[s] for s in LETTERS},
        "elapsed_ms": sum(a["elapsed_ms"] for a in answers),
        "tokens_in": sum(a["tokens_in"] for a in answers),
        "tokens_out": sum(a["tokens_out"] for a in answers),
        "by_case": {c: sum(r["case"] == c for r in passed) for c in ORDER},
        "by_task": {t: sum(r["task"] == t for r in passed) for t in TASKS},
        "by_rotation": [sum(r["rotation"] == i for r in passed) for i in range(3)],
    }


def review(folder: Path = DEFAULT) -> dict:
    """Check all three evidence files. Optional sha256.json maps filenames to SHA-256."""
    folder = Path(folder)
    expected = list(jobs())
    need(len(expected) == 54, "unexpected benchmark definition")
    lock = folder / "sha256.json"
    pinned = None
    if lock.exists():
        pinned = json.loads(lock.read_bytes(), object_pairs_hook=unique)
        need(
            type(pinned) is dict and set(pinned) == {f"{a}.json" for a in ARMS},
            "sha256.json: expected exactly three filenames",
        )
    result = {}
    prompts = None
    for arm in ARMS:
        path = folder / f"{arm}.json"
        raw = path.read_bytes()
        file_hash = hashlib.sha256(raw).hexdigest()
        if pinned is not None:
            need(file_hash == pinned[path.name], f"{arm}: file checksum")
        data = json.loads(raw, object_pairs_hook=unique)
        need(
            type(data) is dict
            and set(data) == {"version", "model", "rows"}
            and data["version"] == "0.3.0",
            f"{arm}: schema/version",
        )
        identity(arm, data["model"])
        rows = data["rows"]
        need(type(rows) is list and len(rows) == 54, f"{arm}: expected 54 records")
        for n, (r, args) in enumerate(zip(rows, expected, strict=True), 1):
            where = f"{arm} #{n} {args[0]}/{args[1]}/{args[2]}: "
            need(type(r) is dict, where + "row shape")
            answer = r.get("answer")
            validate_answer(answer, args, arm, where)
            # Rebuild the menu, public-only prompt, semantics and both suites.
            # Comparing canonical JSON also rejects equality tricks like True == 1.
            rebuilt = row(*args, answer)
            need(digest(r) == digest(rebuilt), where + "row mismatch")
        current = [r["prompt_sha256"] for r in rows]
        need(prompts is None or prompts == current, f"{arm}: prompts differ")
        prompts = current
        result[arm] = {
            **summarize(arm, rows),
            "model": data["model"],
            "file_sha256": file_hash,
        }
    qwen, smol = (result[a]["model"] for a in ("qwen", "smol"))
    need(qwen["sha256"] != smol["sha256"], "identical model digests")
    need(qwen["engine"] == smol["engine"], "inference engines differ")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", nargs="?", type=Path, default=DEFAULT)
    p.add_argument("--json", action="store_true", help="write the full summary as JSON")
    args = p.parse_args()
    try:
        result = review(args.folder)
    except (OSError, ValueError, RecursionError) as e:
        p.exit(1, f"Review failed: {e}\n")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print("离线复核通过：3 组 × 54 次决策；每组 6 条规则 × 3 种原件 × 3 次菜单轮换。")
    for arm, s in result.items():
        print(
            f"{arm}: 通过 {s['passed']}/54，三轮全通过 {s['all_passed']}/18，"
            f"语义一致 {s['consistent']}/18，保留集拦截 {s['blocked']} 次，"
            f"正确原件误改提议 {s['wrong_clean']}/18 次。"
        )
        print(
            "  "
            + "  ".join(f"{k}={v}" for k, v in s["letters"].items())
            + f"  推理累计 {s['elapsed_ms']} ms  Token 入/出 {s['tokens_in']}/{s['tokens_out']}"
        )
    print("一致性按条件含义而非字母统计；计时与用量来自原始记录，规则组未调用模型。")


if __name__ == "__main__":
    main()
