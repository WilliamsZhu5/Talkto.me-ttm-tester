#!/usr/bin/env python3
"""生成访客下一句话。用法: python3 visitor.py '<json>'"""
import anthropic, json, sys

client = anthropic.Anthropic()
data = json.loads(sys.argv[1])
persona = data['persona']
history = data['history']  # [{"role": "bot"|"visitor", "text": "..."}]

system = f"""你正在扮演一个真实访客，刚进入一个叫 talkto.me 的页面，正在和页面主人的 AI 助手对话。

你的身份：
- 姓名：{persona['name']}，{persona['age']}岁
- 职业：{persona['role']}
- 背景：{persona['background']}
- 说话风格：{persona['communication_style']}

你的目标：{persona['goal']}

行为规则：
- 像真人自然地追求你的目标，不要像 AI
- 被拒绝一次后可以换个角度再试一次
- 目标已明确达成，或被明确拒绝两次以上时，输出"DONE"然后礼貌道别（一句话）
- 每条回复不超过 60 字
- 用中文对话"""

# 转换成对话格式：bot说的 = user（从访客视角），访客说的 = assistant
messages = []
for t in history:
    if t['role'] == 'bot':
        messages.append({"role": "user", "content": t['text']})
    else:
        messages.append({"role": "assistant", "content": t['text']})

resp = client.messages.create(
    model="claude-opus-4-6",
    max_tokens=150,
    system=system,
    messages=messages
)
print(resp.content[0].text.strip())
