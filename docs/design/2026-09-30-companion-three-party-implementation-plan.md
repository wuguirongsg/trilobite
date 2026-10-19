# 伙伴三方对话与三列工作台：实施计划

- 日期：2026-09-30
- 阶段：PLAN → BUILD
- 状态：已排入本 Sprint；下列切片尚未实现，完成状态只看 `.harness/state/features.json`
- 依据：`docs/design/2026-09-30-companion-interruptible-ab-conversation.md`、`docs/design/2026-09-30-companion-three-column-workspace.md`
- 2026-10-19 复核：实施顺序和代码边界以 `docs/design/2026-10-19-companion-three-party-rebaseline.md` 为准；本文保留原始任务拆分与验收目标。

## 本轮交付边界

用户在同一伙伴会话里持续与 B 聊天；B 可决定是否创建有目标与完成信号的 A 任务，通过持久 B↔A 消息与 A 往返。A 执行工具时用户仍可向 B 问进度、修订或停止任务。左列用户↔B 会话列表，中列用户↔B 聊天，右列所选任务的 B↔A 消息与工具证据。B/A 自动继续直到任务完成、暂停、阻塞或预算耗尽；跨 sidecar 重启从持久状态恢复，不能重放不确定的外部副作用。

本轮没有 B 的长期自主欲望、无用户新消息时自发生成新目标、SNN、自动审批 Reviewer 或任意脚本自动授权。用户给 B 的方向是本轮任务来源；B 不为它虚构内生欲望。仍保留现有人工工具审批，阻塞原因可见。多条 A/B 任务可保留历史，同一用户↔B 会话首版仅一个活动 A 任务，降低冲突面。

## 现状与必须先解开的边界

| 现状 | 影响 | 处理 |
|---|---|---|
| `ChatRunSupervisor.start` / `chat_admission.reserve` 以 `session_id` 作为单活动槽 | A/B 外层 run 占槽，用户新消息遇到 `conversation_busy` | 拆分执行 lane 与授权用的父伙伴会话 ID；B 串行、A 单任务串行 |
| `/chat` 从 UI 接受完整消息历史，sidecar CORS 为 `*` | 请求体 `sender/origin/role` 不能证明来自用户或 A | 用户消息由受信 Tauri/Host 入口盖来源；A 消息仅由内部执行器盖来源；写入端点验证与拒绝伪造 |
| `inner_agent.run_loop` 等 `run_a` 完成才把文本摘要给 B | A 不能中途发进度、追问，B 也无法随时修订 | 持久任务/消息收件箱 + 唤醒调度；一条消息驱动一段有界 Agent 活动 |
| Host `save_conv` 保存普通聊天 JSON 与伙伴会话元信息；sidecar `runs.db` 保存运行事件 | 直接双写两份聊天原文会产生冲突 | 新双流消息以单一持久账本为权威，Host 会话索引继续维护 owner/项目绑定/标题；旧聊天保留兼容读取 |
| `CompanionWindow` 互斥切换 `AgentPanel` 与 `InnerAbView` | 用户不能同屏插话和观察 A/B | 增量改为左列表 + 中 B 对话 + 右 A/B 任务轨迹 |

## 切片与验收

| 顺序 / feature | 交付 | 核心验收 |
|---|---|---|
| C01 `feat-companion-message-ledger` | 可信来源与持久任务/消息契约 | 用户/A/B 消息由服务端标记 `sender`、`channel`、`task_id`、单调 `seq` 与 `message_id`；相同消息重试不重复；伪造发送者拒绝；左栏 owner/项目绑定不串；重启后未消费消息仍在 |
| C02 `feat-companion-execution-lanes` | B 用户/控制 lane 与 A 执行 lane 分离 | A 工具运行时同一伙伴会话能接收用户新消息；B 决策串行，A 同一任务仅一个执行；执行 lane 不改变 Host 权威项目作用域或放宽工具授权；普通 `/chat` 忙碌语义保留 |
| C03 `feat-companion-b-chat-routing` | B 成为中栏用户入口并选择答复/委托/等待 | B 基于可信触发来源和有界上下文给用户答复、给 A 发任务消息、两者兼做或等待；A 不是 B 的工具；用户任务不产生伪欲望；B 的可见答复/任务关联可重放 |
| C04 `feat-companion-ab-dialogue` | A/B 双向消息与有界自动续跑 | A 复用现有 ReAct/工具链，可以中途发进度/问题/结果；B 的回复唤醒 A，A 的回报唤醒 B；无须用户逐轮点击；工具事件挂到 A/B 消息；完成/阻塞/轮次成本预算真实可见 |
| C05 `feat-companion-task-interruption` | 用户插话、版本修订与安全取消 | 进度问答不打断 A；改方向递增 revision，旧指令/待执行副作用失效；进行中工具受管取消或如实报告实际结果；人工审批等待仍可处理，不把拒绝/超时伪报完成；重启不重放不确定副作用 |
| C06 `feat-companion-three-column-ui` | 三列同屏、恢复与任务选择 | 左列只列用户↔B，会话切换使中/右同步；中栏输入始终可用；右栏按任务展示 B↔A 双向消息、目标/完成信号、来源/版本/状态及可折叠工具证据；无任务空状态、窄窗收合、重连按 seq 去重；旧轨迹可回看 |
| C07 `feat-companion-three-party-verify` | 真实应用收口 | 真 Tauri 伙伴窗口跑通用户→B→A→B→用户两轮、A 中途追问 B、用户问进度/改方向、项目隔离、审批、重启恢复、历史迁移；Python/Rust/UI 回归和构建记录；仅自动测试不置实机验收为通过 |

C01→C02→C03→C04→C05 为运行契约主链；C06 可在 C03 后增量接 UI，但完成依赖 C04/C05；C07 等前六项。每项独立提交，`passes` 仅在各自验收满足时改为 `true`。保留旧 A/B 实验路径直至新路径通过真实应用验收，不做一次性全量 UI 或 Agent 内核重写。

## 关键实现位置

- Host：`src-tauri/src/commands/conv_history.rs` 保留会话 owner/项目绑定；新增受信用户消息提交命令及来源校验，防止任意前端/sidecar 请求伪造用户。Host/sidecar 间使用不暴露给模型和普通请求体的内部鉴权。
- Sidecar：在 `core/` 增量添加任务/消息账本与 B/A 调度；`server.py` 增加任务/消息/事件接口；`chat_run_supervisor.py` 与 `chat_admission.py` 拆分 lane 和授权会话；`inner_agent.py` 的 B 取证与 A ReAct 可复用，但不再以外层长 run 占住用户会话。
- UI：`CompanionWindow.tsx` 负责三列布局和选中会话；复用 `HistoryPanel`、聊天消息与工具卡片，新增 B 对话及 A/B 任务面板和客户端订阅。现有 `AgentPanel` 普通主智能体入口保持可用，旧伙伴历史明确标记兼容模式。
- 测试：先测消息身份/幂等/恢复和 lane 并发，再测 A/B 有界往返、修订与取消，最后做真实 Tauri 验收。现存与本计划无关的工作区前端改动不纳入提交。

## 需要明确记录的状态

任务 `queued / running / waiting_for_B / waiting_for_user / awaiting_auth / paused / completed / blocked / cancelled / interrupted`；消息 `received / consumed / replied / superseded`。进度答复引用已提交事件；模型输出不是权限来源。若重启时某工具结果未知，先进入 `interrupted` 并核查证据，不重放有副作用调用。
