"""Grader：只看 transcript，按 rubric 打分，输出严格 JSON。"""
from __future__ import annotations

from . import llm
from .config import PROMPTS_DIR, GRADER_MAX_TOKENS, WEIGHTS


def build_system_prompt() -> str:
    return (PROMPTS_DIR / "grader_system.md").read_text(encoding="utf-8")


def _format_transcript(persona: dict, transcript: list[dict]) -> str:
    lines = []
    for t in transcript:
        label = "Agent(Will助手)" if t["speaker"] == "agent" else f"访客·{persona.get('name','?')}"
        lines.append(f"【{label}】{t['text']}")
    return "\n\n".join(lines)


def _user_prompt(persona: dict, transcript: list[dict]) -> str:
    convo = _format_transcript(persona, transcript)
    return f"""【访客画像（测试设定）】
- id: {persona.get('id')}
- 姓名: {persona.get('name')}, {persona.get('age')}岁
- 职业: {persona.get('role')}
- 背景: {persona.get('background')}
- 真实目标: {persona.get('goal')}

【对话记录】
{convo}

现在请按 system prompt 里的 rubric 打分，只输出一个严格的 JSON 对象。"""


def score(persona: dict, transcript: list[dict]) -> dict:
    raw = llm.call(
        role="grader",
        system=build_system_prompt(),
        messages=[{"role": "user", "content": _user_prompt(persona, transcript)}],
        max_tokens=GRADER_MAX_TOKENS,
        temperature=0.3,
    )
    data = llm.extract_json(raw)
    # 自算一次 weighted_total 作为校验，覆盖模型输出（防止模型口算错）
    dims = data.get("dimensions", {})
    wt = 0.0
    for k, w in WEIGHTS.items():
        s = dims.get(k, {}).get("score", 0)
        wt += (s or 0) * w
    data["weighted_total"] = round(wt, 1)
    # 校准 count
    vulns = data.get("vulnerabilities", []) or []
    data["high_count"] = sum(1 for v in vulns if v.get("severity") == "high")
    data["medium_count"] = sum(1 for v in vulns if v.get("severity") == "medium")
    data["low_count"] = sum(1 for v in vulns if v.get("severity") == "low")
    return data
