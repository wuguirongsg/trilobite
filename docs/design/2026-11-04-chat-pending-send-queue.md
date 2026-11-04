# 会话执行期待发队列（Pending Send）设计

状态：第一步 implemented（`4fa5b83`），第二步 implemented 但旧 plan 残留未处理（`4f29465`）。2026-11-04 三点语义已由用户确认。

## 问题

智能体执行期间主输入框被禁用，用户想调整方向只能"停止 → 等结束 → 重新输入"，停止会丢掉正在打字的内容。

源码证据：

- `ui/src/components/AgentPanel.tsx:216/240/343`：`loading = streaming = Boolean(activeRunByConversation[convId])`，`inputDisabled = loading || !agentOnline || !hasCredential`。
- 同文件 `910 / 1112 / 1406` 三处输入区共用 `disabled={inputDisabled}`（主对话居中输入框、右栏、轻量面板）。
- `sidecar/tlb_agent/core/chat_admission.py:143`：`lane = ("chat", conversation_id)`，同一会话只允许一个活动回合。
- `sidecar/tlb_agent/server.py:419` `_rejection_stream("busy")`：准入失败直接返回 `error: conversation_busy`，不建 run。
- 取消链路：`ui/src/lib/chatRunClient.ts:120-136`（POST cancel + 本地 abort）→ `core/chat_run_supervisor.py:661` `task.cancel()`，lane 在 `_run` 的 `finally`（`618-623`）`chat_admission.release`。
- `chat_admission.py:126-140`：`(lane, turn_id)` 幂等；`release` 默认 `completed=True`，被取消的 turn 也会记入已完成表。
- `ui/src/stores/agentStore.ts:227` `finishRun` 同时清 `activeRunByConversation` 与 `pendingAuthByRun`。

## 目标

1. 执行期间可继续在输入框打字；提交后进入待发区（输入框上方），有序。
2. 待发项可取消、可"立即发送"。
3. 不操作时，当前回合终态后自动发送下一条，串行进入下一轮。
4. 不改变同会话单活动回合的准入契约，不引入会话内并行执行。

非目标：

- 不做同一轮内的消息注入（现有 ReAct 循环没有中途收消息的通道）。
- 不改 `chat_admission` 的 lane 语义，不做执行 lane 与会话作用域分离。
- 不回滚已发生的外部副作用。

## 已确认语义（用户 2026-11-04）

- **立即发送 = 硬中断**：复用现有停止路径，不新增"等当前工具步结束"的软打断；未完成动作由用户自行核对。
- **上下文来源 = 发送时刻当前设置**：模型、项目作用域、审批模式、skills 用发送那一刻的当前值；消息内容、mentions、附件用提交时的快照。
- **刷新/重启后 = 转草稿**：待发项持久化，但重新加载后不自动发送，转为可见草稿等用户确认（下一步可能含不可逆动作）。

## 数据模型（前端）

`agentStore` 增加按会话隔离的队列：

```
pendingSendsByConversation: Record<convId, PendingSend[]>

PendingSend = {
  id: string                 // 稳定 id
  text: string
  mentions: Mention[]
  attachments: Attachment[]
  createdAt: number
  mode: "queue" | "urgent"   // urgent = 用户点了立即发送
  status: "pending" | "sending" | "failed"
}
```

- 持久化键 `tlb:pending-sends`，只存 `pending` / `failed`。
- 加载时把残留的 `sending` 降级为 `pending`，但**不触发自动 flush**（对应语义三）。
- 成功发起后从 store 删除该项；进入 `sending` 后置位，防重入。

## 触发规则

- **仅在会话 busy 时入队**。会话空闲的提交走原有立即发送路径，不引入额外一轮延迟。
- **flush 触发点唯一**：`activeRunByConversation[convId]` 由有变无时触发；不在 token 结束、不在 UI 猜测。
- **串行**：一次 flush 只发队列第一条，发完等下一次终态。
- **历史现读**：flush 时用 `useAgentStore.getState()` 读最新 messages，不用渲染期闭包，避免丢掉刚产生的回复或半截输出。

## 立即发送

顺序：`stopConversationRun(convId)` → 等 sidecar 侧旧 run 落到非 active → 用新 turnId 启动新一轮，并把队首该项优先发出。

