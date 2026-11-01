# B 独立复审上下文与任务交接

2026-11-01 BUILD。用户在设计讨论后授权实施。代码 implemented；实际模型/原生目标接续仍 experimental，`feat-companion-isolated-review-context` 保持 false。未启动、暂停、恢复或改写真实用户目标、任务、额度、权限和数据库。

## 最终行为

生产入口仍为既有目标调度器、同一 B 模型和运行槽，不新增常驻智能体或新权限。

- 到期/事件唤醒后，已在执行的 A 复用现有 TaskReview；已经就绪的派发复用 DispatchReview。二者独立记录请求与决定，不再额外调用通用下一步复审。
- 需要 B 调查/规划/验收时，先进入独立复审上下文。输入包括当前目标/阶段、最新用户要求、计划/流程、行动规则、恢复状态、账本索引/检查点、增量消息和证据目录，以及上一份最终交接。
- 模型可请求按稳定引用回读本阶段消息、工作账本和工具原始结果；经当晚预算失败修复，取消固定复审轮数，每批最多三次只读回读，每项12000字符且可续页。有新增来源页时可继续，重复无新增先反馈，仍重复则保存调查并正常等待。原文输入保留最近六页，其他页保留引用/哈希索引及独立审计；有效未完成调查可跨轮接续。不执行 shell、业务写入、派单或其他高权限动作。需要现场事实时，交接一项具体核查任务，不冒充已取证。修复与证据见 `2026-11-01-companion-review-budget-audit.md`。
- 复审输出 execute / wait，以及 task、success_signal、facts+evidence_refs、unknowns、唤醒条件。程序绑定目标/阶段/工作轮、权限/流程/任务版本，不接受模型自选目标或数据库。
- 执行轮默认只接收任务简报、必要事实、用户要求、有效目标/计划/流程、权限与决定，以及当前任务控制状态；不复制复审的读取结果、旧B公告或账本正文。B 仍保留原有完整工具和优先交A职责。
- `goal_review_read` 提供当前可信目标阶段的复审 list/audit 和 source 原文回读。读取审计本身不算业务验收证据；既有 A 真实回执仍可按原版本条件验收，无需因为上下文变短而一律重跑。
- wait 沿原有目标/节点定时器登记，无业务 ReAct/派单；下一轮不把上一份等待决定生成的公开公告当作新变化。原有 tick/复审期限和公平调度继续有效。

## 一致性与审计

`companion_context_reviews` / `companion_context_review_events` 保存复审快照、模型抽象输入及schema、解析后的结构化结果、只读查询与回执、最终交接、取消/失败状态。目标记录不进入业务消息流，内容沿日志规则脱敏并处理工具输出中的带引号凭据字段。

记录标注 `langchain_messages_not_http_body`：这是 LangChain 层输入与解析结果，不是完整 provider HTTP 请求/响应或流式抓包。不能据此宣称已补齐所有接口原始报文、后台重试次数和费用统计。

模型查询前后和交接前复核快照；用户暂停、目标/阶段/权限/流程变化、最新消息、任务与成果状态变化会拒绝旧决策。真正的工具仍走原 Host 授权及动作前校验。失效复审不重开已经完成/取消的节点。排队接纳后刷新资料，避免把排队期间的新用户要求遗漏。

相关证据顺序修正：`companion_runs()` 返回新到旧，A证据取最近三轮再按旧到新装入有界窗口，避免取成最旧三轮或让新证据先被总窗口挤出。

## 自动验证

- 新增独立复审专项：20 passed。使用真实调度器、ChatRunSupervisor、持久SQLite、结构化模型替身及业务工具流替身；不冒充真实供应商行为。
- 伙伴及运行组合：361 passed / 8 skipped，23.93s。
  `PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_observer_discipline.py sidecar/tests/test_tools_catalog.py`
- 被跳过的实际Python→Rust工具桥显式开启后：8 passed，23.07s。
  `PYTHONPATH=sidecar TLB_TEST_COMPANION_RUST_BRIDGE=1 sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion_host_tool_bridge.py`
- 最后补充原文来源类型/审计层级标记后的针对性复查：70 passed，5.80s。
  `PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion_review_context.py sidecar/tests/test_companion_goals.py sidecar/tests/test_companion_resume_review.py`
- 覆盖：长结果与旧调查不进入执行输入但用户约束/引用保留；原文分页/范围隔离/伪造证据；暂停/新阶段/权限/流程/新要求/完成状态竞态；等待/重复tick不重复派单；A状态与派发不额外做通用复审；排队期间新要求；重启后接续最终简报、不重放调查；最新A回执顺序；凭据脱敏；客户端不能设置内部开关；审计读取不能冒充验收。
- 长记录夹具中执行输入比原完整状态JSON短，且原始结果仍可回读。这只证明形状与隔离正确，不证明真实模型的总token、成本或正确率已经改善。
- `git diff --check` 通过。仅后端/工具元数据改动，未修改UI或Rust实现，无需以无关前端构建替代此次验证。既有Starlette/httpx弃用警告未修改。

## 加载与原生验证（待完成）

需加载最新 sidecar（完整重启开发应用可确保），再由用户单独启用一个目标；本轮不代为启用。

1. 检查一次到期唤醒：先有独立复审，执行输入为internal_review_handoff，任务与用户要求一致。
2. 检查A在途只做状态复审，A回信后核验真实回执，不把等待或旧失败当作新任务。
3. 通过goal_review_read list/audit/source核对模型输入、最终决定和原文引用；确认调查没有重复进入执行上下文。
4. 插话修改要求、用户暂停、真实工具运行中修订/恢复；确认旧交接失效且不重复外部动作。
5. 在同类任务与相近模型/预算下比较有效推进、漏约束、重复工具、总调用成本和延迟。复审增加了模型调用，成本降低需要实测，不能只凭执行输入变短推断。

本增量不替代Host独立看门狗、统一token费用预算、退出应用后的后台运行或多日长跑验收。
