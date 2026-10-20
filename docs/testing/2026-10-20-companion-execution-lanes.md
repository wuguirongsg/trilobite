# 伙伴执行 lane C02：阶段验证（2026-10-20）

状态：experimental。内部运行槽与 Host 项目范围核对已实现，B/A 消息调度器尚未接入，`feat-companion-execution-lanes` 保持 `passes=false`。

## 实现范围

- 普通 `/chat` 仍用 `(chat, conversation_id)` 单活动准入。新内部入口 `start_companion_lane` 分别用 `(companion_b, 父伙伴会话)` 与 `(companion_a, task_id)` 准入；两者仍共用原 Provider 容量池。
- `ChatRunRecord` 保留父 `conversation_id`，新增可追溯的 `lane_kind/lane_id/task_id`。旧 `runs.db` 自动补列，旧记录回填为 chat lane；同一个 `turn_id` 的去重限定在各自 lane 内。
- 启动前调用 Host 的 companion-scope 端点验证 owner 和当前项目绑定；A 的任务作用域快照必须与当前绑定版本一致。运行请求的 `session_id` 保持父会话，项目工具继续通过父会话取 Host 权威范围。B 的来源由内部入口盖为 `inner_b` 且无工具，A 盖为 `inner_a`。
- 新增运行账本写入失败后的准入释放，避免 SQLite 短暂写入失败永久占住 lane。

## 回归

- Python 定向集：`sidecar/.venv/bin/python -m pytest sidecar/tests/test_companion_lanes.py sidecar/tests/test_chat_run_supervisor.py sidecar/tests/test_chat_admission.py sidecar/tests/test_chat_run_api.py sidecar/tests/test_companion_messages.py sidecar/tests/test_project_scoped_index.py sidecar/tests/test_inner_agent.py -q`：48 passed。
- Rust 完整 `cargo test --manifest-path src-tauri/Cargo.toml`：在允许本地端口和进程组操作的环境中 142 passed、2 ignored。受限沙箱第一次运行有 8 项因 `Operation not permitted` 失败，已通过允许系统操作的复跑确认。
- `git diff --check`：通过。

测试模拟 A 运行时 B 决策和用户消息入账、同 lane 忙碌、同 turn 跨 lane 独立去重、Provider 容量排队、任务项目版本冲突、父会话工具范围、旧表迁移和账本写入失败重试。尚未有真实 B/A 调度调用该入口，不能作为三方端到端验收。
