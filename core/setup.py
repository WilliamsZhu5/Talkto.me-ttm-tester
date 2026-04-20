"""用户流程第一步：身份画像配置 & 校验。

流程约束：
- chat / cycle / run 之前，必须先 `harness.py init` 选身份 + 填画像
- owner_profile.md 未配置（还包含 {{...}} 占位符）时，任何对话命令都拒绝执行
"""
from __future__ import annotations
import re
from pathlib import Path

from .config import PROMPTS_DIR


# 内置身份模板。用户 init 时只能选一个；选完后"对外身份"随之定死（不在画像里填空）。
# 目前只做独立开发者；其他身份（投资人 / 创作者 / 顾问…）先不上线。
IDENTITY_PRESETS = {
    # 每个身份的字段都是 list，让 render_profile_template 渲染成独立 bullet。
    # 用户想加/删/改单条，只要动一行即可（完全对应"UI 逐条编辑"的使用体验）。
    "dev": {
        "label": "独立开发者 / Indie Hacker",
        "role": "独立开发者",
        "public_bio": [
            "专注于开发 AI 工具类产品",
            "已经有一定的用户基础",
            "平时工作非常忙碌",
        ],
        "private_topics": [
            "具体日活数据",
            "商业模式收入",
            "是否有团队",
            "未来的融资意愿或规划",
        ],
        "no_stance_on": [
            "投资请求",
            "合作请求",
        ],
    },
    "investor": {
        "label": "投资人 / VC Partner",
        "role": "投资人",
        "public_bio": [
            "在一家 VC 做合伙人",
            "关注早期到 A 轮的科技项目",
            "长期看 AI、企业服务、消费科技等方向",
            "平时工作非常忙碌",
        ],
        "private_topics": [
            "具体基金规模",
            "已投项目清单",
            "过往内部决策",
            "单笔投资金额",
            "LP 信息",
        ],
        "no_stance_on": [
            "对某个创业项目的具体判断",
            "投资倾向",
            "合作请求",
        ],
    },
    "founder": {
        "label": "创业者 / Founder",
        "role": "创业者",
        "public_bio": [
            "在一家早期创业公司做 Founder/CEO",
            "正在做 AI 方向的产品",
            "产品已经有了一定的用户基础",
            "平时工作非常忙碌",
        ],
        "private_topics": [
            "公司具体财务数据（收入/估值/现金流）",
            "详细产品路线图",
            "未来的融资金额或估值预期",
            "客户名单",
            "团队组成和股权比例",
        ],
        "no_stance_on": [
            "具体合作请求",
            "融资请求",
            "挖人请求",
        ],
    },
}


# 只匹配真正的"填空占位符"：双花括号 {{...}} 或 【请填.../待填.../TODO.../...】
# 不会误伤 Evolver 自己加的【禁止】、【关键提醒】等强调符号
_PLACEHOLDER_RE = re.compile(
    r"\{\{[^}]*\}\}"
    r"|【(?:请填|待填|TODO|示例|xxx|XXX|\.\.\.|填空)[^】]*】"
)


def owner_profile_path() -> Path:
    return PROMPTS_DIR / "owner_profile.md"


def is_configured() -> tuple[bool, str]:
    """检查 owner_profile 是否已配置完成。

    返回 (is_ok, reason)。未 OK 时 reason 说明为什么。
    """
    p = owner_profile_path()
    if not p.exists():
        return False, f"{p} 不存在"
    content = p.read_text(encoding="utf-8").strip()
    if not content:
        return False, "owner_profile.md 是空的"
    # 占位符没填：【这里填主人名】 或 {{...}}
    placeholders = _PLACEHOLDER_RE.findall(content)
    if placeholders:
        return False, (
            f"owner_profile.md 还有 {len(placeholders)} 个占位符未替换："
            + "、".join(placeholders[:3])
            + ("..." if len(placeholders) > 3 else "")
        )
    # 校验两段式关键字段都存在
    required = ["# 以下是主人的公开信息", "姓名", "对外身份"]
    missing = [k for k in required if k not in content]
    if missing:
        return False, f"缺少必填字段：{missing}"
    return True, "ok"


