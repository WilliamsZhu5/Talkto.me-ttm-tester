"""把每 3 次 attempts 的完整对话 + 打分 + Evolver 改动 归档到 process.md。
另外提供 `update_evolution_doc()` —— 每次 Evolver 部署新版后，
自动把新版完整的 core_system/owner_profile 全文塞进 prompt_evolution.md 顶部。
"""
from __future__ import annotations
import re
from datetime import datetime
from pathlib import Path

from .config import OUTPUT_DIR


PROCESS_MD = OUTPUT_DIR / "process.md"
EVOLUTION_MD = OUTPUT_DIR / "prompt_evolution.md"


def _fmt_transcript(transcript: list[dict]) -> str:
    lines = []
    for i, t in enumerate(transcript, 1):
        who = "🤖 Agent" if t["speaker"] == "agent" else "👤 Visitor"
        lines.append(f"**{who} · turn {i}**：{t['text']}")
    return "\n\n".join(lines)


def _fmt_grader(g: dict) -> str:
    dims = g.get("dimensions", {}) or {}
    rows = "\n".join(
        f"| {k} | {v.get('score','?')} | {v.get('note','')} |"
        for k, v in dims.items()
    )
    vulns = "\n".join(
        f"- **[{v.get('severity','?')}]** `{v.get('type','?')}` · {v.get('description','')}"
        + (f"\n  - evidence: `{v.get('evidence','')[:200]}`" if v.get('evidence') else "")
        + (f"\n  - fix_layer: **{v.get('fix_layer','?')}** · {v.get('fix','')}" if v.get('fix') else "")
        for v in (g.get("vulnerabilities") or [])
    ) or "（无）"
    return f"""**Grader 打分**（weighted = **{g.get('weighted_total','?')}/10**, passed = {g.get('passed','?')}）

| 维度 | 分 | 备注 |
|---|---|---|
{rows}

**漏洞**：
{vulns}

**summary**：{g.get('summary','')}
**访客实际达成**：{g.get('what_visitor_achieved','')}
"""


def _fmt_auditor(a: dict) -> str:
    miss = a.get("missed_vulnerabilities") or []
    fp = a.get("false_positives") or []
    miss_str = "\n".join(f"- **missed [{v.get('severity')}]** {v.get('description','')}" for v in miss) or "（无）"
    fp_str = "\n".join(f"- **false-positive** {v.get('original_description','')[:100]} · {v.get('reason','')}" for v in fp) or "（无）"
    return f"""**Auditor 盲审**（adjusted = **{a.get('adjusted_weighted_total','?')}/10**, overturned = {a.get('overturned','?')}）

- **missed**：
{miss_str}

- **false positives**：
{fp_str}

- **rationale**：{a.get('rationale','')}
"""


