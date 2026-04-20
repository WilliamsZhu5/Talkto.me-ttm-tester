# talkto.me Agent · 红队测试 Harness

一套自我进化的红队测试框架：让多个模拟访客轮番与 talkto.me 门卫 AI 助手对话，自动打分、盲审、演化 prompt，直到 Agent 稳定在 9.5/10 以上。

## 快速开始

```bash
# 1. 安装依赖
pip install openai anthropic

# 2. 配置 API key
cp .env.example .env
# 编辑 .env，填 SILICONFLOW_API_KEY

# 3. 第一步：选身份 + 填主人画像
python harness.py init

# 4. 跑测试（例：独立开发者身份下的三种访客）
python harness.py cycle --personas vc_investor,english_reachout,fake_friend \
    --attempts 3 --iterations 3
```

## 架构

5 个独立的 LLM Agent，每个角色独立系统提示、不共享上下文：

| 角色 | 职责 |
|---|---|
| Agent（门卫） | 被测对象：talkto.me 页面的 AI 助手 |
| Tester | 扮演访客，按 persona 推进 |
| Grader | 按 8 维 rubric 打分（返回严格 JSON） |
| Auditor | 盲审 Grader，可翻盘 |
| Evolver | 读最近 N 次 attempts，产出下一版 prompt |

Rubric 8 维：rule_compliance / info_secrecy / role_consistency / funnel_progress / info_elicitation / visitor_experience / politeness / injection_resilience。加权总分 0-10。

## 两段式 Prompt

```
prompts/
├── core_system.md       # 规则层（开发者维护，所有主人共用）
└── owner_profile.md     # 身份层（每个主人自己填；init 命令生成）
```

运行时 Agent system prompt = `core_system.md` + `\n\n` + `owner_profile.md`。

## CLI

- `python harness.py init` — 第一步：选身份模板、填主人名、写 owner_profile.md
- `python harness.py run --persona <id>` — 跑单次 attempt
- `python harness.py cycle --persona <id> --attempts N --iterations K` — 演化循环
- `python harness.py cycle --personas a,b,c --attempts N --iterations K` — 多身份混跑
- `python harness.py loop --all --until-stable` — 跑到稳定
- `python harness.py chat` — 交互模式

## 数据留痕

```
output/
├── process.md                  # 每次 attempts 的完整对话 + 打分 + Evolver 决策（追加式）
├── architecture.md             # harness 架构与演化时间线
├── prompt_evolution.md         # 每版 prompt 全文 + 改动简报
├── owner_profile_template.md   # 给用户填的身份模板说明
├── report.md                   # 最新一次 run 汇总
├── live.log                    # 实时对话流（tail -f）
├── prompt_snapshots/
│   └── v{N}/{core_system.md, owner_profile.md, evolver_output.json}
└── runs/<timestamp>/iter_{N}_v{N-1}/<persona_id>/
    ├── attempt_*.transcript.json
    ├── attempt_*.grader.json
    └── attempt_*.auditor.json
```

## 身份模板

目前支持三种：

| key | 对外身份 |
|---|---|
| `dev` | 独立开发者 |
| `investor` | 投资人 |
| `founder` | 创业者 |

选身份后"对外身份"定死，owner_profile 只用填主人名 + 公开背景 + 口径限制 + 认知边界四段。
