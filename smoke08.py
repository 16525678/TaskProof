"""Run Studio's end-to-end checks on a disposable, non-user SQLite store."""

from __future__ import annotations

import argparse
import hashlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from console05 import create_app
from lab.journal08 import verify_bundle
from lab.runtime import ensure, read, write

ROOT = Path(__file__).resolve().parent


def smoke(out, mode, *, session_key=None):
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use an empty output folder.")
    out.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="tp-studio-smoke-") as tmp,
        socket.socket() as s,
    ):
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
        from lab.deepseek08 import key_input
        from lab.service08 import Session

        host = Session(session_key or key_input()) if mode == "live" else None
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(tmp, host),
                host="127.0.0.1",
                access_log=False,
                proxy_headers=False,
                log_level="error",
            )
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [s]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 45
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Local server did not start")
                time.sleep(0.04)
            cmd = ["node", str(ROOT / "browser08.cjs"), url, mode, str(out)]
            subprocess.run(cmd, cwd=ROOT, timeout=750, check=True)
        finally:
            if host is not None:
                host.close()
            server.should_exit = True
            thread.join(timeout=20)
            ensure(not thread.is_alive(), "Server is still active")
    if mode != "reports":
        for path in sorted(out.glob("*.json")):
            state = verify_bundle(read(path))
            print(
                "Verified export", path.name, state["status"], state["rev"], flush=True
            )
        write(
            out / "manifest.json",
            {
                f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(out.iterdir())
                if f.is_file()
            },
        )
    print("OK", mode, "server stopped and temporary database closed.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["ui", "live", "reports"])
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    try:
        smoke(args.out, args.mode)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        sys.exit(str(exc))
