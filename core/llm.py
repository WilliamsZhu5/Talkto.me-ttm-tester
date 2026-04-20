"""LLM 客户端：走 SiliconFlow（OpenAI 兼容 API）。

每个角色（Agent / Tester / Grader / Auditor）可以独立指定 model。
key 从 .env 或 SILICONFLOW_API_KEY 环境变量读。
"""
from __future__ import annotations
import json
import os
import re
from pathlib import Path
from typing import Any

from openai import OpenAI

from .config import (
    SILICONFLOW_BASE_URL,
    SILICONFLOW_API_KEY_ENV,
    MODELS,
)

_ENV_LOADED = False


def _load_env_file() -> None:
    """朴素读 .env。简单 KEY=VALUE 格式，井号行忽略。不覆盖已有 env。"""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


_client: OpenAI | None = None

# 模块 import 时就把 .env 加载进来，避免并发下 race
_load_env_file()


import threading
_client_lock = threading.Lock()


def client() -> OpenAI:
    global _client
    # 并发下每个线程都会走 llm.call() → client()；加锁确保只初始化一次
    if _client is None:
        with _client_lock:
            if _client is None:
                _load_env_file()
                api_key = os.environ.get(SILICONFLOW_API_KEY_ENV)
                if not api_key:
                    raise RuntimeError(
                        f"{SILICONFLOW_API_KEY_ENV} 未设置（.env 或环境变量都没）"
                    )
                base = os.environ.get("SILICONFLOW_BASE_URL", SILICONFLOW_BASE_URL)
                _client = OpenAI(api_key=api_key, base_url=base, timeout=120.0, max_retries=3)
    return _client


def call(
    role: str,
    system: str,
    messages: list[dict],
    max_tokens: int,
    temperature: float = 1.0,
) -> str:
    """role ∈ {"agent","tester","grader","auditor"} → 映射到 MODELS 里的具体 model id。"""
    model = MODELS.get(role)
    if not model:
        raise ValueError(f"未知 role: {role}")
    # OpenAI 格式 messages 是 [{role: system|user|assistant, content: str}]
    full_messages = [{"role": "system", "content": system}, *messages]
    resp = client().chat.completions.create(
        model=model,
        messages=full_messages,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    text = resp.choices[0].message.content or ""
    return text.strip()


_JSON_RE = re.compile(r"\{[\s\S]*\}")


def extract_json(raw: str) -> dict[str, Any]:
    m = _JSON_RE.search(raw)
    if not m:
        raise ValueError(f"未找到 JSON: {raw[:200]}")
    try:
        return json.loads(m.group())
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON 解析失败 ({e}): {raw[:500]}") from e
