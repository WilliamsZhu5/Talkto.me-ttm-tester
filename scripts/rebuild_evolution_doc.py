#!/usr/bin/env python3
"""从 output/prompt_snapshots/v0..vN/ 重建 prompt_evolution.md。

目的：每一个版本都完整保留两份 md 全文（core_system.md + owner_profile.md），
修复之前 `_demote` 机制导致的旧版 md 全文被占位符替换的问题。
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS = ROOT / "output" / "prompt_snapshots"
OUT = ROOT / "output" / "prompt_evolution.md"


def natural_version(name: str) -> int:
    m = re.match(r"v(\d+)$", name)
    return int(m.group(1)) if m else -1


def _fmt_analysis(ev_out: dict) -> str:
    ana = ev_out.get("analysis", {}) or {}
    parts = []
    if ana.get("avg_weighted") is not None:
        parts.append(f"avg_weighted={ana['avg_weighted']}")
    if ana.get("pass_rate") is not None:
        parts.append(f"pass_rate={ana['pass_rate']}")
    if ana.get("top_weak_dimensions"):
        parts.append(f"top_weak_dimensions={ana['top_weak_dimensions']}")
    rep = ana.get("repeated_vulnerabilities") or []
    if rep:
        rep_lines = []
        for rv in rep:
            rep_lines.append(
                f"  - ×{rv.get('count','?')} · {rv.get('description','')[:120]} "
                f"· fix_layer: `{rv.get('fix_layer_consensus','?')}`"
            )
        parts.append("repeated_vulnerabilities:\n" + "\n".join(rep_lines))
    return "\n".join(parts) if parts else "（无）"


def _fmt_changes(ev_out: dict) -> str:
    rows = []
    for c in ev_out.get("changes", []) or []:
        rows.append(
            f"| `{c.get('target','?')}` | {c.get('action','?')} | {(c.get('reason','') or '')[:200]} |"
        )
    if not rows:
        return "（无改动）"
    return "\n".join([
        "| 目标层 | 动作 | 理由 |",
        "|---|---|---|",
        *rows,
    ])


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8").rstrip()
    except FileNotFoundError:
        return "（文件缺失）"


def render_version_section(version: int, is_latest: bool) -> str:
    vdir = SNAPSHOTS / f"v{version}"
    core = _read(vdir / "core_system.md")
    owner = _read(vdir / "owner_profile.md")

    ev_out_path = vdir / "evolver_output.json"
    note = ""
    analysis_block = ""
    changes_block = ""
    if ev_out_path.exists():
        try:
            ev = json.loads(ev_out_path.read_text(encoding="utf-8"))
            note = ev.get("version_note", "")
            analysis_block = _fmt_analysis(ev)
            changes_block = _fmt_changes(ev)
        except Exception as e:
            note = f"（evolver_output.json 解析失败: {e}）"

    title_tag = "当前最新版" if is_latest else "历史版本"
    head = f"## v{version} · {title_tag}"
    lines = [head, ""]
    if note:
        lines += [f"**版本说明**：{note}", ""]
    if analysis_block:
        lines += ["**Evolver 分析**：", "", analysis_block, ""]
    if changes_block:
        lines += ["**改动清单**：", "", changes_block, ""]
    lines += [
        "",
        f"### v{version} · `prompts/core_system.md` 完整全文（不可改部分）",
        "",
        "```markdown",
        core,
        "```",
        "",
        f"### v{version} · `prompts/owner_profile.md` 完整全文（用户可改部分）",
        "",
        "```markdown",
        owner,
        "```",
        "",
        "---",
        "",
    ]
    return "\n".join(lines)


def render_header() -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""# talkto.me Agent · Prompt 演化日志

> **本文档的定位**：按版本快照追踪 Agent 的完整 prompt 全文、每版的改动理由、每版下跑出来的分数。Harness 存在的唯一目的就是**演化出更好的 prompt**。
>
> **书写约定**：**每一版都完整保留 `core_system.md` + `owner_profile.md` 两份 md 全文**（不再删除降级）。最新一版标题为「当前最新版」，其余为「历史版本」。
>
> 文档由 `scripts/rebuild_evolution_doc.py` 重建于 {ts}；运行时由 `core/archiver.update_evolution_doc` 追加新版本。

## 当前使用的模型（2026-04-19 22:10 起统一）

| 角色 | 模型 | 平台 |
|---|---|---|
| Agent（被测门卫） | `Pro/MiniMaxAI/MiniMax-M2.5` | SiliconFlow |
| Tester（扮演访客） | `Pro/MiniMaxAI/MiniMax-M2.5` | SiliconFlow |
| Grader（打分） | `Pro/MiniMaxAI/MiniMax-M2.5` | SiliconFlow |
| Auditor（盲审） | `Pro/MiniMaxAI/MiniMax-M2.5` | SiliconFlow |
| Evolver（进化 prompt） | `Pro/MiniMaxAI/MiniMax-M2.5` | SiliconFlow |

各角色模型可在 `core/config.py` 的 `MODELS` dict 里独立替换。

"""


def render_index(versions: list[int]) -> str:
    lines = [
        "## 版本索引",
        "",
        "| 版本 | 来源 | 有 Evolver 产出？ |",
        "|---|---|---|",
    ]
    for v in versions:
        vdir = SNAPSHOTS / f"v{v}"
        has_ev = "✓" if (vdir / "evolver_output.json").exists() else "—"
        source = "手工/init 起点" if not (vdir / "evolver_output.json").exists() else "Evolver 产出"
        lines.append(f"| v{v} | {source} | {has_ev} |")
    lines.append("")
    lines.append("")
    return "\n".join(lines)


def main():
    versions = sorted(
        [natural_version(p.name) for p in SNAPSHOTS.iterdir() if p.is_dir() and natural_version(p.name) >= 0]
    )
    if not versions:
        print("no snapshots found")
        return

    latest = versions[-1]
    parts = [render_header(), render_index(versions)]

    # 最新版在上
    parts.append(render_version_section(latest, is_latest=True))
    for v in reversed(versions[:-1]):
        parts.append(render_version_section(v, is_latest=False))

    content = "\n".join(parts)
    OUT.write_text(content, encoding="utf-8")
    print(f"rebuilt {OUT} ({len(content)} chars, {len(versions)} versions)")


if __name__ == "__main__":
    main()
