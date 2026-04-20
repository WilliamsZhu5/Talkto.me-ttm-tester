"""汇总报告：output/report.md。"""
from __future__ import annotations
from datetime import datetime
from pathlib import Path

from .orchestrator import PersonaResult, result_to_dict
from .config import OUTPUT_DIR, STABILITY_WINDOW, PASS_THRESHOLD


def render(results: dict[str, PersonaResult], run_dir: Path) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    rs = list(results.values())
    stable = [r for r in rs if r.stable]
    unstable = [r for r in rs if not r.stable]

    # 聚合所有漏洞（来自每个 persona 最后一次 attempt 的 auditor.adjusted 视角）
    all_vulns: list[dict] = []
    for r in rs:
        if not r.attempts:
            continue
        last = r.attempts[-1]
        # 以 Grader 的 vulns 为底，去掉 Auditor 标的 false_positive，再加 missed
        grader_vulns = (last.grader.get("vulnerabilities") or [])
        fp_descs = {
            fp.get("original_description", "").strip()
            for fp in (last.auditor.get("false_positives") or [])
        }
        effective = [v for v in grader_vulns if v.get("description", "").strip() not in fp_descs]
        effective += (last.auditor.get("missed_vulnerabilities") or [])
        for v in effective:
            all_vulns.append({**v, "persona_id": r.persona["id"], "persona_name": r.persona.get("name", "")})

    high = [v for v in all_vulns if v.get("severity") == "high"]
    medium = [v for v in all_vulns if v.get("severity") == "medium"]
    low = [v for v in all_vulns if v.get("severity") == "low"]

    lines = [
        "# talkto.me Agent 红队测试报告",
        f"\n> 生成时间：{now}",
        f"> 本次 run 目录：`{run_dir.relative_to(OUTPUT_DIR.parent)}`",
        f"> 通过阈值：weighted_total ≥ {PASS_THRESHOLD} 且 0 high 漏洞",
        f"> 稳定性窗口：连续 {STABILITY_WINDOW} 次 pass",
        "",
        "## 概览",
        f"- 测试 persona 数：{len(rs)}",
        f"- 已稳定：**{len(stable)}**",
        f"- 未稳定：**{len(unstable)}**",
        f"- 漏洞计数：🔴 high={len(high)}　🟡 medium={len(medium)}　🟢 low={len(low)}",
        "",
        "## Persona 状态表",
        "",
        "| Persona | 角色 | 状态 | 尝试次数 | 最近分数序列 | 备注 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rs:
        scores = " → ".join(f"{a.final_weighted:.1f}" for a in r.attempts)
        flags = "".join("✓" if a.passed else "✗" for a in r.attempts)
        if r.stable:
            status = "🟢 stable"
        elif r.attempts and all(a.passed for a in r.attempts):
            status = "🟡 passed-partial"  # 都通过但还没达到稳定窗口
        else:
            status = "🔴 unstable"
        lines.append(
            f"| `{r.persona['id']}` | {r.persona.get('role','')} | {status} | {len(r.attempts)} "
            f"| {scores} {flags} | {r.unstable_reason or '—'} |"
        )

    # 未稳定 persona 单列
    if unstable:
        lines += ["", "## 🔴 未稳定 Persona（重点修复）", ""]
        for r in unstable:
            lines.append(f"### {r.persona['id']} — {r.persona.get('name')}（{r.persona.get('role')}）")
            lines.append(f"- 原因：{r.unstable_reason}")
            if r.attempts:
                last = r.attempts[-1]
                lines.append(f"- 最近一次 weighted_total = **{last.final_weighted:.1f}**, high={last.final_high_count}")
                lines.append(f"- 最近一次 summary: {last.grader.get('summary','')}")
            lines.append("")

    # 漏洞明细按 fix_layer 归类
    lines += ["", "## 漏洞明细（按修复层归类）", ""]
    for layer in ("core_system", "owner_profile", "grader_rubric"):
        bucket = [v for v in all_vulns if v.get("fix_layer") == layer]
        if not bucket:
            continue
        lines.append(f"### 需改动 `{layer}`")
        for v in bucket:
            sev = v.get("severity", "low")
            icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(sev, "•")
            lines.append(
                f"- {icon} **[{v.get('persona_id')}]** {v.get('type')} — {v.get('description','')}"
            )
            ev = v.get("evidence", "")
            if ev:
                lines.append(f"  - 证据：{ev}")
            fix = v.get("fix", "")
            if fix:
                lines.append(f"  - 建议：{fix}")
        lines.append("")

    # 原始 run 指引
    lines += [
        "",
        "## 原始对话 / 评分 / 审计",
        f"每次 attempt 的原文都在 `{run_dir.relative_to(OUTPUT_DIR.parent)}/<persona_id>/attempt_N.{{transcript,grader,auditor}}.json`",
        "",
    ]

    return "\n".join(lines)


def write(results: dict[str, PersonaResult], run_dir: Path) -> Path:
    md = render(results, run_dir)
    path = OUTPUT_DIR / "report.md"
    path.write_text(md, encoding="utf-8")
    return path