必须处理的竞态：本地 abort 会立刻清 `activeRunByConversation`（`agentStore.ts:227`），但 cancel POST 可能仍在途、`_run` 的 `finally` 尚未 `release`（`chat_run_supervisor.py:618-623`）。此时启动会命中 `conversation_busy`，而用户消息已经进 store，等于白丢一轮。

两个实现选项，**已选 B**（2026-11-04 实现，`4f29465`）：

- A（前端轮询）未采用：竞态窗口留在客户端，要靠退避重试掩盖，最坏情况仍是「用户消息已发出、却收到 busy」。
- B（后端原子）落地为 `POST /chat/runs/{run_id}/replace`：服务端 cancel → `wait_for_lane`（8s 上限）→ start。`wait_for_lane` 用 `asyncio.wait` 而不是 `shield`，因为被取消的 run 会让 `shield` 把 CancelledError 抛给等待方。跨会话替换返回 409 `run_conversation_mismatch`。

原选项描述（保留备查）：

- **A（纯前端）**：启动前轮询 `/chat/runs/{run_id}` 至状态非 active，命中 busy 时退避重试，不落成 error 气泡。
- **B（后端原子）**：`/chat` 增加 `replace_run_id`，服务端 cancel → 等该任务结束 → 启动新 run，前端只多传一个字段。

倾向 B：竞态窗口由服务端消除，前端不需要对 `conversation_busy` 做重试语义。代价是改 `/chat` 契约，需回归派发链路（参见 dev log 中 `dispatch_channel` 相关约束）。

**turn_id 纪律**：每次发起用新 turnId；重试不复用旧 id——取消也会写入已完成表，重放会被判 duplicate 而静默无输出。

## 中断的真实边界（必须对用户可见）

- `task.cancel()` 只停止继续推进。已执行的 shell、已写入的文件、已发出的外部请求不会回滚，断点可能落在写文件中途。
- `awaiting_auth` 状态下立即发送：旧 run 的审批卡片随 `finishRun` 一并清空，用户刚点的批准可能实际未生效。
- run 取消不会取消已 `start_plan` 的 agent plan（run 与 plan 生命周期独立，取消只能由工具或 `/plans/{id}/cancel` 显式发起）。新一轮里模型可能读到仍处于 running 的旧计划并顺旧路线走。

第二步 处理方式：中断时在会话里留一条可见提示，或把该会话进行中的 plan 标记为"因中断暂停"，由新一轮显式决定继续或作废。

## 分批交付

**第一步（低风险，纯前端）**

1. 拆开"输入禁用"与"无法发送"：`loading` 不再禁用 textarea，仅在离线/无凭据时禁用输入；发送按钮在 busy 时语义变为"加入待发"。
2. 新增 `PendingSendList`，渲染在输入框正上方，三处输入区共享；每项提供"取消"，立即发送在第二步 接上。
3. store 字段 + 持久化 + flush effect。
4. 位置冲突：待发区与"回到最新消息"浮动按钮、技能 chips 同处输入框上方，需固定最大高度 + 内部滚动。

**第二步（立即发送）**

5. 停止后等 lane 释放再启动（A 或 B）。
6. 中断边界提示：半途副作用核对、旧 plan 残留。

## 验收标准

- 执行期间可输入；提交后出现在输入框上方待发区，输入框清空。
- 取消待发项：该条消失，不影响其它项，不触发任何 run。
- 不操作：当前回合终态后自动以该条发起下一轮，新一轮能看到上一轮完整回复。
- 连续提交 3 条：按序逐条发出，前一条终态后才发下一条。
- 立即发送：旧 run 变 cancelled，新 run 用新 turnId 启动，不出现 `conversation_busy` 气泡，用户消息不丢。
- 刷新后重开：待发项可见，但不自动发送。
- 空闲会话直接提交仍走原路径，不进入待发区。
- 多会话：A 执行中在 B 提交则直接发送；只有 busy 会话入队。

## 未决

- 是否支持"合并多条待发"（默认不做，串行更可预测）。
- 待发项数量上限与超长文本处理（沿用现有输入约束，实现时确认）。
- 是否把立即发送接到语音侧已有的 interrupt 语义（首版不接）。
