# B → A 及时任务投递

日期：2026-10-28。代码 implemented；完整真实模型原生闭环 experimental，`feat-companion-timely-delegation.passes=false`。

## 行为变化

之前先执行完整 B ReAct，再决定是否派发，因此 B 可能已完成全部编码才进入委派选择。现在：

- 计划节点保存执行者，默认 A；B 直接承担调查、验收或小型处理时记录理由，完整 ReAct 与执行工具保留。
- 已就绪、项目明确且无旧任务/不确定副作用的 A 节点，在启动 B 的工具循环前直接投递。
- B 需补查项目或恢复事实时，可在本轮独立调用 `companion_task_dispatch`。这是持久任务消息的投递入口，返回任务和消息回执，不同步等待 A 的执行结果。
- 投递复用已有 Host 项目签发、目标/阶段/行动规则/流程版本校验、任务关联、消息、A 队列和调度。成功后立即结束当前 B 自主轮，不再执行后续 B 写入或进行第二次回合末结构化派发决策。
- 混合调用派发与其他工具的一批不执行，要求单独投递；切换项目原有规则保留。成功交接在运行摘要中记为完成，意外关闭仍为中断。
- A 独立运行，用户仍可与 B 对话；A 回报后复用 B 证据验收。A 的完成陈述本身不使目标完成。
- 新工具已补中英文名称、说明、图标及设置工具目录。普通聊天不能借此入口启动停止的自主目标，A 不能反向使用本入口。
- 旧节点增量迁移默认执行者 A；不重置阶段、历史和停止状态，不改写用户已发布的流程。

## 自动化验证

后端组合 **207 passed**（17.18s）：

```text
PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q
  sidecar/tests/test_companion_timely_dispatch.py
  sidecar/tests/test_companion_goals.py
  sidecar/tests/test_companion_a.py
  sidecar/tests/test_companion_b.py
  sidecar/tests/test_companion_messages.py
  sidecar/tests/test_companion_task_status.py
  sidecar/tests/test_companion_procedures.py
  sidecar/tests/test_companion_procedure_execution.py
  sidecar/tests/test_companion_execution_controls.py
  sidecar/tests/test_companion_goal_activation.py
  sidecar/tests/test_companion_goal_phases.py
  sidecar/tests/test_companion_goal_conversations.py
  sidecar/tests/test_companion_goal_decisions.py
  sidecar/tests/test_companion_scheduling.py
  sidecar/tests/test_companion_lanes.py
  sidecar/tests/test_companion_project_selection.py
  sidecar/tests/test_chat_observer_discipline.py
  sidecar/tests/test_tools_catalog.py
```

新增专项覆盖：任何 B ReAct 前的明确节点投递；调查中投递即结束；真实 `run_chat`/`observe_chat` 执行器配确定性模型消息验证混合调用不写入、单独投递后不再推理或写文件；B 自行处理的理由/工具保留；Host 签发期间停止、行动规则/流程/目标阶段变化不派发；同消息并发重试共用一个回执；不同阶段/轮次、普通聊天和 A 无法借用通道；旧表并发迁移保留状态；正常交接与意外中断摘要区分。

原有组合继续覆盖 A 独立执行、运行中用户与 B 对话、修订停止、消息回报、A 结果进入 B 核验、无工具证据拒绝完成、并发限额和公平性。扩大组合首次发现既有路由测试读取了其他用例遗留的全局消息库，导致无 `chat_runs`；该测试现将消息库及 supervisor 显式绑定同一临时库，修复测试隔离后全部通过。没有放松生产校验。

前端 **38 passed**：CompanionWorkspace、CompanionPresentation、InnerAbView；`npm run build`（含 TypeScript）通过。保留既有 Browserslist、包体积和动态导入警告。首次 TypeScript 检查撞到另一任务正在编辑的机器人组件；该任务提交后生产构建通过，本轮未修改那部分文件。

所有运行测试使用临时数据；Host 签发接口及模型响应为测试替身。没有为验证而启用、重放、修改真实用户目标，没有中断真实 B，也没有运行真实付费模型。自动化通过不等同原生模型闭环验收。

## 原生短测（待用户）

更新后重启 Python sidecar 并加载最新 UI。没有本轮 Rust 变更；不要在真实任务有未核对副作用时直接重放。

1. 只启用一个小型用户目标，要求实际产物与可执行验证；其他目标保持原状态。
2. B 调查并形成计划后，在 B 自行大量编码之前，应看到 B→A 任务消息及独立 A 执行轨迹。项目未知时先看到 B 确认项目，再投递。
3. A 执行期间询问 B 进度，B 可回复/查询 A，A 的任务继续。
4. A 报告文件和测试结果；B 对照实际证据验收。验证失败应安排返工，不能仅复述 A 的“完成”。
5. 停止该目标，确认不再提交新任务；恢复后核对现状再继续，避免重复执行。

旧目标中已结束或等待核验的节点不会被强制重派；B 明确自办的步骤仍可使用完整工具。派发持久化继续复用既有多步事务/重启核对，不声称新增跨进程 exactly-once outbox；异常断电窗口的完整保障仍属于原 R03/R11 的待验收项。

## 后续方案

C 独立生成验证方案与测试、B 最终决策的扩展已记录为 deferred，见 `../design/2026-10-28-companion-delegation-delivery.md`。本轮未接入 C。
