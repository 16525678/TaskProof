"""Recompute all evidence exports without a key or provider. Fail closed on drift."""

from __future__ import annotations

from . import cloud08 as cloud
from . import recovery08, service08
from .journal08 import verify_bundle
from .runtime import canonical, ensure, file_digest, read


def check_folder(root, names, shots):
    files = {x + ".json" for x in names} | {x + ".jpg" for x in shots}
    manifest = read(root / "manifest.json")
    ensure(
        set(manifest) == files
        and {p.name for p in root.iterdir()} == files | {"manifest.json"},
        "Unexpected browser artifacts",
    )
    for name, h in manifest.items():
        ensure(file_digest(root / name) == h, "Invalid export or screenshot: " + name)


def review(folder=cloud.ROOT):
    summary = service08.overview()
    ensure(
        summary["total"]["generations"] == 226
        and summary["total"]["input_tokens"] == 28869
        and summary["total"]["output_tokens"] == 743,
        "Release usage discrepancy",
    )
    followup = recovery08.run(folder / "recovery")
    ensure(canonical(followup) == canonical(summary["followup"]), "Follow-up mismatch")
    live = folder / "browser_live"
    check_folder(live, ["live"], ["live"])
    x = verify_bundle(read(live / "live.json"))
    ensure(
        x["status"] == "passed"
        and x["config"]["mode"] == "online"
        and x["steps"][0]["answer"]["text"] == "col.upper()",
        "Unexpected live result",
    )
    replay = folder / "browser_replay"
    pairs = service08.get_file("retries")
    keys = {f"{p['task']}-{p['first']}": p for p in pairs}
    ensure(len(keys) == 18, "Expected all 18 cohorts")
    check_folder(
        replay,
        [*keys, "rejected"],
        ["welcome", "proposal", "verified", "mobile", "research"],
    )
    for name, pair in keys.items():
        task = verify_bundle(read(replay / (name + ".json")))
        c = task["config"]
        ensure(
            c
            == {
                "mode": "recorded",
                "arm": cloud.MODEL,
                "policy": "feedback",
                "task": pair["task"],
                "first": pair["first"],
            },
            "Different task settings",
        )
        ensure(task["status"] == pair["feedback"]["status"], "Wrong final state")
        for a, b in zip(task["steps"], pair["feedback"]["steps"], strict=True):
            for key in (
                "task",
                "repeat",
                "answer",
                "prompt",
                "proposal",
                "result",
                "feedback",
            ):
                ensure(canonical(a[key]) == canonical(b[key]), "Inconsistent replay")
    reject = verify_bundle(read(replay / "rejected.json"))
    ensure(
        reject["status"] == "rejected"
        and reject["steps"][0]["result"]["public"] is None,
        "Executed rejection",
    )
    return "DeepSeek: 226 API outputs; 18 browser replays + 1 rejection + 1 live export; 6 screenshots verified."


if __name__ == "__main__":
    print(review())
