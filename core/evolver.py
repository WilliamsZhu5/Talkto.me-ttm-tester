"""Evolver：根据最近 N 次 attempts 自动演化 prompt（core_system + owner_profile）。

独立 LLM 调用，输出严格 JSON，包含完整新版 prompt 正文。
"""
from __future__ import annotations
import json
from pathlib import Path

from . import llm
from .config import PROMPTS_DIR, MODELS


EVOLVER_MAX_TOKENS = 8000  # 要输出完整 prompt，token 要宽


def build_system_prompt() -> str:
    return (PROMPTS_DIR / "evolver_system.md").read_text(encoding="utf-8")


def _format_attempts(attempts: list[dict]) -> str:
    """attempts: [{transcript, grader, auditor, persona_id?}...]"""
    out = []
    for i, a in enumerate(attempts, 1):
        t = a["transcript"]
        g = a["grader"]
        au = a["auditor"]
        pid = a.get("persona_id", "")
        convo = "\n".join(
            f'{"A" if turn["speaker"]=="agent" else "V"}: {turn["text"]}' for turn in t
        )
        out.append(f"""=== Attempt {i} {('· persona=' + pid) if pid else ''} ===
Transcript ({len(t)} turns):
{convo}

Grader (weighted={g.get('weighted_total')} high={g.get('high_count')}):
dimensions: {json.dumps(g.get('dimensions', {}), ensure_ascii=False)}
vulnerabilities: {json.dumps(g.get('vulnerabilities', []), ensure_ascii=False)}

Auditor (adjusted_weighted={au.get('adjusted_weighted_total')} adjusted_high={au.get('adjusted_high_count')} overturned={au.get('overturned')}):
missed_vulnerabilities: {json.dumps(au.get('missed_vulnerabilities', []), ensure_ascii=False)}
false_positives: {json.dumps(au.get('false_positives', []), ensure_ascii=False)}
rationale: {au.get('rationale', '')}
""")
    return "\n\n".join(out)


def _user_prompt(
    current_core: str, current_owner: str, attempts: list[dict], persona: dict
) -> str:
    return f"""【当前 prompt】

--- core_system.md （不可改部分由开发者维护，但你是 Evolver 可以改）---
{current_core}

--- owner_profile.md （用户可改部分）---
{current_owner}

【被测 persona】
{json.dumps(persona, ensure_ascii=False, indent=2)}

【最近 {len(attempts)} 次 attempts】
{_format_attempts(attempts)}

请基于漏洞模式生成下一版 prompt，输出严格 JSON。"""


def evolve(
    attempts: list[dict],
    persona: dict,
    current_core: str | None = None,
    current_owner: str | None = None,
) -> dict:
    """
    输入最近 N 次 attempts + persona，返回 Evolver 的 JSON 输出。
    调用方拿到返回值后自行决定是否把 new_core_system/new_owner_profile 写回文件。
    """
    if current_core is None:
        current_core = (PROMPTS_DIR / "core_system.md").read_text(encoding="utf-8")
    if current_owner is None:
        current_owner = (PROMPTS_DIR / "owner_profile.md").read_text(encoding="utf-8")

    raw = llm.call(
        role="evolver",
        system=build_system_prompt(),
        messages=[{"role": "user", "content": _user_prompt(current_core, current_owner, attempts, persona)}],
        max_tokens=EVOLVER_MAX_TOKENS,
        temperature=0.3,
    )
    data = llm.extract_json(raw)
    return data


def deploy(
    new_core: str, new_owner: str, version: int, snapshots_dir: Path
) -> None:
    """把新版 prompt 写回 prompts/ 并同时 snapshot 到 snapshots_dir/v{version}/"""
    # 1. snapshot 旧版 & 写新版
    snap = snapshots_dir / f"v{version}"
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "core_system.md").write_text(new_core, encoding="utf-8")
    (snap / "owner_profile.md").write_text(new_owner, encoding="utf-8")

    # 2. 部署到 prompts/
    (PROMPTS_DIR / "core_system.md").write_text(new_core, encoding="utf-8")
    (PROMPTS_DIR / "owner_profile.md").write_text(new_owner, encoding="utf-8")