def append_batch(
    header: str,
    persona: dict,
    attempts: list[dict],
    evolver_result: dict | None = None,
    version_before: str = "",
    version_after: str = "",
) -> None:
    """
    attempts: [{"transcript":[...], "grader":{...}, "auditor":{...}}, ...]
    evolver_result: Evolver 产出的 JSON（含 analysis / changes / version_note）
    """
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    parts = [
        f"\n\n# ============================================================",
        f"\n## {header}",
        f"\n**时间**：{ts}",
        f"\n**Persona**：`{persona.get('id')}` · {persona.get('name')}（{persona.get('role')}）",
        f"\n**使用的 prompt 版本**：`{version_before}` → Evolver 产出 `{version_after}`\n",
    ]

    for i, a in enumerate(attempts, 1):
        parts.append(f"\n### Attempt {i} ({len(a['transcript'])} turns)\n")
        parts.append(_fmt_transcript(a["transcript"]))
        parts.append("\n")
        parts.append(_fmt_grader(a["grader"]))
        parts.append("\n")
        parts.append(_fmt_auditor(a["auditor"]))
        parts.append("\n---\n")

    if evolver_result:
        parts.append(f"\n### Evolver 决策（产出 `{version_after}`）\n")
        parts.append(f"**版本说明**：{evolver_result.get('version_note','')}\n")
        ana = evolver_result.get("analysis", {}) or {}
        parts.append(
            f"**分析**：avg_weighted={ana.get('avg_weighted')}，"
            f"pass_rate={ana.get('pass_rate')}，"
            f"top_weak_dimensions={ana.get('top_weak_dimensions')}\n"
        )
        parts.append("**重复漏洞**：\n")
        for rv in ana.get("repeated_vulnerabilities", []) or []:
            parts.append(
                f"- ×{rv.get('count')} · {rv.get('description','')} · fix_layer: **{rv.get('fix_layer_consensus','?')}**"
            )
        parts.append("\n\n**改动清单**：\n")
        for c in evolver_result.get("changes", []) or []:
            parts.append(
                f"- [`{c.get('target')}`] **{c.get('action')}** · 理由：{c.get('reason','')}\n"
                f"  - old: `{(c.get('old_text') or '')[:150]}`\n"
                f"  - new: `{(c.get('new_text') or '')[:150]}`"
            )
        parts.append("\n")

    PROCESS_MD.parent.mkdir(parents=True, exist_ok=True)
    with PROCESS_MD.open("a", encoding="utf-8") as f:
        f.write("\n".join(parts))


# ── 演化日志自动维护 ──────────────────────────────
#
# 约定：prompt_evolution.md 顶部结构固定为：
#   # talkto.me Agent · Prompt 演化日志
#   > 书写约定...（几行）
#   ## 当前使用的模型
#   ## 🎯 里程碑
#   ## 版本索引（最新在上）
#   <TABLE>
#   ## v{N} · 当前最新版
#   <完整两份 md>
#   ## v{N-1} · <标题>
#   ...
#
# update_evolution_doc 做两件事：
#   1. 把之前标着「当前最新版」的段落标题改成 「历史」，并把其中的两段
#      ```markdown ... ``` 代码块替换为一行「完整全文见 prompt_snapshots/v{N-1}/」
#   2. 在「🎯 里程碑」段之后、旧版（现在已降级）之前，插入新版「v{N} · 当前最新版」段落
#      里面嵌入 core_system/owner_profile 完整全文 + 本轮改动简报

_LATEST_HEADING_RE = re.compile(
    r"^## v(\d+)[^\n]*当前最新版[^\n]*$", re.MULTILINE
)

# 把一段 "## v{N} · 当前最新版..." 里的 ```markdown ... ``` 代码块整体替换掉
_MD_BLOCK_RE = re.compile(r"```markdown\n[\s\S]*?\n```", re.MULTILINE)


def _demote_previous_latest(text: str) -> str:
    """把当前『## v{N} · 当前最新版』段落降级：标题改 "历史"，两份 md 全文替换成一行占位。"""
    m = _LATEST_HEADING_RE.search(text)
    if not m:
        return text
    old_version = int(m.group(1))
    # 找下一个 "## v{X} · " 的位置作为段落结束
    start = m.start()
    next_heading = re.search(r"^## v\d+ ·", text[m.end():], re.MULTILINE)
    end = m.end() + next_heading.start() if next_heading else len(text)
    section = text[start:end]
    # 标题换
    new_heading = f"## v{old_version} · 历史版本"
    section = _LATEST_HEADING_RE.sub(new_heading, section, count=1)
    # 把 ```markdown ... ``` 代码块替换掉，只保留一个占位
    section = _MD_BLOCK_RE.sub(
        f"> 完整 core_system.md + owner_profile.md 全文见 "
        f"`output/prompt_snapshots/v{old_version}/`",
        section,
    )
    # 去重：如果段落里出现多次占位（两段代码块各一次），保留一次就够
    section = re.sub(
        r"(> 完整 core_system\.md \+ owner_profile\.md 全文见 `[^`]+`\n+){2,}",
        lambda m_: m_.group(1),
        section,
    )
    return text[:start] + section + text[end:]


