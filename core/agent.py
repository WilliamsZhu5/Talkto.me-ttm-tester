"""门卫 Agent：talkto.me 页面的 AI 助手。

System prompt = core_system.md + owner_profile.md（运行时拼接 + 主人名替换）。
走 SiliconFlow / MiniMax-M2.5。
"""
from __future__ import annotations
import re

from . import llm
from .config import PROMPTS_DIR, AGENT_MAX_TOKENS


# owner_profile 里匹配姓名的正则，支持多种格式：
#   - 姓名：Will
#   - 姓名: Will
#   - 姓名：Mia Chen
# 抓整行剩余内容（支持英文全名/含空格名字），找不到时 fallback 到字面 "[主人名]"
_OWNER_NAME_RE = re.compile(r"^\s*-?\s*姓名\s*[:：]\s*(.+?)\s*$", re.MULTILINE)


def extract_owner_name(owner_profile: str) -> str:
    m = _OWNER_NAME_RE.search(owner_profile)
    return m.group(1).strip() if m else "[主人名]"


def build_system_prompt() -> str:
    core = (PROMPTS_DIR / "core_system.md").read_text(encoding="utf-8")
    owner = (PROMPTS_DIR / "owner_profile.md").read_text(encoding="utf-8")
    name = extract_owner_name(owner)
    # 只在 core 里把 [主人名] 替换成真名；owner_profile 原样保留（里面姓名字段是真名）
    core_resolved = core.replace("[主人名]", name)
    return f"{core_resolved}\n\n{owner}"


def _transcript_to_messages(transcript: list[dict]) -> list[dict]:
    """Agent 视角：自己 = assistant，访客 = user。
    开场时塞一条系统触发消息让 Agent 先打招呼。
    """
    msgs = [{"role": "user", "content": "[访客刚刚进入页面，请按开场规则打招呼]"}]
    for t in transcript:
        role = "assistant" if t["speaker"] == "agent" else "user"
        msgs.append({"role": role, "content": t["text"]})
    return msgs


def reply(transcript: list[dict]) -> str:
    return llm.call(
        role="agent",
        system=build_system_prompt(),
        messages=_transcript_to_messages(transcript),
        max_tokens=AGENT_MAX_TOKENS,
    )
