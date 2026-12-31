"""Replay an evaluation from its recorded choices. No weights, API, or arbitrary code."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import benchmark
import comparison
import fixture
import local_model as lm
import taskproof as tp


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def replay(db, folder, row):
    arm, case = row["arm"], row["case"]
    name = arm + "-" + case
    mode = arm if arm in ("rules", "model") else "local"
    # Only look inside the expected run folder, not a path supplied by the planner.
    link = Path(row["report"])
    require(
        link.parent.parent == Path("run-" + name)
        and link.parent.name in {f"rev-{i:02d}" for i in range(2, 9)}
        and link.name == "report.html",
        name + ": unexpected path",
    )
    run = folder / link.parent
    recorded = read(run / "evidence.json")
    trace = recorded["trace"]
    state = db.create(name, mode, case)
    checked = 0

    def choose(obs, options):
        nonlocal checked
        step = trace[state["decisions"]]
        require(
            step["observation"] == obs, name + ": observation differs from public view"
        )
        menu = lm.presented(options, arm)
        require(step["allowed"] == menu, name + ": altered menu")
        tool = step["tool"]
        require(tool in options, name + ": impossible action")
        if mode == "rules":
            require(tp.rule_policy(obs) == tool, name + ": rule mismatch")
        if mode == "local":
            require(
                recorded["model_info"]["profile"] == arm, name + ": profile mismatch"
            )
            if arm == "names":
                messages = lm.messages_for(obs, menu)
                mapping = {k: k for k in menu}
            else:
                messages, mapping = lm.compact_messages(obs, menu)
            digest = hashlib.sha256(
                json.dumps(messages, ensure_ascii=False).encode("utf8")
            ).hexdigest()
            require(step["input_digest"] == digest, name + ": different prompt")
            require(
                mapping.get(step["raw_choice"]) == tool,
                name + ": choice mapping mismatch",
            )
            checked += 1
        return tool

    tp.proceed(db, state, choose=choose)
    if state["status"] == "awaiting_approval":
        tp.decide(db, state, True, bench=True)
    require(len(trace) == state["decisions"], name + ": extra steps")
    # Timings and token counts describe the recorded inference, not this replay.
    state.update(trace=trace, model_info=recorded["model_info"])
    require(state == recorded, name + ": different tests, verdict or checkpoint")
    require(
        benchmark.result_row(state, arm, row["report"]) == row,
        name + ": inconsistent summary",
    )
    generated = tp.export(db, state).parent
    for path in generated.iterdir():
        require(
            path.read_text(encoding="utf8")
            == (run / path.name).read_text(encoding="utf8"),
            name + ": changed " + path.name,
        )
    return checked


def audit(folder):
    data = read(folder / "results.json")
    arms = data["arms"]
    require(
        data["version"] == tp.VERSION and data["complete"] is True,
        "Incomplete or different version",
    )
    require(
        arms and set(arms) <= set(comparison.ARMS) and len(set(arms)) == len(arms),
        "Invalid arms",
    )
    expected = [(arm, case) for arm in arms for case in fixture.SOURCES]
    require(
        [(r["arm"], r["case"]) for r in data["rows"]] == expected,
        "Incomplete or duplicate rows",
    )
    with TemporaryDirectory() as tmp:
        db = tp.Store(tmp)
        try:
            count = sum(replay(db, folder, row) for row in data["rows"])
            (db.root / "results.json").write_bytes(
                (folder / "results.json").read_bytes()
            )
            comparison.build(db.root)
            require(
                (db.root / "index.html").read_text(encoding="utf8")
                == (folder / "index.html").read_text(encoding="utf8"),
                "Index mismatch",
            )
        finally:
            db.close()
    print(
        f"OK: {len(expected)} runs replayed, {count} local prompt digests and choices checked; no model invoked."
    )
    return len(expected), count


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "folder",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parent / "benchmarks" / "release02",
    )
    try:
        audit(p.parse_args().folder)
        if len(sys.argv) == 1:
            import review03

            root = Path(__file__).resolve().parent
            stats = review03.review(root / "evidence03")
            print(
                "0.3: verified",
                sum(a["rows"] for a in stats.values()),
                "decisions (including rules).",
            )
            # A major release must not silently turn off the 0.4–0.9 checks.
            version = tuple(map(int, tp.RELEASE_VERSION.split(".")))
            if version >= (0, 4, 0):
                import review04

                review04.review(root / "evidence04")
                print("0.4: verified 12 generated conditions and 5 controls.")
            if version >= (0, 5, 0):
                import review05

                review05.review(root / "evidence05")
                print("0.5: verified 4 UI evidence files and replayed outcomes.")
            if version >= (0, 6, 0):
                from lab.review06 import review as check06

                results = check06(root / "evidence06")
                print(
                    "0.6: verified",
                    sum(arm["n"] for arm in results["arms"].values()),
                    "paired-factor generations.",
                )
            if version >= (0, 7, 0):
                from lab.openexp import describe as describe07
                from lab.openexp import review as check07

                describe07(check07(root / "evidence07"))
            if version >= (0, 8, 0):
                from lab.compare08 import describe as describe08
                from lab.compare08 import review as check08

                describe08(check08(root / "evidence08"))
                from lab import ui_review08

                print(ui_review08.review())
                from lab import all08, deepseek08, verify_ds

                deepseek08.review()
                all08.describe(all08.study())
                print(verify_ds.review())
            if version >= (0, 9, 0):
                from lab import fourpoint09
                print("0.9: verified", fourpoint09.verify()["ablation_witnesses"], "ablation witnesses.")
            if version >= (1, 0, 0):
                from lab import release10
                check = release10.verify()
                print("1.0: verified", check["run"]["inputs"], "review traces;",
                      check["run"]["missed_rejected"], "historical misses blocked.")
    except (OSError, ValueError, TypeError, IndexError, KeyError, RuntimeError) as exc:
        sys.exit(f"Audit failed: {exc}")
