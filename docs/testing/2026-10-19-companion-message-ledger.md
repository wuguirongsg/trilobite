# 伙伴双流消息账本 C01：阶段验证（2026-10-19）

状态：experimental。C01 数据与可信入口已接通；B/A 调度器和三列聊天尚未接入，`feat-companion-message-ledger` 保持 `passes=false`。

## 已实现

- Host 命令只接受可信 `companion-control` 窗口，校验伙伴会话 owner，并从 Host 会话索引读取项目绑定。客户端只能提交正文和请求 UUID；Host 以内部令牌发送 user→B 消息。
- sidecar 内部路由拒绝请求体中的 sender、channel、task_id、lane_id 和 origin。A/B 消息只能从 sidecar 内部的 `append_agent` 写入。
- SQLite `runs.db` 新增独立任务、双流消息、消费游标表。消息记录 task/thread/message ID、流内 seq、任务修订、项目绑定快照与幂等键。既有 `save_conv` 历史和 ChatRun 工具事件仍各自独立。
- shell 与 Python/solver 子进程不继承 `TLB_HOST_TOKEN`。

## 回归

- `sidecar/.venv/bin/python -m pytest sidecar/tests/test_companion_messages.py sidecar/tests/test_shell_process_protection.py sidecar/tests/test_inner_agent.py sidecar/tests/test_chat_admission.py -q`：76 passed、1 skipped。
- `cargo test --manifest-path src-tauri/Cargo.toml conv_history::tests`：19 passed。
- `ui/node_modules/.bin/tsc --noEmit -p ui/tsconfig.json`：通过。
- `git diff --check`：通过。

验证覆盖来源字段伪造、重复请求、任务作用域/修订冲突、24 条并发序号、重启后未消费消息和跨伙伴会话隔离。未做真实 Tauri 窗口与模型往返验收；这些属于后续 C03–C07 的端到端闭环。内部令牌对同一 OS 用户的恶意本地进程不构成进程隔离。