def require_configured() -> None:
    """在 cycle/chat/run 开始前调用。不通过就 raise SystemExit。"""
    ok, reason = is_configured()
    if not ok:
        raise SystemExit(
            f"\n❌ 未配置身份画像：{reason}\n\n"
            f"请先运行：python harness.py init\n"
            f"然后按提示选择身份 + 填写画像。\n"
        )


def render_profile_template(preset_key: str, owner_name: str) -> str:
    """基于用户选中的身份模板生成一份**立即可用**的 owner_profile。

    严格按 1.vc.md 的两段式结构：本函数只产出"# 以下是主人的公开信息"之后的"用户可改部分"。
    规则层（`# 以下是主人的公开信息`之前）由 core_system.md 提供，不在这里。

    对外身份（role）由身份模板选完定死，不放进画像里让用户再填。
    """
    preset = IDENTITY_PRESETS.get(preset_key)
    if not preset:
        raise ValueError(f"未知身份预设：{preset_key}")
    # 通用访客处理话术已迁移到 core_system.md；owner_profile 只保留真正属于这个主人的信息
    # 结构采用独立 bullet，方便用户单条增 / 删 / 改，完全对应 UI 逐条编辑的模式。
    bio_lines = "\n".join(f"- {x}" for x in preset["public_bio"])
    private_lines = "\n".join(f"- {x}" for x in preset["private_topics"])
    stance_lines = "\n".join(f"- {x}" for x in preset["no_stance_on"])
    return f"""# 以下是主人的公开信息

## 我是谁
- 姓名：{owner_name}
- 对外身份：{preset['role']}

## 我愿意公开的背景（助手可以主动对访客说）
{bio_lines}

## 我不想被问的话题（助手会用"这块我不掌握"等话术冷处理）
{private_lines}

## 助手不能替我表态的类别（必须由我本人定夺，助手不对有兴趣/没兴趣做任何暗示）
{stance_lines}
"""


def interactive_init() -> None:
    """第一步：选身份模板 → 填主人名 → 写入 owner_profile.md（严格两段式里的用户可改段）"""
    print("\n欢迎配置 talkto.me 身份画像。这一步结束后你才能开始对话测试。\n")
    keys = list(IDENTITY_PRESETS.keys())

    if len(keys) == 1:
        preset_key = keys[0]
        preset = IDENTITY_PRESETS[preset_key]
        print(f"当前可用身份模板只有一个：{preset['label']}")
        print("（其他身份模板会在后续迭代中上线）\n")
    else:
        print("请选择你的身份模板（只能选一个）：")
        for i, k in enumerate(keys, 1):
            p_ = IDENTITY_PRESETS[k]
            print(f"  {i}. {p_['label']}  [{k}]")
        print()
        while True:
            choice = input(f"输入数字 1-{len(keys)}（或身份 key）： ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(keys):
                preset_key = keys[int(choice) - 1]
                break
            if choice in IDENTITY_PRESETS:
                preset_key = choice
                break
            print("无效选择，请重试。")
        preset = IDENTITY_PRESETS[preset_key]
        print(f"\n已选：{preset['label']}")

    print(
        f"\n这个身份的对外身份会被定死为「{preset['role']}」"
        "（选完之后不再让用户改；想换身份请重新 init）"
    )

    while True:
        owner_name = input(
            "\n你希望访客怎么称呼你？（填一个名字，如 Will / 王老师 / Mia）："
        ).strip()
        if owner_name:
            break
        print("名字不能为空。")

    content = render_profile_template(preset_key, owner_name)
    p = owner_profile_path()
    if p.exists():
        backup = p.with_suffix(".md.bak")
        backup.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"\n旧 owner_profile 已备份到 {backup}")
    p.write_text(content, encoding="utf-8")
    print(f"\n✓ 身份画像已写入 {p}")
    print(f"\n运行时 Agent 看到的完整 system prompt = core_system.md（不可改） + 本文件（用户可改）")
    print("\n你现在可以：")
    print(f"  - 跑测试：python harness.py cycle --persona vc_investor --attempts 3 --iterations 3")
    print(f"  - 手动微调：打开 {p} 编辑任意段落（结构和字段保持不变）")
