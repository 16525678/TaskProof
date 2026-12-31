"""Replay provider proposals on the native v0.5 approval API. No model calls."""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from pathlib import Path

import httpx

from console05 import create_app

from . import all08 as study
from . import service08 as svc
from .cloud08 import ROOT
from .runtime import canonical, ensure


async def replay():
    rows = []
    records = svc.calls()
    inputs = svc.get_file("console")
    # Secondary parser check for exactly the chained comparisons rejected by the strict protocol.
    inputs.extend(
        {**item, "case": "bug", "decision": "approve"}
        for item in svc.get_file("condition")
        if item["status"] == "invalid"
    )
    with tempfile.TemporaryDirectory() as temp:
        app = create_app(Path(temp), literal_replay=True)  # frozen v0.5 text-only diff
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765"
        ) as client:
            for i, item in enumerate(inputs):
                raw = records[item["job"]]["answer"]["text"]
                job = "provider-" + str(i + 1)
                url = "/api/jobs/" + job
                response = await client.post(
                    "/api/jobs",
                    json={
                        "id": job,
                        "task_id": item["task"],
                        "case": item["case"],
                        "expression": raw,
                    },
                )
                ensure(response.status_code == 201, "Unexpected validation error")
                state = response.json()
                approval = state["status"] == "awaiting_approval"
                if approval:
                    response = await client.post(
                        url + "/decision",
                        json={
                            "rev": state["rev"],
                            "approve": item["decision"] == "approve",
                        },
                    )
                    ensure(response.status_code == 200, "Decision error")
                    state = response.json()
                check = (await client.get(url + "/evidence")).json()
                ensure(
                    canonical(state) == canonical(check), "Downloaded state mismatch"
                )
                rows.append(
                    {
                        "job": item["job"],
                        "expression": raw,
                        "strict": item["status"],
                        "action": item["decision"] if approval else None,
                        "native": state["status"],
                        "public": (state["after"] or state["before"])["passed"],
                        "hidden": state["holdout"]["passed"]
                        if state["holdout"]
                        else None,
                    }
                )
    return rows


def review(seal=False):
    folder = ROOT / "web_candidates.json"
    rows = asyncio.run(replay())
    study.same_or_save(folder, rows, seal)
    ensure(
        sum(x["native"] == "passed" for x in rows) == 5
        and sum(x["native"] == "rejected" for x in rows) == 1,
        "Review flow changed",
    )
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seal", action="store_true")
    for row in review(p.parse_args().seal):
        print(canonical(row))
