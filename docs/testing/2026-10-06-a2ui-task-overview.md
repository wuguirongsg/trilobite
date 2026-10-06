# A2UI · R4 场景模板「任务总览 + 决策」（2026-10-06）

状态：**R4-1 骨架已落地；R4-2 真实生成验证与 R4-3 新组件评估未做**。需求 REQ-69 / 任务 R4-1。

## 这一刀改了什么

设计文档 §4.2 的结论是：缺的是**页面原型**，不是新组件。所以 R4-1 **没动 catalog、没加组件**，
只改了宿主教模型"怎么组稿"的那一层——内置技能
`sidecar/skills/agent-generated-ui/SKILL.md`（v1.6.0 → v1.7.0）：

- 「何时用」新增触发场景：一批任务/事项的进度、优先级，以及"接下来先做什么"的取舍。
- 「四种常用构图」→「五种常用构图」，新增 **任务总览与决策**，并给出可直接照抄的 JSON 骨架。

骨架固定四段：

| 段 | 组件 | 约束 |
|---|---|---|
| ① 顶部摘要 | `Row[…]` 里放 `Stat` | 2~4 个，数字由真实数据算出；**同一排只放同一维度** |
| ② 优先事项 | `Section[Row(wrap=true)[Chip…]]` | ≤4 条；`Chip` 必须包在 `Row` 里 |
| ③ 完整清单 | `DataTable` | 降为备查视图，不摊成一屏卡片 |
| ④ 行动区 | `ChoiceGroup(mode="single")` | 正文必须给明确推荐 + 备选 |

## 证据

样本：`ui/dev/a2ui-baseline-fixtures.ts` 新增 `overview`，**只组合目录内既有组件**
（`Stat` / `Row` / `Section` / `Chip` / `DataTable` / `ChoiceGroup`），不引入新组件。

截图：`docs/testing/assets/2026-10-06-a2ui-task-overview/`（宽 920 / 窄 420 × 浅 / 暗，4 张）。
复现（脚本本轮新增 `--samples` / `--out` / `--port` 三个参数）：

```bash
python3 ui/scripts/capture-a2ui-baseline.py --samples overview \
    --out docs/testing/assets/2026-10-06-a2ui-task-overview --port 31441 --no-candidate
```

对照（**同一批任务数据、旧的组稿方式**）：
`docs/testing/assets/2026-10-05-a2ui-radix-baseline/current-task-wide-light.png`
——旧版是"标题 + 一张表 + 一堆等权选项"，**没有摘要，优先项与清单同权**；新版把
"有多少 / 最要紧的三件 / 清单备查 / 下一步"分层，第一眼就能看到该先做什么。

契约测试：`sidecar/tests/test_agent_generated_ui_skill.py` ——技能必须内置可用、五种构图齐全，
且技能里所有 `json` 片段只能引用 A2UI 目录内的组件名。

## 实机暴露的问题（已修 2 条，留 2 条）

1. **`Chip` 直接挂在 `Section` 下会被拉成通栏横条**，标签语义丢失（首轮截图可见）。
   → 已修：骨架改为 `Section[Row(wrap=true)[Chip…]]`，并把这条约束写进技能。
2. **摘要混维度**：把"最近截止 10-09"和几个计数并排，读起来像同一维度。
   → 已修：骨架与样本统一为计数（待办 / P0 / 已逾期 / 本周到期）。
3. **`ChoiceGroup` 奇数项排成 2+1**，第二行右侧缺角留白。→ 属 R3（REQ-70）形制问题，本轮未改。
4. **表格行分隔线偏弱、列距偏宽**。→ 属 R3，本轮未改。

## 未完成（不要当成已验收）

- **R4-2 未做**：以上是**手写样本**的截图，**不是真实 Agent 生成**。技能改动是否真能让模型组出
  这个结构，必须用资讯 / 实体 / 任务各多次真实生成来验，并把模型误选逐条记为缺口。
- **R4-3 未做**：`Callout` / `KeyValueList` / `Disclosure` 是否登记，需等 R4-2 的缺口证据决定；
  没有证据就登记新组件，等于把"模型没选对"误判成"组件不够用"。
- 未跑 L2 提交（样本只截图、未提交）；未跑新闻/实体样本的回归（技能改动可能影响其构图选择）。
- `features.json` 未改（按设计文档 §7，由 R5 门控）。
