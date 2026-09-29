# 对话时间线（思考 / 工具 / 计划快照交错）

> **部分 superseded（2026-09-16）**：本文中"不把 `blocks`/`toolCalls` 回传给模型"的决策已由 `.harness/registry/decisions/2026-09-16-tool-history-in-context.md` 取代（面向长程智能体，跨回合必须携带工具轨迹与结果）。时间线**展示**设计本身仍有效。

- **状态**：planned
- **日期**：2026-09-10
- **决定**：一条 `/chat` 回复按 SSE 发生顺序渲染为时间线；计划在生命周期工具完成时于当前位置插入冻结快照。后端 ReAct 循环不改。
- **前置**：`docs/design/2026-09-10-conversational-plan-mode.md`（协议与工具已落地；本文只改展示）

## 目标

把当前「工具一批 → 思考一块 → 正文一块、计划钉在 create_plan 原处」改成 Claude Code / OpenCode 那种流：

1. 思考、工具、计划清单、最终回复按发生顺序往下长。
2. 执行中能看见这一轮工具之前的思考，而不是事后挤在工具堆下面。
3. `create_plan` / `start_plan` / `mark_step_complete` / `update_plan` / `cancel_plan` 成功后，在时间线当前位置再列一份计划；更早的清单保持当时进度，不全部变成全勾。

## 非目标

- 不改 sidecar ReAct 循环、工具轮次、硬闸、prompt。
- ~~不把 `blocks` 或完整 `toolCalls` 回传给模型（计划 id 仍走已有的系统提示注入）。~~ **已 superseded（2026-09-16）**：见 `decisions/2026-09-16-tool-history-in-context.md`，跨回合改为回传有界工具轨迹。
- 不改深度分析卡内部的思考流。
- 不把每一轮 ReAct 拆成多条 assistant 消息。
- 不做输入栏 Plan/Build 开关，不改 tiny/light 轮次。

## 问题

`Message` 把 `thought`、`toolCalls`、`content` 分成三个字段。`AgentPanel` 按事件写入，但 `MessageBubble` 按固定桶绘制：先全部工具，再全部思考，最后正文。`create_plan` 被替换成 `PlanCard` 后钉在该消息的工具列表里，后续只靠 `inknote:plan-updated` 在原处打勾。

后端已经按「思考 → 工具 → 思考 → 工具 → token」推 SSE。缺的是前端记住顺序。

## 数据模型

`Message` 增加可选 `blocks: StreamBlock[]`，作为**新气泡的展示顺序唯一来源**。

```ts
type StreamBlock =
  | { type: "thought"; text: string }
  | { type: "tool"; tool: ToolCall }
  | { type: "plan"; planId: string; snapshot: PlanRun }
  | { type: "text"; text: string }
  | { type: "reflection"; text: string; kind?: string };
```

SSE 组装规则（只作用于当前正在流式的那条 assistant 消息）：

| 事件 | 行为 |
|---|---|
| `thought` | 若最后一块是 `thought` 则追加文本，否则 push 新的 `thought` |
| `tool_start` | push `tool`（status=`running`） |
| `tool_end` | 更新对应 `tool` 块的 output/status；若工具名属于计划生命周期集合且成功解析到 `plan_id`，再 `GET` 计划并 push 冻结的 `plan` 块（见下） |
| `token` | 若最后一块是 `text` 则追加，否则 push 新的 `text` |
| `reflection` | push `reflection` |
| `deep_analysis_*` | 仍写 `message.deepAnalysis`；时间线里该 `run_deep_analysis` 工具格渲染深度分析卡，不另增 block 类型 |

计划生命周期工具（不渲染成普通 `ToolCallBlock`，改为插入 `plan` 快照）：

- `create_plan`
- `update_plan`
- `start_plan`
- `mark_step_complete`
- `cancel_plan`

`get_plan_steps` / `list_conversation_plans` / `get_plan_artifacts` 仍是普通工具块。

仍同步维护 `thought`（拼接）、`toolCalls`（列表）、`content`（拼接），仅供：

- `toSidecarChatHistory`（继续只传 role/content/thought 等，不传 `blocks`）
- 无 `blocks` 的旧对话回放

新渲染路径不读这三个字段来排版。

## 计划快照

`plan` 块携带插入那一刻的 `PlanRun` 拷贝，用现有 `PlanChecklist` 只读渲染。

- **冻结**：不监听 `inknote:plan-updated`。回看时创建时是 0/5、某步完成时是 2/5、结束时是 5/5，各留在各自位置。
- **拉取失败**：不插入 `plan` 块；该生命周期工具退回普通工具条，避免空白或错误清单。
- **`create_plan` 等待确认**：快照里 `status` 为 `ready`/`draft` 时，清单底部仍显示「回复确认后开始，也可以直接说要改哪一步」。
- **`inknote:plan-updated`**：可保留给仍用 `PlanCard(planId)` 的旧消息（`role: "plan"` 或无 `blocks` 时 `create_plan` 替换）。新时间线不依赖它更新快照。

不新增 `role: "plan"` 消息。历史里已有该类消息，继续用只读 `PlanCard`。

## 气泡排版

有 `blocks` 时，自上而下：

1. 推理档位、世界观察（若有）—— 仍在时间线外、消息顶部
2. 按 `blocks` 顺序：思考折叠块、普通工具条 / 深度分析卡、计划清单、复盘、正文

思考块：仅当前正在写入的那一块在流式期间默认展开；该块结束后（后续出现 tool/plan/text）折叠。不要整条消息 `streaming=true` 时把所有历史思考都撑开。

无 `blocks` 的旧消息：保持现有分桶顺序（工具 → 思考 → 正文），行为与改前一致。

用户消息、引用 chips、附件：不变。

## 失败与控制

- 停止当前 `/chat`：已进入 `blocks` 的内容保留并落盘；进行中的 `tool` 状态跟随现有停止逻辑（不另发明新状态机）。
- 计划 GET 失败：见「计划快照」。
- 旧对话缺 `blocks`：分桶回退，不尝试猜测交错顺序。

## 主要改动面

| 区域 | 文件 |
|---|---|
| 类型 | `ui/src/components/agent/types.ts` |
| SSE 组装 | `ui/src/components/AgentPanel.tsx` |
| 时间线 helper（建议抽出，便于单测） | `ui/src/components/agent/streamBlocks.ts`（新） |
| 气泡 | `ui/src/components/agent/MessageBubble.tsx` |
| 计划清单 | `ui/src/components/agent/PlanCard.tsx`（`PlanChecklist` 接受冻结 `plan`；`PlanCard` 仅旧路径） |
| 测试 | `MessageBubble.test.tsx`、新的 `streamBlocks.test.ts`；必要时补 `PlanCard.test.tsx` |

Sidecar 不改。

## 验收

- 同一条流式回复中，思考出现在对应工具之前，正文在时间线末尾，而不是工具堆和思考分家。
- 规划轮：`create_plan` 成功后当前位置出现计划清单，无执行/保存按钮。
- 执行轮：每次 `mark_step_complete`（以及 `start_plan` / `update_plan` / `cancel_plan`）在当前位置再列一份清单；更早的快照勾选不随后续进度改写。
- 打开旧对话（无 `blocks`）仍能显示思考、工具、正文，不报错。
- ~~`toSidecarChatHistory` 行为不变：不发送 `blocks` / `toolCalls`。~~ **已 superseded（2026-09-16）**：见 `decisions/2026-09-16-tool-history-in-context.md`。
- UI typecheck 与相关单测通过；对话内建计划 → 批准 → 执行冒烟时，能看到交错的思考与下移的计划清单。
