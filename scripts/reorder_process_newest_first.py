#!/usr/bin/env python3
"""把 output/process.md 的段落按"最新在顶"重排。

- 保留开头的 # 标题 + TOC + 说明（第一个 ## 记录段之前的所有内容）
- 按"结束版本号"作为主键排序（越大越新），同版本号按原始出现顺序
- 重新生成 TOC
"""
from __future__ import annotations
import re
from pathlib import Path

P = Path(__file__).resolve().parent.parent / "output" / "process.md"


# 提取段落的"结束版本号"用于排序（数字越大越新）
# 规则：
#   - 标题含 "v{N} → v{M}" 或 "vN→vM"：取 M
#   - 标题含 "→ v{N}"：取 N
#   - Round 0 → 0，Round 1 → 1（按 Round 顺序作微调），Round 2 → 3（结束在 v3）
#   - 其他：返回极大值（保底防漏）
def _end_version(heading: str) -> float:
    # "v{N} → v{M}" or "v{N}→v{M}"
    m = re.search(r"v(\d+)\s*→\s*v(\d+)", heading)
    if m:
        return float(m.group(2))
    m = re.search(r"→\s*v(\d+)", heading)
    if m:
        return float(m.group(1))
    if "Round 0" in heading:
        return -0.3
    if "Round 1" in heading:
        return -0.2
    if "Round 2" in heading:
        return 3.0       # Round 2 跑完产出 v3
    if "人工分析" in heading:
        m = re.search(r"v(\d+)", heading)
        return float(m.group(1)) + 0.5 if m else -1
    return -100


def main():
    text = P.read_text(encoding="utf-8")
    lines = text.split("\n")

    # 找到第一个记录段（跳过 "## 📚 目录" 段）
    first_record_start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and not line.startswith("## 📚"):
            back = i
            while back > 0 and lines[back - 1].strip() == "":
                back -= 1
            if back > 0 and lines[back - 1].startswith("# ========"):
                back -= 1
            first_record_start = back
            break

    if first_record_start is None:
        print("找不到记录段")
        return

    head_lines = lines[:first_record_start]
    body_lines = lines[first_record_start:]

    # 切段
    sections: list[list[str]] = []
    cur: list[str] = []
    for line in body_lines:
        if (line.startswith("# ==========") or line.startswith("## ")) and cur:
            if any(l.startswith("## ") for l in cur):
                sections.append(cur)
                cur = [line]
            else:
                cur.append(line)
        else:
            cur.append(line)
    if cur:
        sections.append(cur)

    # 为每段提取主标题 + 排序 key
    def _section_heading(sec: list[str]) -> str:
        for l in sec:
            m = re.match(r"^## (.+)$", l)
            if m and not l.startswith("## 📚"):
                return m.group(1).strip()
        return ""

    indexed = [
        (_end_version(_section_heading(s)), i, s) for i, s in enumerate(sections)
    ]
    # 按 version DESC 排，同 version 按原序（i ASC 保持稳定）
    indexed.sort(key=lambda x: (-x[0], x[1]))
    sorted_sections = [s for _, _, s in indexed]

    # 新 TOC
    headings = [_section_heading(s) for s in sorted_sections]

    toc_lines = [
        "## 📚 本文档目录（**按时间倒序**，最新在最上）",
        "",
        f"本文档共 **{len(headings)}** 个记录段，**顶部是最新**，越往下越旧。",
        "",
    ]
    for i, h in enumerate(headings, 1):
        if "Round" in h:
            prefix = "🔹"
        elif "autorun" in h:
            prefix = "🤖"
        elif "人工分析" in h:
            prefix = "📝"
        else:
            prefix = "🔄"
        toc_lines.append(f"{i}. {prefix} {h}")
    toc_lines.append("")
    toc_lines.append("---")
    toc_lines.append("")

    # 替换 head 里的旧 TOC
    out_head: list[str] = []
    i = 0
    replaced = False
    while i < len(head_lines):
        line = head_lines[i]
        if not replaced and line.startswith("## 📚"):
            out_head.extend(toc_lines)
            j = i + 1
            while j < len(head_lines) and head_lines[j].strip() != "---":
                j += 1
            if j < len(head_lines):
                j += 1
            i = j
            replaced = True
            continue
        out_head.append(line)
        i += 1
    if not replaced:
        new = []
        done = False
        for line in out_head:
            new.append(line)
            if not done and line.startswith("# "):
                new.append("")
                new.extend(toc_lines)
                done = True
        out_head = new

    # 输出
    out = out_head[:]
    for sec in sorted_sections:
        out.extend(sec)

    result = "\n".join(out)
    result = re.sub(r"\n{4,}", "\n\n\n", result)

    P.write_text(result, encoding="utf-8")
    print(f"rewrote {P}")
    print(f"total sections: {len(sorted_sections)}")
    print(f"newest (top):  {headings[0] if headings else '—'}")
    print(f"oldest (bottom): {headings[-1] if headings else '—'}")


if __name__ == "__main__":
    main()