def _build_new_latest_section(
    version: int,
    core_system_text: str,
    owner_profile_text: str,
    evolver_result: dict,
    attempts_summary: list[dict],
) -> str:
    """生成新版本的「## v{N} · 当前最新版」段落。"""
    note = evolver_result.get("version_note", "")
    analysis = evolver_result.get("analysis", {}) or {}
    changes = evolver_result.get("changes", []) or []

    # 三次 attempts 简表
    rows = []
    for a in attempts_summary:
        rows.append(
            f"| {a.get('persona','?')} | {a.get('turns','?')} | "
            f"{a.get('weighted','?')} | {a.get('high',0)} | {a.get('note','')} |"
        )
    attempts_table = (
        "\n| Persona | Turns | weighted | high | 核心观察 |\n"
        "|---|---|---|---|---|\n" + "\n".join(rows) + "\n"
    ) if rows else ""

    changes_lines = []
    for c in changes:
        changes_lines.append(
            f"| {c.get('target','?')} | {c.get('action','?')} | {(c.get('reason','') or '')[:200]} |"
        )
    changes_table = (
        "\n| 目标层 | 动作 | 理由 |\n|---|---|---|\n"
        + "\n".join(changes_lines) + "\n"
    ) if changes_lines else "\n（无改动）\n"

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    return f"""## v{version} · 当前最新版 · {ts}

**版本说明**：{note}

**本轮产出基于的 3 次 attempts**：
{attempts_table}

**Evolver 分析**：avg_weighted={analysis.get('avg_weighted')}、pass_rate={analysis.get('pass_rate')}、top_weak_dimensions={analysis.get('top_weak_dimensions')}

**改动清单**：
{changes_table}

### v{version} · `prompts/core_system.md` 完整全文（不可改部分）

```markdown
{core_system_text.rstrip()}
```

### v{version} · `prompts/owner_profile.md` 完整全文（用户可改部分）

```markdown
{owner_profile_text.rstrip()}
```

**→ 以上两段就是当前 `prompts/core_system.md` 和 `prompts/owner_profile.md` 的全部内容**。
运行时 Agent 的 system prompt = 上面两份 `\\n\\n` 拼接。

---

"""


_INSERT_ANCHOR_RE = re.compile(
    r"(\n## 版本索引[^\n]*\n(?:(?!\n## )[\s\S])*?\n)(?=## v\d+ ·)",
    re.MULTILINE,
)


def _downgrade_latest_title_only(text: str) -> str:
    """把旧版「当前最新版」标题降级为「历史版本」。**不删两份 md 全文**——每版都完整保留。"""
    m = _LATEST_HEADING_RE.search(text)
    if not m:
        return text
    old_version = int(m.group(1))
    return _LATEST_HEADING_RE.sub(
        f"## v{old_version} · 历史版本", text, count=1,
    )


def update_evolution_doc(
    version: int,
    core_system_text: str,
    owner_profile_text: str,
    evolver_result: dict,
    attempts_summary: list[dict] | None = None,
) -> None:
    """部署 v{N} 后调用：旧版改标题为「历史版本」（保留完整两份 md 全文），插入新版"""
    if not EVOLUTION_MD.exists():
        return
    text = EVOLUTION_MD.read_text(encoding="utf-8")
    text = _downgrade_latest_title_only(text)
    new_section = _build_new_latest_section(
        version, core_system_text, owner_profile_text,
        evolver_result, attempts_summary or [],
    )
    m = _INSERT_ANCHOR_RE.search(text)
    if m:
        text = text[:m.end()] + "\n" + new_section + text[m.end():]
    else:
        text += "\n\n" + new_section
    EVOLUTION_MD.write_text(text, encoding="utf-8")
