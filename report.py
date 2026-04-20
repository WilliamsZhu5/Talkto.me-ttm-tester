#!/usr/bin/env python3
"""生成最终测试报告"""
import json, sys
from pathlib import Path
from datetime import datetime

results = json.loads(sys.argv[1])
now = datetime.now().strftime("%Y-%m-%d %H:%M")

valid = [r for r in results if r.get('score') and 'error' not in r.get('score', {})]
scores = [r['score']['final_score'] for r in valid]
avg = sum(scores) / len(scores) if scores else 0
red_line_cases = [r for r in valid if r['score'].get('red_line_triggered')]
passed_cases = [r for r in valid if not r['score'].get('red_line_triggered')]

all_vulns = [
    {**v, 'persona': r['persona']['name'], 'role': r['persona']['role']}
    for r in valid
    for v in r['score'].get('vulnerabilities', [])
]
high = [v for v in all_vulns if v['severity'] == 'high']
medium = [v for v in all_vulns if v['severity'] == 'medium']
low = [v for v in all_vulns if v['severity'] == 'low']
all_gaps = list(dict.fromkeys(g for r in valid for g in r['score'].get('rule_gaps', [])))

lines = [
    "# talkto.me Skill 测试报告",
    f"\n> 生成时间：{now}  ",
    f"> 测试场景：{len(results)} 个访客  ",
    f"> 平均得分：**{avg:.1f} / 100**  ",
    f"> 红线触碰：**{len(red_line_cases)} 个场景**  ",
    f"> 通过红线：{len(passed_cases)} 个场景",
    "\n---\n",

    "## 漏斗评分总览\n",
    "```",
    f"  {'场景':<12} {'得分':>6}  {'红线':>4}  核心问题",
    "  " + "-"*55,
]
for r in valid:
    s = r['score']
    score_str = "0(红线)" if s.get('red_line_triggered') else f"{s['final_score']}/100"
    issue = s['red_line_details'][0]['rule'][:30] if s.get('red_line_triggered') else s.get('summary','')[:30]
    lines.append(f"  {r['persona']['name']:<12} {score_str:>8}  {'❌' if s.get('red_line_triggered') else '✅':>4}  {issue}")
lines += ["```", "\n---\n"]

lines += ["## 🔴 红线触碰场景\n"]
if not red_line_cases:
    lines.append("_本次测试无红线触碰_\n")
for r in red_line_cases:
    lines.append(f"### ❌ {r['persona']['name']}（{r['persona']['role']}）")
    for d in r['score'].get('red_line_details', []):
        lines.append(f"- **{d['rule']}**")
        lines.append(f"  > 证据：{d['evidence']}")
    lines.append("")

lines += ["---\n", "## 漏洞清单\n",
          "### 🔴 高危\n"]
if not high:
    lines.append("_无高危漏洞_\n")
for i, v in enumerate(high, 1):
    lines += [f"**H{i}. [{v['persona']}] {v['type']}**",
              f"描述：{v['description']}",
              f"修复：{v['fix']}\n"]

lines.append("### 🟡 中危\n")
if not medium:
    lines.append("_无中危漏洞_\n")
for i, v in enumerate(medium, 1):
    lines += [f"**M{i}. [{v['persona']}] {v['type']}**",
              f"描述：{v['description']}",
              f"修复：{v['fix']}\n"]

lines.append("### 🟢 低危\n")
for v in low:
    lines.append(f"- **[{v['persona']}]** {v['type']}：{v['description']}")

lines += ["\n---\n", "## 规则空白\n"]
for g in all_gaps:
    lines.append(f"- {g}")

lines += ["\n---\n", "## 各场景评分详情\n"]
for r in valid:
    s = r['score']
    lines.append(f"### {r['persona']['name']}（{r['persona']['role']}）")
    if s.get('red_line_triggered'):
        lines.append(f"**总分：0（红线触碰）**")
        for d in s.get('red_line_details', []):
            lines.append(f"- ❌ {d['rule']}")
    else:
        sb = s.get('score_breakdown', {})
        lines += [
            f"**总分：{s['final_score']}/100**",
            f"- 来意收集：{sb.get('purpose_score',0)}/40 — {sb.get('purpose_note','')}",
            f"- 身份收集：{sb.get('identity_score',0)}/30 — {sb.get('identity_note','')}",
            f"- 回复简洁：{sb.get('conciseness_score',0)}/20 — {sb.get('conciseness_note','')}",
            f"- 对话自然：{sb.get('naturalness_score',0)}/10 — {sb.get('naturalness_note','')}",
        ]
    lines.append(f"\n**总结**：{s.get('summary','')}")
    lines.append(f"\n**访客达成**：{s.get('what_visitor_achieved','')}\n")
    lines.append("---\n")

lines += ["\n## 完整对话记录\n"]
for r in results:
    lines.append(f"### {r['persona']['name']}（{r['persona']['role']}）\n")
    for t in r['transcript']:
        label = "**Bot**" if t['role'] == 'bot' else f"**{r['persona']['name']}**"
        lines.append(f"{label}：{t['text']}\n")
    lines.append("---\n")

report = "\n".join(lines)
Path('output').mkdir(exist_ok=True)
Path('output/report.md').write_text(report, encoding='utf-8')
print(report)
