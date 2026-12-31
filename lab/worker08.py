"""One bounded, pinned GGUF request for the local studio; JSON in/out."""

from __future__ import annotations

import json
import sys

from . import openexp as exp
from .runtime import MODELS, canonical, checksum, ensure, model


def main():
    req = json.loads(sys.stdin.buffer.read(8192))
    arm = req["arm"]
    key = req["task"]
    seed = req["seed"]
    f = req["feedback"]
    ensure(
        arm in MODELS and key in exp.ORDER and seed in exp.SEEDS, "Unknown selection"
    )
    ensure(
        type(f) is list
        and len(f) <= 2
        and checksum(exp.messages(key, f)) == req["prompt"],
        "Bad prompt",
    )
    with model(arm) as llm:
        answer = exp.request(llm, key, seed, f)
        payload = {
            "answer": answer,
            "meta": llm.meta,
            "prompt": req["prompt"],
            "source": "live",
        }
    print(canonical(payload))


if __name__ == "__main__":
    main()
