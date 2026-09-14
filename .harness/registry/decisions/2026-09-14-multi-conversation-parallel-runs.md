# 多对话任务并行运行架构

- 日期：2026-09-14
- 状态：Proposed，未排期
- 本次范围：架构设计；未修改运行代码、Sprint 或 `features.json`

## 结论

并行能力应定义为：不同 conversation 可以并行执行；同一 conversation 同一时刻只允许一个活动回合；所有运行都有独立 `run_id`、状态、事件序列、取消句柄、授权请求与审计记录。首版不支持同一 conversation 内多个回答同时生成，否则消息顺序、工具副作用和上下文基线无法稳定定义。

推荐采用 sidecar 自有的 `ChatRunSupervisor`，而不是只在 React 中保存多个 `AbortController`。Supervisor 负责排队、并发配额、生命周期、事件持久化与重连；React 只订阅并投影选中 conversation 的运行状态。这样切换页面或 AgentPanel 重新挂载不会丢失任务，也为后续后台伙伴任务复用同一运行底座。

## 当前阻塞点

1. `ui/src/stores/agentStore.ts` 只有全局 `streaming: boolean` 和一份 `messages`；任一 conversation 执行都会禁用所有 conversation 的输入。
2. `ui/src/components/AgentPanel.tsx` 只有一个 `activeRunRef`、一个 `authRequest`，SSE 事件通过闭包更新“最后一条 assistant 消息”；并行后会出现停止错任务、授权覆盖和事件投递错位。
3. `src-tauri/src/commands/conv_history.rs::save_conv` 对共享 `index.json` 做无锁 read-modify-write，且正文与索引都直接 `fs::write`；多个 conversation 同时保存可能丢索引更新或留下半写文件。
4. `edit_file` 采用“读全文→本地修改→整文件覆盖”，没有版本前置条件；两个任务修改同一文件时后完成者会静默覆盖前者。
5. sidecar 已按 `run_id` 注册取消任务，并通过 `ContextVar` 隔离 LLM session、技能和工具包状态，但尚无正式运行账本、准入控制、重连事件流或共享资源冲突策略，不能视为端到端并发安全。

## 运行模型

`ChatRun` 至少包含：

- `run_id`、`conversation_id`、`turn_id`
- `status`: `queued | running | awaiting_auth | completed | failed | cancelled | interrupted`
- 请求时冻结的模型配置、conversation/project scope、能力策略
- `created_at`、`started_at`、`finished_at`、`last_event_seq`
- `cancel_requested`、错误和停止原因

约束：

- 数据库唯一约束保证一个 conversation 只能有一个非终态 run。
- 全局并发上限可配置；建议云模型首版默认 3，本地模型默认 1，并允许 Provider profile 覆盖。
- 超出容量的任务进入 FIFO 队列；UI 明示 `queued` 和位置，不伪装成正在执行。
- 相同 `turn_id` 重试必须幂等返回原 run，避免双击或网络重试创建重复任务。

## Sidecar 改造

新增 `ChatRunSupervisor`：

1. `start(req)` 持久化 queued run，校验 conversation 单运行约束并创建后台 task。
2. task 获得 Provider/全局 semaphore 后调用现有 `_observe_chat(req)`；每个 SSE payload 写入带单调 `seq` 的事件表并广播给订阅者。
3. 浏览器订阅断开只移除 subscriber，不取消后台 run。
4. `cancel(run_id)` 只取消目标 task，写入终态事件；重复取消幂等。
5. sidecar 重启时把遗留 `queued/running/awaiting_auth` 标为 `interrupted`。首版不自动重放可能有副作用的回合，只允许用户从最后稳定消息显式重试。

建议 SQLite 表：`chat_runs`、`chat_run_events`。事件主键为 `(run_id, seq)`，并为 `(conversation_id, status)` 建索引。事件至少保留到 conversation 已提交最终消息；随后可按保留策略压缩。

API 建议：

- `POST /chat/runs`：创建或幂等取得 run，返回状态及队列位置。
- `GET /chat/runs/{run_id}`：读取状态。
- `GET /chat/runs/{run_id}/events?after_seq=N`：先回放再 SSE 订阅，支持重连且不重不漏。
- `GET /chat/runs?status=active`：应用启动后恢复任务列表。
- `POST /chat/runs/{run_id}/cancel`：取消单一运行。
- 旧 `POST /chat` 可暂时作为“创建并立即订阅”的兼容包装层。

