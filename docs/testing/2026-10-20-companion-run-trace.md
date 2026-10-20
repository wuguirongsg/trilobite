# 伙伴 A/B ReAct 过程展示 · 2026-10-20

状态：experimental；真实桌面验收 planned。

## 实现

- sidecar `chat_run_events` 仍是运行事件真相源，用户↔B 与 B↔A 消息账本不混写工具事件。Host 限定伙伴窗口、伙伴会话 owner，再以 Host 令牌读取指定 B 会话或 A 任务的 run 和事件。
- 前端每 1.5 秒按 `last_event_seq` 增量取事件，按 run 的 `seq` 去重。中栏按时间展示用户/B 消息与 B 的 ReAct 过程；右栏展示 B/A 消息与 A 的 ReAct 过程。思考、工具开始/结果、输入、输出、错误复用主 Agent 卡片；终态可展开回看。切换会话/任务时丢弃旧作用域结果。
- 输入区的模型和思考深度为**会话级 B/A 共用设置**，仅对后续轮次生效。深度能力按当前模型查询；A/B 请求启动时冻结 Host 模型配置并填入推理选项。

## 自动验证

- `sidecar/.venv/bin/python -m pytest -q tests/test_companion_messages.py tests/test_companion_lanes.py tests/test_companion_a.py tests/test_companion_b.py`：30 passed。
- `ui/node_modules/.bin/vitest run src/components/companion/CompanionWorkspace.test.tsx src/components/agent/ProcessFold.test.tsx`：21 passed；覆盖双栏工具事件隔离、会话切换、模型和深度的 companion owner 写入，以及工具结束后授权提示不重开。
- `ui/node_modules/.bin/tsc --noEmit`、`ui/npm run build`、`src-tauri/cargo check --quiet`、`git diff --check` 通过。Rust 检查存在与本改动无关的既有警告；生产构建存在现有大 chunk 警告。

## 待实机验收

在真实 Tauri 伙伴窗口发送需要至少两步工具调用的任务，确认 B 中栏与 A 右栏在运行中出现工具开始、输入、结果和最终消息；切换会话、关闭重开后过程可回看。切换模型/思考深度后发起下一轮，核对实际模型和推理配置；验证需要授权的工具、停止/继续与用户中途插话。未以 mock 测试替代以上结果，`features.json` 保持原状态。
