# 伙伴三方对话实施复基线（2026-10-19）

- 阶段：PLAN 复核；状态：planned，未实施本计划的 C01–C07
- 原计划：`docs/design/2026-09-30-companion-three-party-implementation-plan.md`
- 本文只修订实施路径；用户↔B、B↔A 双向持久消息、运行中插话和三列工作台的产品目标不变。B 的长期自主欲望仍延期。

## 结论

保留原七个 feature ID 与验收终点，但不能照原文的文件映射直接开发。9 月规划后，普通聊天、模型准入、项目工作区、浏览器任务和前端消息载荷都发生了增量变化；A/B 专用路径本身仍是旧实验实现。先在 C01 内冻结新的身份/存储契约，再做 C02；C03 完成后先接一个可用的三列纵向切片，再完成 A/B 自动往返和插话门控。所有 `feat-companion-message-ledger` 至 `feat-companion-three-party-verify` 当前仍为 `passes=false`。

## 与 9 月计划相比的代码事实

| 边界 | 2026-10-19 源码核对 | 对计划的影响 |
|---|---|---|
| A/B 实验链 | `server.py:inner_loop_start` 仍要求 `goal`、以父 `session_id` 启动外层 run；`InnerAgentController.run_loop` 仍串行等待 `run_a` 结束再把叙述给 B；`InnerAbView` 仍有独立初始目标和运行历史 | C03/C04 必须新建消息驱动路径；旧 run 只作为兼容历史，不把其事件直接解释成新 A/B 消息 |
| 同会话准入 | `ChatRunSupervisor.start` 以 `req.session_id` 同时当 `conversation_id` 和准入 key；`ChatAdmissionController.reserve` 仍对该 key 单活动 | C02 仍是阻断点。内部 `execution_lane` 必须与受信父会话/项目作用域分离，普通 `/chat` 忙碌语义维持 |
| 消息真相源 | UI 的 `chatRunClient.startChatRun` 仍把客户端组装的全部历史 POST 到 `/chat`；Host `save_conv` 持久化消息 JSON；`runs.db` 的 `seq` 仅在单个 run 内单调 | C01 不能把 run 事件当两条消息流，也不能以客户端 `role`、`origin` 或正文证明发送者。新 B 双流需一个权威消息账本、提交幂等键、各流序列和消费位置；Host 只保留会话元信息/权限绑定。旧聊天须显式兼容 |
| 来源与安全 | `ChatRequest.origin` 是可由请求体填写的字段；sidecar `CORSMiddleware` 仍为 `allow_origins=["*"]`。新增的浏览器路由有 `Origin` 检查，但那只保护其自身路由 | C01 用户消息应由受信 Host 入口验证伙伴窗口/会话 owner 后盖来源，通过不暴露给普通请求体的内部通道提交；A/B 来源只由内部执行器生成。不能复制浏览器的 Origin 检查作为发送者证明 |
| 项目作用域 | 10 月项目路径空间迁移后，工具仍经 `resolve_scope_for_session` 向 Host 查询父会话绑定；可见浏览器 Profile/checkpoint 也按 `conversation_id` 隔离 | C02 不得把 `:a`/`:b` 派生 ID 传给工具作为授权会话，否则丢绑定或生成错 Profile。持久记录应分别有 `parent_conversation_id`、`task_id`、`lane_id`，由服务端映射，不让客户端自选 lane |
| 可复用运行底座 | `ChatRunStore` 已有 `run_id + seq` SSE 重放、取消与重启后 `interrupted`；10 月并发修复把部分阻塞准备移出事件循环，并冻结每 run 模型池目标 | 复用 run 事件作工具证据及 A/B 运行监控；消息/任务状态要独立建表，可在同一个 `runs.db` 事务边界内实现。B 决策与 A 执行需适配现有模型池和取消语义，避免嵌套占槽/自锁 |
| 副作用恢复 | 浏览器工作流已有 revision、未知外部动作登记与重新观察门，但该存储只按浏览器会话工作；通用 ReAct 的非授权工具可并发执行，授权工具在批准后执行 | C05 可复用“先记未知、再核对”的模式，不能直接复用浏览器表当通用 A/B 状态。A 每次工具实际启动前和审批返回后都须检查任务版本；已开始的副作用须记录真实结果或待核对 |
| 前端范围 | `CompanionWindow` 仍为左侧 `HistoryPanel` 加互斥 `AgentPanel`/`InnerAbView`；普通聊天已增工具历史、A2UI/SNN 来源等载荷 | C06 复用消息块/工具卡片的呈现组件和会话索引，不复用 `AgentPanel` 的 `/chat` 发送控制器充当 B。新 B 聊天要从新账本订阅；旧伙伴聊天不能重标为 B 的历史 |
| 其他新能力 | SNN 工具预取目前只在 `req.origin == "user"` 时运行；浏览器与 A2UI 有各自任务/提交门 | 新 B/A 内部运行使用服务端生成的明确来源，不无意触发用户回合 SNN；浏览器/A2UI 若在 A 工具集内使用，仍必须遵守各自授权和项目/任务版本门 |

