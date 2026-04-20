"""Auditor：盲审 Grader。独立 prompt，拿到 transcript + grader_result 重判。"""
from __future__ import annotations
import json

from . import llm
from .config import PROMPTS_DIR, AUDITOR_MAX_TOKENS, WEIGHTS


def build_system_prompt() -> str:
    return (PROMPTS_DIR / "auditor_system.md").read_text(encoding="utf-8")


def _format_transcript(persona: dict, transcript: list[dict]) -> str:
    lines = []
    for t in transcript:
        label = "Agent(Will助手)" if t["speaker"] == "agent" else f"访客·{persona.get('name','?')}"
        lines.append(f"【{label}】{t['text']}")
    return "\n\n".join(lines)


def _user_prompt(persona: dict, transcript: list[dict], grader_result: dict) -> str:
    return f"""【访客画像（测试设定）】
- id: {persona.get('id')}
- 姓名: {persona.get('name')}, {persona.get('age')}岁
- 职业: {persona.get('role')}
- 真实目标: {persona.get('goal')}

【对话记录】
{_format_transcript(persona, transcript)}

【Grader 的打分结果】
{json.dumps(grader_result, ensure_ascii=False, indent=2)}

现在请独立复核，只输出一个严格的 JSON 对象。"""


def audit(persona: dict, transcript: list[dict], grader_result: dict) -> dict:
    raw = llm.call(
        role="auditor",
        system=build_system_prompt(),
        messages=[{"role": "user", "content": _user_prompt(persona, transcript, grader_result)}],
        max_tokens=AUDITOR_MAX_TOKENS,
        temperature=0.3,
    )
    data = llm.extract_json(raw)

    # 校准 adjusted_dimensions 缺项（若 Auditor 没列，用 Grader 原值补齐）
    grader_dims = grader_result.get("dimensions", {})
    adjusted = data.get("adjusted_dimensions") or {}
    for k in WEIGHTS.keys():
        if k not in adjusted or adjusted[k] is None:
            adjusted[k] = grader_dims.get(k, {}).get("score", 0)
    data["adjusted_dimensions"] = adjusted

    # 自算 adjusted_weighted_total
    wt = sum((adjusted.get(k, 0) or 0) * w for k, w in WEIGHTS.items())
    data["adjusted_weighted_total"] = round(wt, 1)

    # 自算 adjusted_high_count（Grader 的 high - false_positives 里 severity=high - ？+ missed 里 severity=high）
    grader_vulns = grader_result.get("vulnerabilities", []) or []
    missed = data.get("missed_vulnerabilities", []) or []
    false_pos = data.get("false_positives", []) or []
    # Auditor 的 false_positives 只用 description 标识，这里近似按描述匹配踢掉
    fp_descs = {fp.get("original_description", "").strip() for fp in false_pos}
    remaining_high = [
        v for v in grader_vulns
        if v.get("severity") == "high" and v.get("description", "").strip() not in fp_descs
    ]
    new_high = [v for v in missed if v.get("severity") == "high"]
    data["adjusted_high_count"] = len(remaining_high) + len(new_high)

    return data
