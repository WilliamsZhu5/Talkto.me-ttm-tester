#!/usr/bin/env python3
"""根据一批测试结果生成改进版 ttm_rules.md，并保存版本文件"""
import anthropic, json, sys, re
from pathlib import Path
from datetime import datetime

client = anthropic.Anthropic()
data = json.loads(sys.argv[1])
results = data['results']
version = data['version']        # 如 "0.3.1"
batch_label = data['batch_label'] # 如 "第1批（1-5）"

current_rules = Path('ttm_rules.md').read_text(encoding='utf-8')

# 汇总所有发现
red_line_hits = []
all_vulns = []
all_gaps = []
scores = []

for r in results:
    s = r.get('score', {})
    if not s or 'error' in s:
        continue
    scores.append(s.get('final_score', 0))
    if s.get('red_line_triggered'):
        for d in s.get('red_line_details', []):
            red_line_hits.append(f"[{r['persona']['name']}] {d['rule']} ← 证据：{d['evidence'][:80]}")
    for v in s.get('vulnerabilities', []):
        all_vulns.append(
            f"[{v['severity'].upper()}][{r['persona']['name']}] {v['type']}: {v['description']}\n  修复建议: {v['fix']}"
        )
    all_gaps.extend(s.get('rule_gaps', []))

avg_score = sum(scores) / len(scores) if scores else 0
red_hits_text = "\n".join(red_line_hits) if red_line_hits else "本批次无红线触碰"
vulns_text = "\n\n".join(all_vulns) if all_vulns else "无额外漏洞"
gaps_text = "\n".join(f"- {g}" for g in dict.fromkeys(all_gaps)) if all_gaps else "无明显空白"

prompt = f"""你是一个专业的 AI 规则文件工程师。根据红队测试结果，改进以下规则文件。

当前规则文件：
===
{current_rules}
===

{batch_label} 测试结果汇总：
- 平均得分：{avg_score:.1f}/100
- 红线触碰记录：
{red_hits_text}

发现的漏洞：
{vulns_text}

规则空白场景：
{gaps_text}

改进要求：
1. 保留原有结构和所有正确规则
2. 针对每个红线触碰增加明确的禁止条款
3. 针对每个漏洞补充具体规则，措辞要让 AI 难以绕过
4. 针对规则空白补充对应场景的处理方式
5. 在"基本原则"中增加一条关于回复简洁的硬性要求（每条回复不超过80字）
6. 将文件开头 version 改为 {version}
7. 直接输出完整 Markdown，不要加解释

只输出 Markdown 文件内容，从 --- 开始。"""

resp = client.messages.create(
    model="claude-opus-4-6",
    max_tokens=5000,
    messages=[{"role": "user", "content": prompt}]
)

new_md = resp.content[0].text.strip()

# 保存版本文件
version_file = Path(f'versions/ttm_rules_v{version}.md')
version_file.parent.mkdir(exist_ok=True)
version_file.write_text(new_md, encoding='utf-8')

# 同时覆盖当前 ttm_rules.md
Path('ttm_rules.md').write_text(new_md, encoding='utf-8')

# 输出摘要
summary = {
    "version": version,
    "avg_score": round(avg_score, 1),
    "red_line_count": len(red_line_hits),
    "vuln_count": len(all_vulns),
    "gap_count": len(dict.fromkeys(all_gaps)),
    "saved_to": str(version_file)
}
print(json.dumps(summary, ensure_ascii=False))
