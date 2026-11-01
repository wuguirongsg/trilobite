# B 复审读取预算失败排查

2026-11-01 VERIFY → FIX。最初只读排查结论 confirmed；用户随后授权修复，下文保留原始证据与当时行为。运行修复 implemented，真实模型效果仍 experimental；未操作真实目标、任务、权限、额度或 features。

## 真实证据

只读查询 `~/.trilobite-dev/trilobite-chat/runs.db`，目标 `caa02688-f758-4ebb-a9a8-000357133fd8`（TUI）：

- 22:51:40 创建复审 `909f1495-41d5-4c97-8611-51ede203c01c`，run `addc1a30-305a-4493-8e90-3d2169c0b299`。
- 22:54:57 创建复审 `98a66491-fced-4582-a636-fddc3389238f`，run `315aa516-f39e-4998-a005-fb4a3b463635`。
- 两次 purpose=next_task/status=failed，result 均为 `review_read_budget_exhausted`。模型为 opencode / deepseek-v4.1-flash。
- 每次模型均成功返回三次结构化 `action=inspect`；前两轮分别读取 5 条和 6 条资料，第三轮都请求读取同一组三条历史 A 工具回执，未执行即失败。
- 两次业务 run 的事件均只有 error，没有 tool_end。复审内部读取在独立审计表，因此界面的“无工具调用”与事实一致，但未解释内部失败阶段。
- 查询时目标 status=paused、next_wake_at=NULL；当前对账节点 waiting、attempts=2。不代为恢复。

## 触发与重复原因

`ContextReviewStore.prepare` 最多调用模型三次，实际只允许前两次读取；第三次返回 inspect 就直接抛 ValueError。提示词虽然写“最多三轮”，输入没有当前轮次、剩余读取次数或最后一次必须交接的明确状态，schema 也始终允许 inspect。这里是本地复审轮数，不是余额、上下文 token 上限或目标工具额度耗尽。

失败向业务 run 传播，`CompanionGoalRuntime.cycle/fail` 将其当普通执行失败处理；第一次安排 120 秒后重诊，第二次 240 秒，第三次不再安排定时重试。此类复审未完成并不意味着执行工具或 A 本轮失败。

复审审计保留了读取结果，但 prepare 只选择 status=completed 的 previous_handoff，新的 read_results 又从空列表开始。真实两次 previous_handoff 均为空，后一轮重复读取了前一轮已读取的 A 消息及四条工具回执，形成“重新调查→再次触限”循环。

每次起始输入约 6.1–6.2 万字符、41 条证据目录；首轮 plan 约 2.2 万字符、证据目录约 1.75 万字符。说明调查材料量与仅两轮读取预算存在明显张力；没有证据表明发生供应商 token 截断或网络错误。

## 验证与修复方向

执行既有专项：

`PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion_review_context.py -k inspection_is_bounded`

结果 1 passed / 19 deselected。现有测试明确要求三次 inspect 后 run=failed，证明行为按现有实现可复现；不代表此设计满足真实运行需求。

修复 planned：明确每轮剩余预算，最终轮收敛为具体执行交接或真实等待；在同目标/阶段/版本有效前提下接续未完成调查，避免重新读同一资料；不要把有界调查耗尽直接变成普通业务执行失败。保留读取边界、证据校验、停止与版本失效，不简单无限放宽轮数，也不将未核实事实标为验收通过。

## 用户确认后的修复（implemented，原生待验）

用户讨论后明确同意取消固定两轮限制，保留权限/资源边界、调查接续和重复检测。最终实现取代上方最初的“最终轮”建议：

- 移除三次模型调用的固定上限及 `review_read_budget_exhausted` 硬失败。模型选择调查顺序与交接时机，每批仍至多三项、每页12000字符，新增来源页可持续读取。
- 用来源引用、offset、原文哈希判断读取是否增加资料。没有新增页时反馈给模型，允许改查其他来源、续页、形成具体执行任务或真实等待；连续重复且仍无新增才保存检查点并返回正常 wait，不增加执行失败次数、不启动业务工具。
- 最近六页原文留在复审输入，其他页保留引用/哈希/分页信息及独立原文审计，按需回读；避免取消轮数后无限累计原文输入。检测的是来源页新增，不声称能判断所有语义上的有效进展。
- 每批及开始时持久保存调查检查点。中断/供应商错误/正常等待后，按目标/阶段/版本/工作轮、节点、权限、流程、任务及决定版本核对复用；逐项重新校验原文哈希和读取范围。旧版只有 read_result 的失败审计，以及批中只落了部分回执的中断，也能接续有效来源页。完成 execute 的旧调查不重新注入。
- 旧交接仍只是一份待核对资料。恢复调查不会恢复旧执行授权；每次模型调用和读取前后沿用快照/用户停止/版本门。调查窗口及索引不进入业务执行输入，没有新增 shell、派单或写入权限。

专项测试 34 passed：包括八批新来源后再交接、窗口淘汰不丢引用、重复无新增正常等待、不启动业务工具、反馈后换来源继续、错误/取消后的重启、旧审计兼容及批中断回执恢复、权限/流程/目标版本/阶段/节点或原文变化后拒绝复用。既有暂停、伪造证据及隔离回归继续通过。测试使用真实临时 SQLite 与模型替身，不冒充真实供应商或目标运行。

伙伴/运行组合回归 **375 passed / 8 skipped**（28.16s）：`PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_observer_discipline.py sidecar/tests/test_tools_catalog.py`。8项实际Rust工具桥按既有条件跳过，本次未改Host协议或权限门；既有Starlette弃用警告未处理。`git diff --check`通过，仅后端和记录改动。

该修复不实现尚待交付的统一 token/费用预算。继续获得新资料的长调查可能增加模型调用；用户停止、权限范围与现有运行控制仍有效。需重载 sidecar 后单独验证真实模型接续，不自动恢复已停止的目标。
