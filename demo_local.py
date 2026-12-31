"""Opt in to the already installed Windows lab runtime, or use TASKPROOF_GGUF."""

import os
import sys
from pathlib import Path


def run():
    base = Path(__file__).resolve().parent
    if not os.getenv("TASKPROOF_GGUF"):
        # This local checkout contains an existing trusted CPU runtime and matching weights.
        lab = Path("F:/gpt/spatial-llm-4d/.e3va-runtime")
        model = lab / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        if not (model.is_file() and (lab / "lib" / "llama_cpp").is_dir()):
            sys.exit("请安装 llama-cpp-python 并指定 TASKPROOF_GGUF 指令模型路径。")
        sys.path.append(str(lab / "lib"))
        os.environ["TASKPROOF_GGUF"] = str(model)
    if not sys.argv[1:]:
        sys.exit(
            "示例：python demo_local.py start demo01 --case bug 或 python demo_local.py compare"
        )
    import runpy

    if sys.argv[1] == "compare":
        sys.argv = [
            str(base / "benchmark.py"),
            "--arms",
            "rules",
            "compact",
            "reverse",
            "names",
            *sys.argv[2:],
        ]
    else:
        sys.argv[0] = str(base / "taskproof.py")
        if sys.argv[1] == "start":
            sys.argv.extend(["--mode", "local"])
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    run()
