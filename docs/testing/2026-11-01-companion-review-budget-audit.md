# B 复审读取预算失败排查

2026-11-01 VERIFY。用户要求排查伙伴 B 连续 `review_read_budget_exhausted`。结论 confirmed；修复 planned，未修改运行代码、真实目标、任务、权限、额度或 features。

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