## 前端改造

把 `AgentPanel` 内的执行闭包抽到应用级 `ChatRunClient/Manager`，生命周期独立于组件挂载。`agentStore` 拆为：

- `selectedConversationId`
- `conversationsById[conversationId].messages/draft`
- `runsById[runId]`
- `activeRunByConversation[conversationId]`
- `pendingAuthByRun[runId][]`

消息新增稳定 `message_id`、`turn_id` 和可选 `run_id`。SSE reducer 按这些 ID 更新目标 assistant draft，不再修改“最后一条消息”。AgentPanel 只派生当前 conversation 的 `isRunning`；切到另一个无活动 run 的 conversation 后输入立即可用。

历史列表需要显示 running/queued/awaiting-auth/failed 徽标，并支持定位、取消对应任务。授权请求改为全局 Attention 队列，每条明确来源 conversation、run、工具和参数摘要；多个授权不得互相覆盖。

## 持久化与共享副作用

首版至少完成以下安全补强：

1. conversation 历史所有 save/bind/delete/compress/index 操作共用 Host 级锁；正文和 `index.json` 使用临时文件 + 原子 rename。长期应迁入 SQLite/追加式消息表。
2. 同一路径文件修改使用资源键 `workspace:<canonical-path>` 串行，或要求 `expected_hash/revision`；版本不符返回 conflict，让 Agent 重新读取和合并，禁止静默覆盖。
3. 项目/数据库写入沿用事务、revision 和 idempotency key；没有这些保护的写工具先标为 exclusive。
4. user memory 等当前“每次创建 store、每实例一把锁”的 JSONL 写入改为进程级按路径共享锁或 SQLite，否则多 run 的锁不能互斥。
5. 每个工具调用审计记录必须包含 `run_id`、`conversation_id`、资源键和授权 receipt。不可逆动作仍逐项授权，不能因为并行而扩大权限。

## 实施顺序

### Slice A：进程内可用并行

- 前端 per-conversation run map、稳定 message/run ID、独立停止与授权队列。
- sidecar 准入 semaphore 与 run 元数据；仍可沿用现有 SSE。
- Host conversation history 加锁和原子写。
- 验证两个 conversation 同时流式输出、切换和单独取消。

### Slice B：可重连后台运行

- `ChatRunSupervisor`、SQLite run/event ledger、可重放 SSE API。
- 页面卸载/重挂后恢复；sidecar 重启明确标记 interrupted。
- 旧 `/chat` 兼容迁移。

### Slice C：共享资源并发安全

- 工作区 path lock 或 expected revision。
- 审核所有 JSON/JSONL 全局 store、计划/记忆/索引写入。
- Provider 速率限制、退避、队列公平性和诊断 UI。

## 验收标准

- A、B 两个 conversation 可同时 running，SSE token/tool/auth 事件只进入各自消息。
- 切换 conversation、切换应用视图或 AgentPanel 重新挂载不会停止或遗失任务。
- 停止 A 后 B 继续；重复停止与重复创建请求幂等。
- 同一 conversation 的第二次发送被明确拒绝或排队，不产生交错回答。
- 两个并发授权都可见且决定路由正确，不发生覆盖。
- 并发保存两个 conversation 不丢历史索引；杀进程不会留下半写 JSON。
- 两个任务编辑同一文件时要么串行，要么一方收到版本冲突，不能静默覆盖。
- 本地模型按安全上限串行，云模型在配置上限内并行；限流和排队状态可诊断。
- sidecar 重启后非终态 run 变为 interrupted，并保留已产生事件和副作用审计，不自动重复执行写操作。

## 与现有方向的关系

这项能力不应只服务聊天 UI。后续 `CompanionInvestigator`、动态 Workflow 和自主探索任务可以复用 `ChatRunSupervisor` 的通用运行账本、配额、事件、授权与资源冲突层，但各自仍使用不同 prompt、工具策略和输出契约。当前 OrganismCore Sprint 不应被本提案隐式扩项；需用户确认后另行 PLAN 并写入 `features.json`。
