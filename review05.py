"""Reconcile the four downloaded review files with fresh isolated executions."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import repair04 as rp

EXPECTED = {
    "shipping-fix": "passed",
    "stock-review": "rejected",
    "page-clean": "unchanged",
    "shipping-cap": "failed",
}


def check(value, label):
    if not value:
        raise ValueError("Invalid web evidence: " + label)


def review(folder):
    run = json.loads((folder / "flow.json").read_text(encoding="utf8"))
    check(
        run["stale"] == 409
        and run["overflow"] is False
        and not run["errors"]
        and run["reloaded"] is True,
        "checks",
    )
    check([x["id"] for x in run["events"]] == list(EXPECTED), "coverage")
    with TemporaryDirectory() as root:
        for row in run["events"]:
            job = row["id"]
            raw = (folder / (job + ".json")).read_bytes()
            check(hashlib.sha256(raw).hexdigest() == row["sha256"], job)
            data = json.loads(raw)
            check(
                EXPECTED[job] == row["status"] == data["status"]
                and data["rev"] == row["rev"],
                job + " state",
            )
            s = rp.create(
                root, job, data["task_id"], data["case"], data["expression"], "web"
            )
            if s["status"] == "awaiting_approval":
                s = rp.decide(root, job, EXPECTED[job] != "rejected", s["rev"])
            for k in ("created_at", "updated_at"):
                s.pop(k)
                data.pop(k)
            if "contract" not in data:
                for k in ("gate", "intake", "contract"):
                    s.pop(k)
            check(s == data, job + " replay")
    return run


if __name__ == "__main__":
    review(Path(__file__).parent / "evidence05")
    print(
        "OK: 4 browser downloads match their hashes and replayed task states (not a browser rerun)."
    )
