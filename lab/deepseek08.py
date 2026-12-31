"""Opt-in, single-request DeepSeek demonstration. No key is needed for review."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import http.client
import json
import os
import re
import ssl
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from . import openexp as exp
from . import upstream as up
from .runtime import canonical, checksum, ensure, read, validate_answer

HOST = "api.deepseek.com"
PATH = "/chat/completions"
TASK = "index"
PUBLISHED = Path(__file__).resolve().parents[1] / "evidence08" / "deepseek.json"
PREFERRED = ("deepseek-flash",)
CAP = 40


class ProviderError(RuntimeError):
    """Fixed messages only; never log authorization headers, bodies or SDK exceptions."""


def payload(model):
    ensure(model in PREFERRED, "Unexpected model")
    msg = exp.messages(TASK)
    return {
        "model": model,
        "messages": msg,
        "stream": False,
        "thinking": {"type": "disabled"},
        "max_tokens": CAP,
    }


def send(key, body=None):
    endpoint = "/models" if body is None else PATH
    raw = None if body is None else canonical(body).encode("utf-8")
    # No proxy, user-specified destination, debug output, redirect or automatic retry.
    conn = http.client.HTTPSConnection(
        HOST, context=ssl.create_default_context(), timeout=45
    )
    conn.set_debuglevel(0)
    headers = {
        "Authorization": "Bearer " + key,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    try:
        conn.request(
            "GET" if body is None else "POST", endpoint, body=raw, headers=headers
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderError(
                f"DeepSeek {endpoint}: HTTP {response.status} (no redirect or retry)"
            )
        data = response.read(65537)
        if len(data) > 65536 or key.encode("ascii") in data:
            raise ProviderError("Response rejected.")
        return json.loads(data)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise ProviderError("DeepSeek HTTPS failure: " + type(exc).__name__) from None
    finally:
        conn.close()


def key_input():
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    if not key:
        if not sys.stdin.isatty():
            raise ProviderError(
                "Use an interactive terminal or provide DEEPSEEK_API_KEY."
            )
        key = getpass.getpass("DeepSeek API key (hidden): ").strip()
    if not re.fullmatch(r"sk-[a-zA-Z0-9_-]{16,180}", key):
        raise ProviderError("Invalid API key format.")
    return key


def safe_row(chosen, raw, ms, when):
    # Allow only the expression contract. Drop IDs, provider bodies, headers and thinking.
    choice = raw["choices"][0]
    ensure(choice["finish_reason"] == "stop", "Unfinished generation")
    text = choice["message"]["content"]
    ensure(type(text) is str and len(text) < 128, "Invalid output")
    expr = up.expression(TASK, text.strip())
    used = raw["usage"]
    answer = {
        "text": expr,
        "reason": "stop",
        "input_tokens": used["prompt_tokens"],
        "output_tokens": used["completion_tokens"],
        "ms": ms,
    }
    validate_answer(answer, CAP)
    total = used["total_tokens"]
    ensure(
        type(total) is int
        and answer["input_tokens"] + answer["output_tokens"] == total,
        "Usage mismatch",
    )
    served = raw["model"]
    ensure(
        type(served) is str and re.fullmatch(r"deepseek-[a-zA-Z0-9._-]{1,65}", served),
        "Unrecognized model",
    )
    return {
        "protocol": "TaskProof/DeepSeek-demo-1",
        "task": TASK,
        "endpoint": "https://" + HOST + PATH,
        "requested": chosen,
        "reported": served,
        "at": when,
        "request_sha256": checksum(payload(chosen)),
        "prompt": checksum(exp.messages(TASK)),
        "answer": answer,
        "total_tokens": total,
        "raw_content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "http_status": 200,
    }


def score(record):
    ensure(
        type(record) is dict
        and set(record)
        == {
            "protocol",
            "task",
            "endpoint",
            "requested",
            "reported",
            "at",
            "request_sha256",
            "prompt",
            "answer",
            "total_tokens",
            "raw_content_sha256",
            "http_status",
        },
        "Evidence fields",
    )
    ensure(
        record["task"] == TASK and record["protocol"] == "TaskProof/DeepSeek-demo-1",
        "Wrong fixture",
    )
    ensure(
        record["endpoint"] == "https://" + HOST + PATH and record["http_status"] == 200,
        "Unexpected endpoint",
    )
    ensure(
        datetime.fromisoformat(record["at"]).tzinfo is not None, "Missing UTC offset"
    )
    ensure(
        re.fullmatch(r"deepseek-[a-zA-Z0-9._-]{1,65}", record["reported"]), "Bad model"
    )
    ensure(
        record["request_sha256"] == checksum(payload(record["requested"]))
        and record["prompt"] == checksum(exp.messages(TASK)),
        "Prompt drift",
    )
    ensure(
        re.fullmatch("[a-f0-9]{64}", record["raw_content_sha256"]), "Raw digest missing"
    )
    answer = record["answer"]
    validate_answer(answer, CAP)
    ensure(
        answer["reason"] == "stop"
        and type(record["total_tokens"]) is int
        and record["total_tokens"] == answer["input_tokens"] + answer["output_tokens"],
        "Usage mismatch",
    )
    p = up.proposal(TASK, answer["text"])
    r = (
        up.verify(p)
        if p["diff"]
        else {
            "status": "unchanged_error",
            "public": up.before(TASK),
            "holdout": None,
            "grid": None,
        }
    )
    return {"record": record, "before": up.before(TASK), "proposal": p, "result": r}


def review(path=PUBLISHED):
    d = read(path)
    ensure(
        canonical(score(d["record"])) == canonical(d), "DeepSeek demo replay mismatch"
    )
    return d


def run(path):
    ensure(not path.exists() and path.suffix == ".json", "Use a new .json destination.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Validate the local source and prompt before retrieving the credential.
    payload(PREFERRED[0])
    key = key_input()
    try:
        ids = {m["id"] for m in send(key)["data"]}
        chosen = next((m for m in PREFERRED if m in ids), None)
        if not chosen:
            raise ProviderError("No supported Flash/chat model on this account.")
        print("DeepSeek /models: HTTP 200. Selected", chosen, flush=True)
        data = payload(chosen)
        when = datetime.now(UTC).isoformat()
        start = time.monotonic()
        result = send(key, data)
        ms = round(1000 * (time.monotonic() - start))
        print("DeepSeek /chat/completions: HTTP 200.", flush=True)
    finally:
        del key
    row = safe_row(chosen, result, ms, when)
    d = score(row)
    with path.open("x", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return review(path)


def describe(d):
    r = d["record"]
    a = r["answer"]
    x = d["result"]
    print(
        "DeepSeek",
        r["reported"],
        "HTTP",
        r["http_status"],
        "input",
        a["input_tokens"],
        "output",
        a["output_tokens"],
        "total",
        r["total_tokens"],
        "latency_ms",
        a["ms"],
    )
    print(
        "index:",
        a["text"],
        "baseline",
        d["before"]["passed"],
        "/5",
        "verdict",
        x["status"],
    )
    for k in ("public", "holdout"):
        if x[k]:
            print(k, x[k]["passed"], "/", len(x[k]["cases"]))
    if x["grid"]:
        print("grid", x["grid"]["n"] - x["grid"]["failed"], "/", x["grid"]["n"])
    print(d["proposal"]["diff"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    g = cli.add_mutually_exclusive_group()
    g.add_argument(
        "--live",
        action="store_true",
        help="Authorize one billed completion for a fixed public fixture.",
    )
    g.add_argument("--review", type=Path)
    g.add_argument("--preview", action="store_true")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    if args.live != bool(args.out):
        cli.error("--live requires --out pointing to a new JSON; otherwise omit both.")
    try:
        if args.preview:
            print(json.dumps(payload(PREFERRED[0]), ensure_ascii=False, indent=2))
        elif args.live:
            describe(run(args.out))
        else:
            print("Offline replay only; no API call.")
            describe(review(args.review or PUBLISHED))
    except ProviderError as exc:
        cli.exit(1, str(exc) + "\n")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
    ) as exc:
        cli.exit(
            1,
            "No usable fixture evidence: "
            + type(exc).__name__
            + ". Raw content withheld.\n",
        )
