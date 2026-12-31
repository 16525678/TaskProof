"""Local GGUF runtime; reject incomplete or unpinned weights before inference."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

MODELS = {
    "base": (
        "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
    ),
    "coder": (
        "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf",
        "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046",
    ),
}
LAB = Path("F:/gpt/spatial-llm-4d/.e3va-runtime")
APP = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache")))
    / "TaskProof"
    / "models"
)


def canonical(obj):
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def checksum(obj):
    return hashlib.sha256(canonical(obj).encode("utf8")).hexdigest()


def read(path):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate JSON field.")
        return data

    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf8",
            newline="\n",
        )
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def model_path(key, explicit=None):
    filename, _ = MODELS[key]
    if explicit:
        return Path(explicit)
    override = os.environ.get("TASKPROOF_" + key.upper() + "_GGUF")
    if override:
        return Path(override)
    if key == "base" and (LAB / filename).is_file():
        return LAB / filename
    return APP / filename


def file_digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ensure(success, why):
    if not success:
        raise ValueError(why)


@contextmanager
def model(key, explicit=None):
    """Only load the declared file. No downloads, requests or quiet model fallback."""
    path = model_path(key, explicit)
    if not path.is_file():
        raise ValueError(f"Set TASKPROOF_{key.upper()}_GGUF to the pinned local GGUF.")
    ensure(file_digest(path) == MODELS[key][1], "Weight digest mismatch")
    if (
        (LAB / "lib" / "llama_cpp").is_dir()
        and os.name == "nt"
        and str(LAB / "lib") not in sys.path
    ):
        sys.path.append(str(LAB / "lib"))
    try:
        import llama_cpp
    except (OSError, ImportError) as exc:
        raise RuntimeError("Install llama-cpp-python (tested: 0.3.19)") from exc
    backend = llama_cpp.Llama(
        model_path=str(path),
        n_ctx=1536,
        n_gpu_layers=0,
        n_threads=2,
        n_threads_batch=2,
        seed=42,
        verbose=False,
        use_mmap=True,
    )
    try:
        yield Runner(backend, llama_cpp, key)
    finally:
        backend.close()


class Runner:
    def __init__(self, backend, api, key):
        self.backend = backend
        self.api = api
        self.meta = {
            "key": key,
            "sha256": MODELS[key][1],
            "filename": MODELS[key][0],
            "engine": api.__version__,
            "n_ctx": 1536,
            "n_threads": 2,
            "device": "CPU",
        }

    def infer(self, msg, gbnf, *, seed, temperature, max_tokens):
        gr = self.api.LlamaGrammar.from_string(gbnf, verbose=False)
        start = time.perf_counter()
        raw = self.backend.create_chat_completion(
            messages=msg,
            grammar=gr,
            seed=seed,
            temperature=temperature,
            top_p=0.95,
            top_k=40,
            repeat_penalty=1.0,
            max_tokens=max_tokens,
            stream=False,
        )
        elapsed = round(1000 * (time.perf_counter() - start))
        c = raw["choices"][0]
        u = raw["usage"]
        return dict(
            text=c["message"]["content"],
            reason=c["finish_reason"],
            ms=elapsed,
            input_tokens=u["prompt_tokens"],
            output_tokens=u["completion_tokens"],
        )


def validate_meta(info, key):
    ensure(
        type(info) is dict and isinstance(info.get("engine"), str) and info["engine"],
        "Missing engine",
    )
    expected = {
        "key": key,
        "sha256": MODELS[key][1],
        "filename": MODELS[key][0],
        "engine": info["engine"],
        "n_ctx": 1536,
        "n_threads": 2,
        "device": "CPU",
    }
    ensure(canonical(expected) == canonical(info), "Wrong model or settings")


def validate_answer(answer, limit):
    ensure(
        type(answer) is dict
        and set(answer) == {"text", "reason", "ms", "input_tokens", "output_tokens"},
        "Answer fields",
    )
    ensure(
        type(answer["text"]) is str
        and len(answer["text"]) < 4096
        and answer["reason"] in ("stop", "length"),
        "Output type",
    )
    ensure(
        all(
            type(answer[k]) is int and answer[k] >= 0
            for k in ("ms", "input_tokens", "output_tokens")
        )
        and 0 < answer["input_tokens"] <= 1536
        and 0 < answer["output_tokens"] <= limit,
        "Usage",
    )
