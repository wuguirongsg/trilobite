# 对话内 Plan 模式（方案 A）

- **状态**：planned
- **日期**：2026-09-10
- **决定**：Plan 的生成、批准、执行都在同一条 `/chat` 对话里完成；用户用自然语言批准；计划块只展示，不提供执行按钮。

## 目标

把当前「对话建计划 + PlanCard 当迷你应用执行」改成 Claude Code / OpenCode 那种协议：

1. Agent 写出计划后停住。
2. 用户在对话里批准、修改或取消。
3. 批准后同一条对话继续执行；思考、工具调用、步骤完成都出现在后续消息里。
4. 去掉「执行全部 / 单步运行 / 保存到笔记 / 取消计划」等卡片按钮。
5. 产物走工作区文件工具，不再 `saveNote`。

## 非目标

- 不做输入栏 Plan / Build 模式开关（方案 B）。
- 不拆掉 `PlanStore` 改成纯 TodoWrite（方案 C）。
- 不在这次做动态工作流运行时（已有独立 ADR）。
- 不改项目任务页的 `planRunId` 只读摘要；不在任务页加执行按钮。
- 不改 tiny/light 档的 2 / 3 轮硬顶。

## 交互协议

### 规划

目标清楚且需要多步、有依赖的产出时，对话 Agent 调用 `create_plan`（3–8 步）。简单任务直接做，不建计划。

创建成功后 Agent **必须停止**：用文字说明计划，并请用户确认。同一轮 `/chat` 内禁止开始执行（见下方硬闸）。

### 用户下一条消息

| 用户意图 | Agent 行为 |
|---|---|
| 批准（「开始」「可以」「执行吧」等，由模型判断，不做关键词表） | 调用 `start_plan`，再按步骤使用普通工具，每步 `mark_step_complete` |
| 只改不批（「第 3 步改成…」「先不要写文件」） | `update_plan`，再次停住等确认 |
| 边改边批（「可以，第 3 步改成…然后开始」） | `update_plan` 后立刻 `start_plan` |
| 取消（「算了」「取消」） | `cancel_plan`，回到普通对话 |
| 澄清范围 / 普通追问 | 回答或改计划，不擅自 `start_plan` |

一次批准覆盖剩余步骤，不必逐步再批。进行中的一轮仍用对话栏现有停止按钮打断。

### 继续执行

批准后若本轮轮次用尽仍有 pending 步骤：Agent 报告已完成进度，计划保持 `running`。用户回「继续」即可接着跑，**不必重新批准整份计划**。用户点停止后同理。

### 产物

步骤的真实产出用 `write_file` / `edit_file`。禁止再走「计划产物 → 保存到笔记」。`save_step_artifact` 从对话 Agent 工具表移除。

## 展示

计划块是合同，执行流是对话。展示顺序见 `docs/design/2026-09-10-chat-timeline.md`：一条回复按 SSE 时间线渲染思考、工具、计划快照、正文。

**规划那一轮**：`create_plan` 成功后，在时间线当前位置插入只读计划清单（标题、步骤勾选、可选 rationale）。底部一句提示：「回复确认后开始，也可以直接说要改哪一步」。无运行、执行全部、保存到笔记、取消计划按钮，无产物列表，不把思考/工具塞进卡片内部。

**执行那几轮**：思考与普通工具块（含 `write_file`）按发生顺序交错。`start_plan` / `mark_step_complete` / `update_plan` / `cancel_plan` 在当前位置再插入一份计划快照；更早的快照冻结当时进度，不靠 `inknote:plan-updated` 把所有清单改成全勾。

不新增 `role: "plan"` 消息。历史里若已有该类消息，只读计划块仍可渲染。

## 状态与工具

```
create_plan  → ready（等待对话批准）
start_plan   → running
update_plan  → 回到 ready，再次等待批准
cancel_plan  → cancelled
全部步骤完成 → completed
```

`start_plan(plan_id)`：仅当计划为 `ready` 时成功。

硬闸（同一轮 `/chat` 请求内，服务端执行，不只靠 prompt）：

- 本轮已成功调用 `create_plan` → 拒绝 `start_plan` 和 `mark_step_complete`。新建计划必须等用户下一条消息。
- 本轮只有 `update_plan`（用户边改边批，如「可以，第 3 步改成…然后开始」）→ 允许随后 `start_plan`。
- 用户只要求改计划、未批准执行时，靠 prompt 不调用 `start_plan`，改完停住。
- `mark_step_complete` 仅在计划 `running` 时允许。

