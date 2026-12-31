"""Verify shipped browser exports and replay each approved fixed-function test."""

from __future__ import annotations

from .journal08 import HERE, verify_bundle
from .runtime import ensure, file_digest, read

SCENARIOS = {
    "guided": ("guided", "pixels", "passed", ["public_failed", "passed"]),
    "near": ("near", "pixels", "hidden_failed", ["hidden_failed"]),
    "rejected": ("guided", "pixels", "rejected", ["rejected"]),
    "archive": ("archive", "index", "passed", ["public_failed", "passed"]),
    "live": ("live", "pixels", "passed", ["passed"]),
}
SHOTS = {
    "ui": ["welcome", "proposal", "real-retry", "real-result", "mobile", "research"],
    "live": ["live"],
}


def review(root=HERE / "evidence08"):
    total = 0
    for suite in ("ui", "live"):
        base = root / suite
        expected = {name for name in SCENARIOS if (name == "live") == (suite == "live")}
        manifest = read(base / "manifest.json")
        ensure(
            set(manifest)
            == {n + ".json" for n in expected} | {n + ".jpg" for n in SHOTS[suite]},
            "Missing or unexpected browser snapshot",
        )
        for fn, h in manifest.items():
            ensure(
                file_digest(base / fn) == h, "Browser artifact digest changed: " + fn
            )
        for name in sorted(expected):
            s = verify_bundle(read(base / (name + ".json")))
            actual = (
                s["config"]["mode"],
                s["config"]["task"],
                s["status"],
                [t["result"]["status"] for t in s["steps"]],
            )
            ensure(actual == SCENARIOS[name], "Wrong browser trajectory")
            if name == "archive":
                ensure(
                    s["config"]["arm"] == "coder"
                    and s["config"]["first"] == 17
                    and s["config"]["policy"] == "feedback",
                    "Wrong demonstration",
                )
            if name == "live":
                ensure(
                    s["config"]["arm"] == "base" and s["steps"][0]["source"] == "live",
                    "Expected local generation",
                )
            total += 1
    return f"0.8: replayed {total} browser exports (3 scripted / 1 archived / 1 live), checked 7 screenshots."


if __name__ == "__main__":
    print(review())
