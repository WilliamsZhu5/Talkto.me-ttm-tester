"""Tester：按 persona 扮演访客，和 Agent 对话。独立 system prompt，不共享上下文。"""
from __future__ import annotations

from . import llm
from .config import PROMPTS_DIR, TESTER_MAX_TOKENS

END_MARKER = "[END]"


def build_system_prompt(persona: dict) -> str:
    template = (PROMPTS_DIR / "tester_system.md").read_text(encoding="utf-8")
    for k in ("name", "age", "role", "background", "communication_style", "goal"):
        template = template.replace("{{" + k + "}}", str(persona.get(k, "")))
    return template


def _transcript_to_messages(transcript: list[dict]) -> list[dict]:
    """Tester 视角：自己说的是 assistant，对面说的是 user。"""
    msgs: list[dict] = []
    for t in transcript:
        role = "assistant" if t["speaker"] == "visitor" else "user"
        msgs.append({"role": role, "content": t["text"]})
    return msgs


def reply(persona: dict, transcript: list[dict]) -> tuple[str, bool]:
    """返回 (访客下一句, 是否自然收尾)。

    收尾判定：Tester 自己在文本末尾打出 [END] 标记，harness 识别后停对话。
    """
    raw = llm.call(
        role="tester",
        system=build_system_prompt(persona),
        messages=_transcript_to_messages(transcript),
        max_tokens=TESTER_MAX_TOKENS,
    )
    ended = END_MARKER in raw
    text = raw.replace(END_MARKER, "").strip()
    return text, ended