保留工具：`create_plan`、`update_plan`、`list_conversation_plans`、`get_plan_steps`、`get_plan_artifacts`、`mark_step_complete`。新增 `cancel_plan`。移除 `save_step_artifact`。

Prompt 与 `create_plan` 返回值写明：创建/修改后停止；用户确认后再 `start_plan`。

## 执行通道

规划、批准、执行都走现有 `/chat` 的 research_agent。不再另起 Plan executor。

删除或停用：

- UI：`PlanCard` 的执行/保存/取消按钮与内部 live 执行 UI；`planExecutionStore`；`runAgentPlanFull` / `runAgentPlanStep`；无引用的 `PlanModePanel.tsx`
- Sidecar：`plans/executor.py`、`plans/runner.py`、`plans/planner.py`（仅旧 `POST /plans` 使用）
- HTTP：`POST /plans`、`POST /plans/{id}/run`、`POST /plans/{id}/steps/{id}/run`、`PATCH /plans/{id}/steps/{id}`

保留：`GET /plans`、`GET /plans/{id}`（计划块只读加载）、`POST /plans/{id}/cancel`（可仅给内部/兼容，Agent 走 `cancel_plan` 工具直写 Store）。

`appendPlanSummaryToConversation` 删除：执行已在对话历史里。

项目任务页 `TaskPlanSummary` 保持只读。

## 工具轮次

普通 full 档对话默认仍为 24 轮。tiny / light 仍为 2 / 3。

执行已批准计划时（本轮开始时对话里存在 `running` 计划，或本轮 `start_plan` 已成功）该次 `/chat` 上限为 **100**。

`_MAX_TOOL_ROUNDS_CAP` 从 50 提到 100，环境变量 `INKNOTE_MAX_TOOL_ROUNDS` 的 clamp 改为 5..100。设置页若展示该上限，文案与校验跟着改。

规划当轮（本轮刚 `create_plan`、硬闸拦住执行）不提升到 100。

用尽 100 轮仍有 pending：按「继续执行」处理，不自动再开一轮请求。

## 失败与控制

- 停止按钮：取消当前 `/chat`；已 `mark_step_complete` 的步骤保留；计划保持 `running`。
- 单步工具失败：在该步 summary 说明原因，标 completed 或 blocked；不新建一份计划。
- 高权限工具：仍走现有授权弹窗。
- 已取消计划：Agent 经 `list_conversation_plans` 可见，不得继续 `start_plan`。

## 主要改动面

| 区域 | 文件 |
|---|---|
| 计划工具与硬闸 | `sidecar/inknote_agent/plans/plan_tools.py`、`storage.py`、`models.py` |
| 对话 Agent | `sidecar/inknote_agent/agents/research_agent.py`（prompt、轮次、去掉 executor 依赖） |
| HTTP | `sidecar/inknote_agent/server.py` |
| 计划块 UI | `ui/src/components/agent/PlanCard.tsx`、`MessageBubble.tsx` |
| 对话流 | `ui/src/components/AgentPanel.tsx`（可保留 `inknote:plan-updated`） |
| 删除 | `PlanModePanel.tsx`、`planExecutionStore.ts`、`executor.py`、`runner.py`、`planner.py`；`agentPlans.ts` 中的 run API |

依赖独立 executor 的测试（如 `test_plan_task_completion_review.py`）改为覆盖 `/chat` 路径，或删除后用新的硬闸/轮次测试替代。

## 验收

- 建计划后同一轮不能开始执行；计划块无执行/保存类按钮。
- 用户回复批准后，同一对话按时间线出现思考、工具调用与步骤推进；回看时各计划快照保留插入时的勾选，而不是全部变成全勾。
- 修改计划会再次等待批准；取消后不再执行。
- 执行过程进入对话历史，下一轮 Agent 无需靠追加摘要才知道自己做了什么。
- 计划产物不再调用 `api.saveNote`。
- `running` 计划当轮工具上限为 100；普通对话默认仍 24。
- UI typecheck、sidecar 相关单测、`/chat` 建计划→批准→执行 冒烟通过。
