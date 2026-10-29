# A 回信作用域与 B 重复复审修复

日期：2026-10-29。BUILD/FIX。运行代码 implemented；真实模型/原生接续效果 experimental，待重启 sidecar 后验证。features.json 保持原值。

## 真实链路核查（只读）

数据来源为正在运行实例回执及其 `.trilobite-dev/trilobite-chat/runs.db`，使用只读 SQLite 连接，未启停目标、重放消息、修改额度或写入真实任务。

- TUI 用户目标 `caa02688-f758-4ebb-a9a8-000357133fd8` 的 B 对话为 `companion:b:goal:21bcfd1e3369a4fd20090611de1d5fe5`，属于全局 B：对话本身不永久绑定项目，A 按任务取得项目授权。
- 2026-10-29 13:29:16 与 22:31:38，两条 A `result` 消息都携带真实任务项目 `e751948de788ab6a` / binding_version=1。对应 A run `d56c40d6-2e93-4075-8a7d-c4436da05ec9` 与 `168542f3-8776-4692-9b84-7a58ac074a75` 均为 completed，分别有 101 / 53 条 tool_end；completed 不代表业务验收通过。
- 两条结果随后均触发 `b-scope-changed:<source-message-id>`，B 返回“项目绑定已变化”，并将 waiting_for_b 的任务改为 blocked。原因是 B 收信沿用了 A 消息项目作为自身运行的 expected_scope，与全局 B 的无绑定作用域冲突；结果尚未进入正常目标验收分支。
- 同一个验收节点先后关联四个同名 A 任务，当前 attempts=2。误报 blocked 会引出失败诊断和重派，构成重复推进的明确原因之一。不能据此认定所有重复测试都是无效：B 曾在多次 pytest 中发现偶发失败，核验和有据修复本身有必要。
- 22:22–22:30，B 多次追加“A 还在同一条任务上改…”；持久复审间隔实际为 420 秒。`ReviewStore.due` 却在工具完成序号变化且距上次超过 60 秒时提前触发，叠加模型耗时后约每 70 秒复审一次；每次 wait 又无条件写入用户聊天，造成刷屏、模型消耗及上下文污染。
- 核查时当前目标 stage=policy_blocked。行动规则未到期，但 max_tool_calls=500，对应目标 usage=500，已用尽。频繁复审主要增加模型轮次，不能将这些模型调用直接等同于工具 usage 或费用。额度不会因本次修复自动补回。

## 修复

1. 全局 B 接收 agent_a 消息时，B 运行仍按父对话无绑定作用域准入；原始消息、任务项目和版本保持不变。普通已绑定对话和用户消息仍使用原绑定检查，实际项目变化继续拒绝。目标结果继续经过当前任务版本/目标阶段检查，再交给自主 B 核验，不能由 A 自述直接完成节点。
2. 普通工具进展不提前覆盖已登记的复审时间。任务/控制/运行状态及用户要求变化仍可立即唤醒，定时复审仍保留。
3. 正常运行中的 wait 只保存复审状态和工作账本，不追加用户消息或 token。状态/要求变化，以及暂停、恢复、修订等干预继续公开；内部记录可供接续与审计。没有删除历史对话。

## 验证

- 首轮定向：test_companion_b.py + test_companion_resume_review.py，51 passed。
- 组合：`PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_observer_discipline.py`，319 passed / 8 skipped。跳过的是显式开关控制的跨语言工具桥。
- 真实跨语言：启用 `TLB_TEST_COMPANION_RUST_BRIDGE=1` 单独运行 test_companion_host_tool_bridge.py，8 passed。
- 最终补充旧版本/旧阶段回信用例后，test_companion_resume_review.py，27 passed。新增用例通过真实 ChatRunSupervisor 准入消费全局目标结果、问题、阻塞报告；旧版本/阶段仍被拒绝接续，收信不重复派发、不直接通过业务验收。
- 复审回归覆盖工具序号前进不提前唤醒、重启沿用期限、到期仍能复审、连续 wait 不产生聊天但保留账本，以及状态/用户要求变化即时通知。现有用户暂停和竞态回归继续通过。
- git diff --check 通过。无前端/Rust运行代码变更；未修改已有 CompanionRobot.tsx 外观变更。

## 原生接续（待验证）

1. 重启 sidecar 加载本次 Python 修复，选择一个小目标，确认正常 A 结果进入 B 验收而非 scope_changed；验收仍要检查真实工具产物。
2. A 持续执行时，普通工具活动不触发每分钟模型复审，“继续等待”不再刷入聊天；实际暂停、阻塞、用户新要求能及时反映。
3. 现有 TUI 目标需在目标管理更新行动规则额度后才能继续。旧 scope_changed 对应消息已经消费，本次没有自动恢复它们或将旧结果直接判定成功；接续应按现存执行记录/产物核对，再选择下一步，不能为恢复而盲目重派。

本次不宣称伙伴真实长任务、整体经理判断或 Host 独立看门狗验收完成。
