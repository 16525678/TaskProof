"""Loopback-only TaskProof UI. Studio generation is opt-in and uses only DeepSeek."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from pathlib import Path
from taskproof import RELEASE_VERSION
from lab import guard10

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import cases03
import repair04

BASE = Path(__file__).resolve().parent
WEB = BASE / "web"
STORE = BASE / "runs04"
JOB = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$"
ALLOWED = {"awaiting_approval", "passed", "failed", "rejected", "unchanged"}
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
        "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=JOB)
    task_id: str = Field(min_length=1, max_length=64)
    case: str = Field(min_length=1, max_length=16)
    expression: str = Field(min_length=1, max_length=64)


class RecordedProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=JOB)
    record_id: str = Field(min_length=1, max_length=80, pattern=r"^[0-9a-z-]+$")


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rev: int = Field(ge=1, le=2147483647)
    approve: bool


def forbidden(request: Request):
    """Validate the local boundary before parsing any command."""
    headers = request.headers
    host = headers.get("host", "").lower()
    match = re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::([1-9][0-9]{0,4}))?", host)
    if (
        not match
        or int(match.group(1) or "80") > 65535
        or len(headers.getlist("host")) != 1
    ):
        return 403, "只接受来自本机回环地址的访问。"
    origins = headers.getlist("origin")
    if (origins and origins != ["http://" + host]) or headers.get(
        "sec-fetch-site", "none"
    ) not in ("none", "same-origin"):
        return 403, "来源与当前控制台不一致。请在本机页面重试。"
    if request.method == "POST":
        types = headers.getlist("content-type")
        if (
            len(types) != 1
            or types[0].split(";")[0].strip().lower() != "application/json"
        ):
            return 415, "写入接口只接受 application/json。"
        lengths = headers.getlist("content-length")
        if (
            len(lengths) != 1
            or "transfer-encoding" in headers
            or not re.fullmatch(r"[0-9]+", lengths[0])
        ):
            return 411, "请提供确定的请求长度。"
        if len(lengths[0]) > 4 or int(lengths[0]) > 4096:
            return 413, "请求体不能超过 4096 字节。"
    return None


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _check_id(job: str):
    if not re.fullmatch(JOB, job):
        raise HTTPException(422, "任务编号格式不合法。")


def create_app(root=STORE, remote=None, *, literal_replay=False):
    """Use the same database as repair04, or isolate a demo with --root."""
    root = Path(root).resolve()
    api = FastAPI(
        title="TaskProof",
        version=RELEASE_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @api.middleware("http")
    async def envelope(request: Request, call_next):
        error = forbidden(request)
        if not error and request.method == "POST":
            try:
                obj = json.loads(
                    (await request.body()).decode("utf-8"), object_pairs_hook=_unique
                )
                if not isinstance(obj, dict):
                    raise TypeError
                # Reject lone surrogate escapes before forwarding any text to the runner.
                json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (TypeError, ValueError, RecursionError):
                error = 400, "请输入不含重复字段的 UTF-8 JSON 对象。"
        if error:
            response = JSONResponse({"detail": error[1]}, status_code=error[0])
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @api.exception_handler(RequestValidationError)
    async def bad_schema(_request, _exc):
        return JSONResponse(
            {"detail": "字段格式错误：请检查任务编号、表达式长度或审批版本。"},
            status_code=422,
        )

    @api.exception_handler(ValueError)
    async def bad_state(_request, exc):
        if isinstance(exc, guard10.FormatError):
            return JSONResponse({"detail": str(exc)}, status_code=422)
        if isinstance(exc, repair04.ConflictError):
            return JSONResponse(
                {"detail": "编号已存在，或任务已被处理。请刷新并核对版本。"},
                status_code=409,
            )
        if isinstance(exc, repair04.MissingError):
            return JSONResponse({"detail": "没有找到该任务。"}, status_code=404)
        return JSONResponse(
            {
                "detail": "提案未通过校验。请仅用变量 n、整数和比较符构造条件，核对原始证据。"
            },
            status_code=422,
        )

    async def failed_run(_request, _exc):
        return JSONResponse(
            {"detail": "存储或复测服务不可用。请先刷新任务，确认状态再重试。"},
            status_code=503,
        )

    for cls in (sqlite3.Error, OSError, RuntimeError, subprocess.SubprocessError):
        api.add_exception_handler(cls, failed_run)

    @api.get("/")
    def home():
        return FileResponse(WEB / "index.html", media_type="text/html")

    @api.get("/app.js")
    def js():
        return FileResponse(WEB / "app.js", media_type="text/javascript")

    @api.get("/style.css")
    def css():
        return FileResponse(WEB / "style.css", media_type="text/css")

    @api.get("/api/tasks")
    def tasks(extended: bool = False):
        # Reveal only the original program for each scenario, not the held-out data.
        return [
            {
                "id": key,
                "name": task["name"],
                "spec": task["spec"],
                "sources": {
                    k: cases03.source(task, expr) for k, expr in task["sources"].items()
                },
            }
            for key, task in (guard10.TASKS if extended else cases03.TASKS).items()
        ]

    @api.get("/api/jobs")
    def jobs(q: str = "", status: str = ""):
        if (status and status not in ALLOWED) or len(q) > 120:
            raise HTTPException(422, "查询条件无效。")
        needle = q.strip().casefold()
        keys = (
            "id",
            "task_id",
            "name",
            "case",
            "origin",
            "status",
            "rev",
            "updated_at",
        )
        return [
            {k: s[k] for k in keys}
            for s in repair04.list_jobs(root)
            if (not status or status == s["status"])
            and any(needle in s[k].casefold() for k in ("id", "name", "task_id"))
        ]

    @api.post("/api/jobs", status_code=201)
    def create(data: Proposal):
        task = guard10.TASKS.get(data.task_id)
        if not task or data.case not in task["sources"]:
            raise HTTPException(422, "请选择存在的业务场景和样例。")
        return repair04.create(
            root, data.id, data.task_id, data.case, data.expression, origin="web",
            _literal_replay=literal_replay,
        )

    @api.get("/api/condition-records")
    def recordings():
        # Only fixed, previously generated outputs. No held-out tests or invented corrections.
        return [row.brief() for row in guard10.archive().values()]

    @api.post("/api/condition-records", status_code=201)
    def from_record(data: RecordedProposal):
        return repair04.from_record(root, data.id, data.record_id)

    @api.get("/api/jobs/{job}")
    def detail(job: str):
        _check_id(job)
        return repair04.load(root, job)

    @api.post("/api/jobs/{job}/decision")
    def decide(job: str, data: Decision):
        _check_id(job)
        return repair04.decide(root, job, data.approve, data.rev)

    @api.get("/api/jobs/{job}/evidence")
    def evidence(job: str):
        state = detail(job)
        raw = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        name = f"TaskProof-{job}-r{state['rev']}.json"
        return Response(
            raw,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Content-SHA256": hashlib.sha256(raw).hexdigest(),
            },
        )

    from lab.studio import install

    install(api, root, remote)
    return api


app = create_app()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=STORE,
        help="SQLite data directory (defaults to runs04)",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--deepseek",
        action="store_true",
        help="Explicitly enable at most 12 real completions.",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port should be between 1 and 65535")
    import os

    from lab.deepseek08 import ProviderError, key_input
    from lab.service08 import Session

    try:
        session = Session(key_input()) if args.deepseek else None
    except ProviderError as exc:
        parser.error(str(exc))
    os.environ.pop("DEEPSEEK_API_KEY", None)
    try:
        uvicorn.run(
            create_app(args.root, session),
            host="127.0.0.1",
            port=args.port,
            proxy_headers=False,
            access_log=False,
        )
    finally:
        if session is not None:
            session.close()
