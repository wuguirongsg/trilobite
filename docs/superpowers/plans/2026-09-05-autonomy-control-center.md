# Autonomy Control Center and Minimal Closed Loop Plan

**Goal:** 从当前 observe-only 反射旁路迭代到一条可恢复、受预算、可在 Runtime 面板观察和控制的最小自主探索闭环。

**Architecture:** 保留 `/chat` 旁路观测；`AutonomyRuntime` 提供向后兼容的聚合快照。前台通过 Zustand 状态读取 `/autonomy/state`，右侧 Runtime 在“对话/自主”间切换，底部状态栏提供全局入口。随后依次加入持久化目标、调度器、单一真实传感器、受限观察器和 Outcome 反馈。

**Tech Stack:** Python 3.11 / FastAPI / pytest、React 18 / TypeScript / Zustand / Vitest、Tauri 2。

**Spec:** `docs/superpowers/specs/2026-09-05-autonomy-control-center-design.md`

## 全局约束

- 不编辑 `/Users/wuguirong/sourceCode/inknode`。
- 不阻塞或重新路由现有 `/chat`。
- UI 不展示未实现的自动执行、预算和调度状态。
- 外部不可逆动作继续使用现有授权机制。
- 自主状态持久化路径不得依赖当前工作目录。
- 每个迭代都必须有单元测试；开放自动执行前必须有时间回放与重启恢复测试。

## Iteration 0：让现有反射状态可见（当前迭代）

用户变化：底部状态从假数据 `LEVEL 2` 变为真实 `OFFLINE / OBSERVING / CANDIDATES N`；点击后在右侧看到模式、六类驱动、候选和最近事件。

- [x] 审计现有 autonomy runtime、`/chat` 旁路和 Runtime 面板。
- [x] 决定右侧 Runtime 使用“对话/自主”双模式，底部状态为全局入口。
- [x] 扩展 `/autonomy/state`，返回有界 `recent_events`。
- [x] 增加前台 autonomy 类型、状态派生函数和 Zustand store。
- [x] 增加只读 `AutonomyDashboard`。
- [x] 将 AgentPanel 非全页模式接入“对话/自主”切换。
- [x] 将 BottomStatusBar 的假 `LEVEL 2` 替换为真实状态和快捷入口。
- [x] 增加 Python 与 TypeScript 测试并运行 UI build。

退出条件：无需打开调试工具即可看到当前真实反射状态；sidecar 离线不会误报为自主在线。

## Iteration 1：结构化目标与议程

用户变化：候选卡会说明“为什么值得做、预计价值、成本、停止条件”，并能被合并、忽略或排队。

- [x] 新增持久化 `GoalSeed`、证据引用、预算和停止条件模型。
- [x] 增加候选合并、目标级去重、效用排序和状态转换。
- [x] 增加 `POST /autonomy/goals/{id}/dismiss|pause|resume`。
- [x] 控制中心展示目标队列及操作按钮。
- [x] 增加目标排序、合并、生命周期和重启恢复测试。（过期执行属于 Scheduler/Observation 阶段。）

退出条件：相同问题只形成一个可解释目标，用户能暂停、忽略和继续。

## Iteration 2：后台调度与时间连续性

用户变化：没有聊天消息时，Trilobite 也会按下一检查时间恢复目标；面板显示下一次唤醒和等待原因。

- [ ] 在 sidecar 生命周期内启动低成本 scheduler，关闭时可取消并落盘。
- [ ] 实现 drive tick、到期目标扫描、并发上限和全局暂停。
- [ ] 去除 `Path.cwd()` 持久化回退，缺少 app data 时明确降级/告警。
- [ ] 增加虚拟时钟、重启恢复、重复唤醒和关闭测试。

退出条件：跨进程重启保持目标和下一检查时间，且不会重复唤醒。

## Iteration 3：第一只真实传感器

用户变化：测试失败后无需复制错误到聊天，控制中心会自动出现真实事件和候选目标。

- [ ] 定义 test-run 事件适配器契约，优先接宿主已有测试/进程结果。
- [ ] 使用结构化退出码和错误类型替换字符串猜测失败。
- [ ] 保存日志引用而非把完整日志塞进事件。
- [ ] 增加相同失败聚合、成功恢复和日志缺失测试。

退出条件：一个真实测试失败可以在没有用户消息时进入议程。

## Iteration 4：受预算的最小主动观察

用户变化：目标会自己读取相关日志、检查 diff、运行一次白名单目标测试，并实时显示步骤和预算；不会随机搜索或修改代码。

- [x] 新增结构化 `ObservationIntent` 和硬预算计数器。
- [x] 实现只读测试诊断观察器：日志 → diff → 一次目标测试。
- [x] 将现有 Cognitive Agent 作为按需执行器接入，不复用聊天消息作为目标存储。
- [x] 控制中心显示活动步骤、已用预算、暂停和停止原因。
- [x] 增加预算耗尽、停止条件、取消和工具异常测试。

退出条件：重复测试失败可以完成一次无写入、有限、可中断的自主调查。

## Iteration 5：Outcome、反馈与用户注意力

用户变化：面板出现结论、证据、置信度变化和下一步；只有高价值结果或待决事项进入聊天。

- [x] 新增持久化 `OutcomeEvent`。
- [x] 更新不确定性、目标推进、下一检查时间和能力缺口。
- [x] 增加用户采纳/忽略反馈，记录无效打扰。
- [x] 增加注意力 inbox 与结果消息卡。
- [x] 增加 outcome 回放和阈值反馈测试。

退出条件：探索结果会改变后续目标和唤醒，而不是每次从头开始。

## Iteration 6：长期运行硬化

用户变化：应用重启、日志重复和状态损坏不会导致失忆、重复通知或无限调用。

- [x] 增加事件/冷却/计数/目标保留与压缩策略。
- [x] 状态损坏隔离、健康告警和最近健康快照恢复。
- [x] 24 小时虚拟时间回放、并发、崩溃恢复和循环检测。
- [x] 建立有价值发现率、无效打扰率、证据覆盖率和资源效率指标。

退出条件：通过长时间回放，且所有动作均可追溯、可停止、可恢复。

## Iteration 7：进化实验入口（不在当前执行范围）

用户变化：重复能力缺口可以形成可审计的变体实验，但不会直接覆盖稳定版本。

- [ ] 从失败聚类形成 capability gap。
- [ ] 实现 Generation Manifest、隔离工作树、固定评测和父代比较。
- [ ] 实现晋升指针、健康监控和自动回退。

退出条件：至少一个 prompt/skill/tool-routing 变体在固定评测和真实任务上稳定优于父代。
