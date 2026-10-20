# 伙伴 A/B 持续任务与停止/继续（2026-10-20）

状态：**experimental**。这是 C04 的可运行增量和 C05 的任务级停止入口；`features.json` 中对应验收仍为 `passes=false`。

## 已实现

- B 从用户与 A 两个持久消息流读取可信来源信封。B→A 是普通任务消息，A→B 是普通结果/阻塞消息；A 不是 B 的工具调用。
- A 收到 B 消息后，以父伙伴会话的项目绑定进入独立 A lane，复用现有 ReAct、工具授权和 run 事件账本。完成一轮后，A 把自然语言结果及有界工具证据摘要写给 B；B 可继续给同一任务派发，最多 6 轮。
- Host 限定的任务级停止/继续。运行中的停止先进入 `pausing`，A 当前轮次结束才进入 `paused`；继续从未消费消息恢复。任务状态与消息游标同事务提交。
- sidecar 重启将尚在执行的任务标记 `interrupted`。用户明确继续时，若上一轮 run 已完成，先从 run 账本恢复 A 回复；无法确认的执行不会在启动时自动重放，新的执行轮次要求 A 先核对实际状态。
- 右栏显示任务状态与停止/继续操作。A/B 双向消息及工具结果摘要在右栏可见。

## 程序化验证

- `sidecar/.venv/bin/python -m pytest sidecar/tests/test_companion_a.py sidecar/tests/test_companion_b.py sidecar/tests/test_companion_messages.py -q`：20 passed。
- `sidecar/.venv/bin/python -m pytest sidecar/tests/test_companion_lanes.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_run_api.py -q`：16 passed。
- `ui` 中 `npx vitest run src/components/companion`：5 passed；`npx tsc --noEmit`：通过。
- `src-tauri` 中 `cargo check -q`：通过（仓库现有 warnings）。

## 待验与后续

- **C05**：用户在 A 运行中询问进度、修改同一任务方向，及工具实际启动前和授权返回后的任务版本门；当前“停止”不会撤销正在执行的工具。
- **C04/C06**：A 主动中途发进度/问题、右栏折叠展示完整工具事件与 run 关联仍需收口。现在每轮结束后发结果/阻塞，工具摘要有界。
- **C07**：真实 Tauri 窗口与真实模型多轮、审批、项目隔离、停止/继续和重启恢复尚未验证。可用一个只读项目检查任务实测：B 派 A 后观察右栏 A 执行与 B 自动答复；在较长轮次按“停止”，确认先显示“停止中”再“已停止”，按“继续”后观察后续消息。结束前检查任务结果与 run 证据；不要用会修改外部系统的任务做首轮验证。
