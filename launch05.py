"""Local Windows launcher. In a fresh checkout, install requirements-web.txt first."""

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def open_when_ready(server, port, review=False):
    page = f"http://127.0.0.1:{port}/" + ("" if review else "studio")
    fetch = build_opener(ProxyHandler({})).open
    for _ in range(120):
        if server.poll() is not None:
            return
        try:
            with fetch(page, timeout=1) as r:
                if b"TaskProof" in r.read():
                    webbrowser.open(page)
                    return
        except OSError:
            time.sleep(0.25)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--review", action="store_true", help="Open the offline condition review queue first.")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--root", type=Path)
    p.add_argument(
        "--deepseek",
        action="store_true",
        help="Allow up to 12 billed DeepSeek calls, on an explicit click only.",
    )
    args = p.parse_args()
    if args.review and args.deepseek:
        p.error("条件复核入口不使用实时服务。请分别运行 --review 或 --deepseek。")
    base = Path(__file__).resolve().parent
    local = base / ".venv" / "Scripts" / "python.exe"
    python = str(local) if local.is_file() else sys.executable
    env = os.environ.copy()
    if not args.deepseek:
        env.pop("DEEPSEEK_API_KEY", None)
    if local.is_file():
        env.pop("PYTHONPATH", None)
    probe = subprocess.run(
        [python, "-B", "-c", "import fastapi,pydantic,uvicorn"],
        env={k: v for k, v in env.items() if k != "DEEPSEEK_API_KEY"},
        cwd=base,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if probe.returncode:
        sys.exit(
            "找不到 Web 运行依赖。请在版本目录运行 python -m pip install -r requirements-web.txt，若已有 .venv，请使用该环境的 Python。"
        )
    if not 1 <= args.port <= 65535:
        p.error("Invalid port")
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", args.port))
        except OSError:
            p.error("端口被占用，请用 --port 8766 换一个端口。")
    cmd = [
        python,
        "-B",
        "-X",
        "utf8",
        str(base / "console05.py"),
        "--port",
        str(args.port),
    ]
    if args.deepseek:
        cmd += ["--deepseek"]
    if args.root:
        cmd += ["--root", str(args.root.resolve())]
    server = subprocess.Popen(cmd, cwd=base, env=env)
    if not args.no_open:
        threading.Thread(
            target=open_when_ready, args=(server, args.port, args.review), daemon=True
        ).start()
    try:
        sys.exit(server.wait())
    except KeyboardInterrupt:
        if server.poll() is None:
            server.terminate()
        server.wait(timeout=10)
