# 伙伴 B ReAct 纠偏验证（2026-10-20）

状态：experimental。用户明确 A/B 都要具备完整 ReAct 循环，且 A 执行时 B 仍能接收用户消息。

## 本次实现

- B 的每个用户或 A 触发消息先进入现有 `research_agent.run_chat`，允许该父伙伴会话本来可用的工具，并把工具事件记录在 B run 账本；完成后将调查报告交给结构化消息路由。A 仍在独立 ReAct lane 中消费 B→A 普通消息。
- 用户↔B、B↔A 的消息来源由可信账本标记，B 收到的是有界信封；派 A 不通过工具调用。B/A lane 可并行，B 同一会话的消息按序处理。
- B run 使用确定性触发 turn ID。若上轮工具执行后失败/中断且没有持久决策，恢复时报告用户核对，不自动重放可能已有副作用的工具操作。

## 自动验证

`PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest sidecar/tests/test_companion_*.py sidecar/tests/test_chat_admission.py sidecar/tests/test_chat_run_supervisor.py -q`：45 passed。覆盖 B 工具事件与消息路由、A 执行时 B 响应新用户消息、来源信封、B 中断不重做、父会话权限与 lane 并行。

## 未验收

真实模型和 Tauri 三列窗口尚未运行本增量；授权提示在新伙伴工作台的呈现、A/B 工具副作用版本门及长期持续运行仍归 C05–C07。七项新 companion feature 的 `passes` 保持 false。
