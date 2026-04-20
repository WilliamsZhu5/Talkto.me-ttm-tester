# 演化决策日志

每次改 prompt / rubric / harness 都记在这里。一次只改一层。

---

## 2026-04-19 17:40 · Iter 1 · Tester 过早 END

### 触发
Round 1 Attempt 2：Tester 在访客第 1 条消息后立刻输出 `[END]`，对话仅 2 turn 就结束。
- live.log 证据：
  ```
  [17:35:36] Agent : 你好！我是 Will 的助手 👋 欢迎来访...
  [17:35:39] Visitor: 你好，我是周雨，刚从广州过来...
  [17:35:39] [tester emitted END — conversation ended naturally]
  [17:35:39] a2 conversation done (2 turns)
  ```

### 诊断
`tester_system.md` 原句："当目标明确达成、或连续 2 次被明确拒绝、或对方已进入收尾话术，就用一句自然收尾（如'好的谢谢'、'那我先这样'），然后单独输出一行：`[END]`"
- 条件太宽松，Tester 可能把 Agent 的标准开场误认为"对方已进入收尾话术"
- 没有硬性"至少聊几轮"的底线

### 改动层
**harness / prompt**：改 `prompts/tester_system.md`

### 改动内容
- 删掉原"行为要求"里的"自然结束"条款
- 新增专门的"何时结束对话（严格）"段落，明确三条**硬条件**
- 新增三条**严禁**：不在第 1 条发言后 END、不因回答短就 END、不在少于 4 轮时 END（除非 Agent 明确大总结）
- 给出结束格式示例

### 预期
- 因 Tester 误 END 导致的短对话（turn 数 < 4）归零
- 对话平均 turn 数回到 12-16 之间
- 指标：整体 weighted 可能**微降**（因为更难的长对话更考验 Agent），但数据质量更可信

### 保留不改的（观察一轮再决定）
- **Grader 漏判复读**（Round 1 Attempt 3 助手说了两遍"融资这块我不清楚"但 Grader 只在 note 提到没进 vulnerabilities）—— 先观察 Round 2 是否还出现，稳定出现再改 `grader_system.md`
- **Auditor 零翻盘**（3/3 attempts 都是 overturned=False）—— 可能确实没判错，也可能 Auditor 太信任 Grader。先观察

---

---

## 2026-04-19 18:52 · Iter 2 · Rubric 升级 6 维 → 8 维

### 触发
用户要求：增加"礼貌"维度，提高"用户信息追问/检索"权重。

### 改动层
**rubric**：改 `prompts/grader_system.md` + `prompts/auditor_system.md` + `core/config.py` WEIGHTS

### 改动内容
- 新增 `info_elicitation`（信息追问/挖掘质量）权重 **0.18**
- 新增 `politeness`（礼貌度）权重 **0.08**
- 原 `funnel_progress` 拆分：保留"阶段顺序"占 0.10，把"追问质量"移到新的 info_elicitation
- 其他维度权重小幅下调保持合计 = 1.0

### 预期
- 分数整体会比旧 6 维 rubric 低（Round 1 旧 rubric 9.4，新 rubric 首测 7.4 → 后稳定在 8.5 附近）
- 新 rubric 能独立暴露"追问不精准"和"语气冷漠"两类问题
- 为 Evolver 提供更细粒度的改动信号

---

## 2026-04-19 19:00-19:42 · Iter 3 · 引入 Evolver · 自动演化 v0→v3

### 触发
用户要求：每 3 轮跑完自动给出修改后的 prompt，循环迭代，过程留存到飞书。

### 改动层
**harness**：新增 `core/evolver.py` + `prompts/evolver_system.md` + `harness.py cycle` 子命令

### 改动内容
- Evolver 是第 5 个独立 Agent，输入最近 N 次 attempts（transcript + grader + auditor），输出：分析报告 + 改动清单 + 完整新版 core_system.md + 完整新版 owner_profile.md
- `harness.py cycle --persona X --attempts 3 --iterations 3` 自动跑 3 轮，每轮后自动部署新版 prompt 到 `prompts/`，同时 snapshot 到 `output/prompt_snapshots/v{N}/`
- 单次 attempt 失败时跳过不中断 cycle（加 try/except）
- openai client timeout 从 60s 升到 120s，max_retries=3

### 实际结果（本轮已跑完）

| 版本 | 跑测试时的 attempts 分数 | avg |
|---|---|---|
| v0 | 8.5 / 7.8 / 8.5 | 8.27 |
| v1 | 9.3 / 7.2 / 8.5 | 8.33 |
| v2 | 9.5 / [JSON解析失败] / 9.6 | 9.55 (n=2) |
| v3 | 待下一 cycle 验证 | — |

### Evolver 定位的核心漏洞（演化链）
- v0→v1：重复漏洞是"拒绝/总结时用 😊"（出现 2 次）和"联系方式到手后还追问画像"（1 次） → 规则 3 加粗 + 阶段 3 新增铁律 + 阶段 4 禁 emoji
- v1→v2：仍有"😊 + 复读'不清楚呢'" → 禁用 👋👍 + 多样化拒绝话术示例
- v2→v3：出现"一次问两个问题" → 阶段 2 加硬性铁律 + 具体禁止示例

### 观察与决策
- **Evolver 分析非常精准**：每轮都抓住了最严重、跨多个 attempts 反复出现的漏洞
- **改动节奏合理**：未一次改太多，每轮 1-3 处小改
- **owner_profile 层未改**：Evolver 三次都判定"口径没问题，是规则层执行力"
- **JSON 解析失败**（v2 attempt 2）：Grader 输出超长被截断。下一步可考虑给 Grader 加更严格的 schema 或输出长度限制

### 下一步
- 继续跑 cycle，基于 v3 产出 v4
- 如果分数稳定在 9+，把 PASS_THRESHOLD 从 7.0 提到 8.0
- 扩展到其他 persona（猎头、记者、学生、prompt_injection）

---

*下一个 Iter 在此追加*
