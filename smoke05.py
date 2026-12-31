"""Exercise a disposable instance, never an existing server or user's task store."""

import argparse
import json
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent


def run(out):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="trial05-") as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        base = f"http://127.0.0.1:{port}"
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "console05.py",
            "--port",
            str(port),
            "--root",
            tmp,
        ]
        server = sp.Popen(
            cmd,
            cwd=ROOT,
            stdin=sp.DEVNULL,
            creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
        )
        try:
            fetch = build_opener(ProxyHandler({})).open
            for _ in range(200):
                if server.poll() is not None:
                    raise RuntimeError("Server failed")
                try:
                    with fetch(base + "/api/tasks", timeout=2) as response:
                        assert len(json.load(response)) == 6
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("Startup timeout")
            sp.run(
                ["node", "browser05.cjs", str(port), str(out)],
                cwd=ROOT,
                check=True,
                timeout=190,
            )
            with fetch(base + "/api/jobs", timeout=10) as response:
                items = json.load(response)
            assert len(items) == 4
            for item in items:
                with fetch(base + "/api/jobs/" + item["id"], timeout=10) as r:
                    data = json.load(r)
                assert data == json.loads(
                    (out / (item["id"] + ".json")).read_text(encoding="utf8")
                )
                print(item["id"], item["status"], "rev", item["rev"])
            print("UI downloaded evidence matches all four API states.")
        finally:
            server.terminate()
            server.wait(timeout=12)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    run(p.parse_args().output)
