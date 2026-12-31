"""Run the same three trusted synthetic inputs. No workspace edits or live task approvals."""

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import fixture
import taskproof as tp


def result_row(state, arm, path):
    claimed = state["status"] in ("passed", "unchanged")
    verified = tp.verified(state)
    if claimed != verified:
        raise ValueError("Inconsistent verdict")

    def passed(r):
        return None if not r else r["passed"]

    trace = state["trace"]

    def total(key):
        values = [t[key] for t in trace]
        return sum(values) if values and None not in values else None

    final = state["after"] or state["before"]
    return {
        "arm": arm,
        "case": state["case"],
        "status": state["status"],
        "verified": verified,
        "before": passed(state["before"]),
        "after": passed(state["after"]),
        "holdout": passed(state["holdout"]),
        "blocked": bool(
            final
            and not final["exit_code"]
            and state["holdout"]
            and state["holdout"]["failed"]
        ),
        "tools": [t["tool"] for t in trace],
        "raw": [t.get("raw_choice") for t in trace],
        "tokens_in": total("prompt_tokens"),
        "tokens_out": total("completion_tokens"),
        "decision_ms": sum(t["elapsed_ms"] for t in trace),
        "report": path,
        "detail": state["events"][-1]["detail"],
        "model": state["model_info"],
    }


def run_arm(out, arm, db):
    from local_model import LocalModel

    mode = "local" if arm in ("compact", "reverse", "names") else arm
    llm = LocalModel(arm) if mode == "local" else None
    try:
        for case in fixture.SOURCES:
            state = db.create(arm + "-" + case, mode, case)
            tp.proceed(db, state, local=llm)
            if state["status"] == "awaiting_approval":
                # Explicit benchmark policy, never active for taskproof.py start.
                tp.decide(db, state, True, bench=True)
            report = tp.export(db, state)
            row = result_row(state, arm, report.relative_to(out).as_posix())
            print(
                arm,
                case,
                "->",
                row["status"],
                row["tools"],
                "holdout",
                row["holdout"],
                flush=True,
            )
            yield row
    finally:
        if llm:
            llm.close()


def run(out, arms):
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    with tempfile.TemporaryDirectory() as scratch:
        db = tp.Store(scratch)
        # Keep the DB ephemeral but export reports to the named directory.
        db.root = out
        try:
            for arm in arms:
                for row in run_arm(out, arm, db):
                    rows.append(row)
                    (out / "results.json").write_text(
                        json.dumps(
                            {
                                "version": tp.VERSION,
                                "arms": arms,
                                "complete": len(rows)
                                == len(arms) * len(fixture.SOURCES),
                                "rows": rows,
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                        + "\n",
                        encoding="utf8",
                    )
        finally:
            db.close()
    import comparison

    comparison.build(out)
    print(out / "index.html")
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Run only built-in, pre-approved benchmark copies; this never touches your task DB."
    )
    p.add_argument("--id", default=datetime.now().strftime("trial-%Y%m%d-%H%M%S"))
    p.add_argument(
        "--arms",
        choices=("rules", "compact", "reverse", "names", "model"),
        nargs="+",
        default=["rules"],
    )
    a = p.parse_args()
    if len(set(a.arms)) != len(a.arms):
        p.error("Do not repeat arm names within a run")
    try:
        out = Path(__file__).resolve().parent / "benchmarks" / tp.validate_id(a.id)
        run(out, a.arms)
    except (
        OSError,
        ValueError,
        RuntimeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(f"Benchmark incomplete: {exc}")
