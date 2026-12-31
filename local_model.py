"""Offline CPU inference with a local GGUF: only tool names can cross this boundary."""

import hashlib
import json
import os
from pathlib import Path

LABELS = {
    "inspect_source": "查看实际代码",
    "run_tests": "执行公开用例",
    "propose_boundary_fix": "提议把免邮条件设为 amount_cents >= 10000",
    "propose_cap_fix": "提议把免邮条件设为 10000 <= amount_cents <= 50000",
    "finish": "保留当前代码不改，交给外部程序验证",
}
INSTRUCTIONS = """你是测试工程师，只能选一个工具名。
先查看现有代码并执行公开测试，这两项缺一不可，顺序不限。
证据齐全后，比对业务规则和实际代码。如果已经符合要求，选 finish；
若不符合，选择满足完整业务规则的改动。不允许添加业务未要求的限制。
不得在缺少证据时提前结束。只输出一个工具名。"""


def messages_for(observation, allowed):
    from model_adapter import _validate

    _validate(observation, allowed)
    tests = observation["before"]
    summary = (
        "未运行"
        if tests is None
        else json.dumps(tests, ensure_ascii=False, separators=(",", ":"))
    )
    prompt = "\n".join(
        [
            "要求：" + observation["spec"],
            "当前代码：\n" + (observation["source"] or "未查看"),
            "公开测试：" + summary,
            "已完成的工具：" + (", ".join(observation["history"]) or "无"),
            "可选工具：",
            *[key + ": " + LABELS[key] for key in allowed],
            "下一步的工具名：",
        ]
    )
    return [
        {"role": "system", "content": INSTRUCTIONS},
        {"role": "user", "content": prompt},
    ]


def compact_messages(observation, allowed):
    """Ask for a single-letter action, never insert a suggested answer."""
    from model_adapter import _validate

    _validate(observation, allowed)
    status = observation["before"]
    choices = {chr(65 + i): k for i, k in enumerate(allowed)}
    steps = [
        "需求：" + observation["spec"],
        "代码：" + (observation["source"] or "还没有读取"),
    ]
    if status is None:
        steps.append("测试：还没有运行")
    else:
        steps.append(
            "测试（金额:期望/实际）："
            + "，".join(
                f"{r['input']}:{r['expected']}/{r['actual']}" for r in status["cases"]
            )
        )
    steps.extend(k + ". " + LABELS[v] for k, v in choices.items())
    steps.append("选哪一项？只输出一个字母。")
    system = (
        "你负责代码审查。先读取代码并运行测试，缺哪项就执行哪项。"
        "之后，若代码符合需求则保持原样，否则按需求修正。不要引入额外限制。"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(steps)},
    ], choices


def presented(allowed, profile):
    if profile == "reverse" and "propose_boundary_fix" in allowed:
        return list(reversed(allowed))
    return list(allowed)


class LocalModel:
    def __init__(self, profile=None):
        self.profile = profile or os.environ.get("TASKPROOF_PROFILE", "compact")
        if self.profile not in {"compact", "reverse", "names"}:
            raise ValueError("TASKPROOF_PROFILE 必须为 compact、reverse 或 names")
        path = os.getenv("TASKPROOF_GGUF")
        if not path or not Path(path).is_file() or Path(path).suffix.lower() != ".gguf":
            raise ValueError("本地模式需要设置 TASKPROOF_GGUF 为已有的指令模型文件。")
        try:
            import llama_cpp
        except (ImportError, OSError):
            raise RuntimeError("本地模式需要可用的 llama-cpp-python。") from None
        self.engine = llama_cpp
        with open(path, "rb") as f:
            fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
        self.info = {
            "name": Path(path).name,
            "sha256": fingerprint,
            "engine": "llama-cpp-python " + llama_cpp.__version__,
            "profile": self.profile,
            "seed": 42,
            "temperature": 0,
            "context": 2048,
        }
        self.llm = llama_cpp.Llama(
            model_path=path,
            n_ctx=2048,
            n_threads=4,
            n_threads_batch=4,
            n_gpu_layers=0,
            seed=42,
            verbose=False,
        )

    def close(self):
        self.llm.close()

    def decide(self, observation, allowed):
        if self.profile != "names":
            # Only change presentation of the last menu: no gold labels or host hints.
            ordered = presented(allowed, self.profile)
            messages, mapping = compact_messages(observation, ordered)
        else:
            messages = messages_for(observation, allowed)
            mapping = {k: k for k in allowed}
        grammar = self.engine.LlamaGrammar.from_string(
            "root ::= " + " | ".join(json.dumps(key) for key in mapping), verbose=False
        )
        result = self.llm.create_chat_completion(
            messages=messages,
            grammar=grammar,
            temperature=0,
            max_tokens=24,
            seed=42,
            repeat_penalty=1.0,
            stream=False,
        )
        response = result["choices"][0]
        selected = response["message"]["content"]
        if response["finish_reason"] != "stop" or selected not in mapping:
            raise RuntimeError("模型未完整选择合法工具；没有调用默认动作。")
        usage = result.get("usage") or {}
        return mapping[selected], {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "raw_choice": selected,
            "presented": list(mapping.values()),
            "input_digest": hashlib.sha256(
                json.dumps(messages, ensure_ascii=False).encode("utf8")
            ).hexdigest(),
        }