## 修订后的实施顺序（沿用 C01–C07）

1. **C01 消息账本与可信入口**：先定义 `parent_conversation_id / task_id / thread_id / message_id / seq / sender / channel / revision / status / idempotency_key`，将新用户↔B、B↔A 消息和消费游标持久化。Host 对伙伴 owner/项目绑定盖章；sidecar 内部执行器盖 A/B 来源；拒绝客户端填写的身份、任务状态和 lane。旧 `save_conv` 历史保留为 legacy，不双写同一段新聊天正文。先验身份伪造、重复提交、重启与跨项目隔离。
2. **C02 分离准入 lane 与授权会话**：新 companion 调度器为 B、A 各分配服务端 ReAct 运行 lane；`req.session_id` 或显式 `scope_session_id` 始终指向 Host 权威父伙伴会话，`lane_id` 仅用于活动运行准入/串行。B 同会话单轮串行、同任务 A 单执行，B/A 可并行；模型池限额和人工审批不绕过。旧 `/chat` 保持同会话单活动。
3. **C03 B 用户入口**：新伙伴会话中栏改为 B 收件箱。B 每次先基于可信触发信封及有界相关历史运行完整 ReAct 循环，再决定 `reply_user / message_A / both / wait`；用户任务由 B 建目标和完成信号，不伪造长期欲望。旧普通伙伴对话明确标记/兼容查看，不能悄悄变成 B 说过的话。
4. **C06 第一段纵向 UI**：左列用户↔B 列表，中列真实 B 消息/常开输入，右列任务空状态和已有 B→A 消息/运行事件。此时先能看到可信消息流，不把尚未接通的 A 中途往返显示为已实现。
5. **C04 A/B 自动往返**：A 复用 ReAct 工具，但一次只执行有界片段；进度/问题/结果以 A→B 消息提交，B 回复唤醒下一段 A；工具事件留在 run 事件账本并关联触发消息。持久调度、预算和重启恢复不可依赖单个常驻 `InnerLoopHandle`。
6. **C05 插话和版本门**：进度查询读真实快照且不取消 A；方向修订递增 task revision，停止/取消有真实中间态。工具提交前、审批返回后复核版本；旧结果标记 `superseded`，结果不明先核对，不自动重放副作用。
7. **C06 收口与 C07 实机验收**：右列补完整双向消息、任务选择、折叠证据、状态、窄窗和重连去重；然后跑真实 Tauri 多轮、插话、授权、项目隔离、重启恢复及旧历史兼容。C06 最终 `passes` 仍须等 C04/C05；C07 等前六项。

## 2026-10-20 纠偏（experimental）

用户明确 A、B 都必须是完整的 ReAct 智能体。先前 C03 仅让 B 用无工具结构化模型决策，和该要求不符。当前增量已把 B 每条用户/A 消息的处理改为 `research_agent.run_chat` ReAct 调查，使用父伙伴会话既有权限和工具；调查结果再进入结构化消息路由。A 继续在独立 ReAct lane 执行，B 给 A 派任务仍通过可信双流账本中的普通消息完成，不是 A 工具调用。A 执行时 B 可处理新的用户消息。B 的 ReAct run 使用触发消息确定性 turn ID；失败/中断后不自动重放可能已有副作用的工具操作，而是提示用户核对后重新发起。真模型、桌面应用及通用工具副作用版本门仍待 C05/C07 验证；本增量不改变 `features.json` 状态。

## 本次恢复开发的第一步

从 C01 开始，不先改三列静态 UI。第一提交应只建立权威数据契约/持久化和受信提交路径，并带来源伪造、幂等、序列、重启、owner/项目隔离的回归；尚未打通 B/A 调度时 `feat-companion-message-ledger` 保持 `passes=false`，直至其原验收全部满足。实施前重新核对 Host command 的窗口来源约束和 sidecar 内部通信方式，避免把普通 HTTP `Origin` 或客户端字段当身份凭据。

## 验证记录

2026-10-19 在当前工作树运行 `sidecar/.venv/bin/python -m pytest sidecar/tests/test_inner_agent.py sidecar/tests/test_chat_admission.py -q`：21 passed。仅证明旧 A/B 实验和准入回归仍可运行，不证明新三方模式已实现。当前工作树未改运行代码。
