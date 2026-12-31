"""Loopback-only UI adapter. The host FastAPI application enforces origin and size checks."""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
from contextlib import contextmanager
from typing import Literal

from fastapi import HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import cloud08 as cloud
from . import journal08 as j
from . import service08 as provider
from . import upstream as up
from .deepseek08 import ProviderError

WEB = j.HERE / "web08"
SLOT = threading.BoundedSemaphore(1)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["recorded", "online"]
    arm: Literal["deepseek-flash"]
    task: str = Field(min_length=1, max_length=12)
    first: int = Field(ge=1, le=3)
    policy: Literal["blind", "feedback"]


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rev: int = Field(ge=1, le=7)


class Approval(Version):
    approve: bool
    patch_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


@contextmanager
def call(exclusive=False):
    if exclusive and not SLOT.acquire(blocking=False):
        raise HTTPException(429, "本机正在生成或复测另一项任务，稍后刷新重试。")
    try:
        yield
    except j.Conflict as exc:
        raise HTTPException(
            409, "版本、状态或补丁摘要不符，请刷新后重新核对。"
        ) from exc
    except j.Missing as exc:
        raise HTTPException(404, "这条会话不存在。") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "推理或复测超时，未写入本轮。请刷新重试。") from exc
    except ProviderError as exc:
        raise HTTPException(
            502,
            "DeepSeek 请求未完成或已达到本次启动的限额。未消耗会话轮次，不会切换模型。",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "本次复测未完成，未替换模型或测试数据。") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(
            422, "参数或证据不匹配。请检查场景、模型和会话完整性。"
        ) from exc
    finally:
        if exclusive:
            SLOT.release()


def install(api, root, remote=None):
    journal = j.Journal(root)

    def owned(job, rev=None):
        row = journal.head(job, rev)
        if row["state"]["config"]["mode"] not in provider.MODES:
            raise HTTPException(404, "这里只显示 DeepSeek 任务。")
        return row

    @api.get("/studio")
    def studio():
        return FileResponse(WEB / "index.html", media_type="text/html")

    @api.get("/studio.css")
    def styles():
        return FileResponse(WEB / "studio.css", media_type="text/css")

    @api.get("/studio.js")
    def scripts():
        return FileResponse(WEB / "studio.js", media_type="text/javascript")

    @api.get("/api/studio")
    def inventory():
        with call():
            return {
                "tasks": [
                    {"key": k, "label": s["label"], "goal": s["goal"]}
                    for k, s in up.SPECS.items()
                ],
                "model": cloud.MODEL,
                "remaining": remote.left if remote is not None else 0,
                "online": remote is not None,
                "runs": [
                    x for x in journal.recent() if x["config"]["mode"] in provider.MODES
                ],
            }

    @api.post("/api/studio", status_code=201)
    def post(config: Config):
        with call(True):
            if config.mode == "online" and (remote is None or remote.left < 1):
                raise HTTPException(409, "请在本机以 --deepseek 启用联网会话。")
            return journal.create(config.model_dump())

    @api.get("/api/studio/{job}")
    def one(job: str):
        with call():
            return j.public(owned(job))

    @api.post("/api/studio/{job}/next")
    def next_attempt(job: str, version: Version):
        with call(True):
            row = owned(job, version.rev)
            if row["state"]["config"]["mode"] == "online" and remote is None:
                raise HTTPException(409, "请使用 --deepseek 启动在线模式。")
            return journal.advance(job, version.rev, remote)

    @api.post("/api/studio/{job}/decision")
    def decision(job: str, choice: Approval):
        with call(True):
            owned(job, choice.rev)
            return journal.decide(job, choice.rev, choice.model_dump(exclude={"rev"}))

    @api.get("/api/studio/{job}/evidence")
    def export(job: str):
        with call():
            owned(job)
            bundle = journal.history(job)
            raw = (json.dumps(bundle, ensure_ascii=False, indent=2) + "\n").encode(
                "utf8"
            )
            name = f"TaskProof-studio-{job}-r{len(bundle['events'])}.json"
            return Response(
                raw,
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="{name}"',
                    "X-Content-SHA256": hashlib.sha256(raw).hexdigest(),
                },
            )

    @api.get("/api/study")
    def study():
        with call():
            return provider.overview()

    @api.get("/api/records")
    def records():
        with call():
            return provider.rows_view()

    @api.get("/api/report/{minor}")
    def report(minor: int):
        if minor not in (6, 7, 8):
            raise HTTPException(404, "没有对应的报告。")
        name = f"TaskProof-v0.{minor}-DeepSeek技术报告.pdf"
        f = j.HERE / "reports" / name
        if not f.is_file():
            raise HTTPException(404, "未找到该版本的 PDF。")
        return FileResponse(f, media_type="application/pdf", filename=name)
