# TUI 终端界面 · R2 客户端验收记录（2026-10-27）

**范围**：用户目标「不启动 GUI 也能在终端运行主智能体」的 **R2 客户端**部分（`sidecar/tlb_agent/tui/`）。
**状态**：`experimental` — 协议链路与界面逻辑有自动化 + 部分真机证据；**TUI 界面本体的真机交互、审批弹层真机、重开读回真机尚未取证**（见「未验证项」）。
**不在本次范围**：无窗口 Host（R1，`src-tauri/`，本目标写入门禁阻断，需单独决定）。

---

## 1 环境

| 项 | 值 |
|---|---|
| 实例 receipt | `/Users/wuguirong/.trilobite-dev/run/instance-receipt.json` |
| sidecar | `http://127.0.0.1:57693`，pid 72207 |
| host | pid 70420，generation `baseline` |
| `/health` | `{"status":"ok","snn_prefetch":{"enabled":true,"ready":true,"adapter":"snn-prefetch-v3"}}` |

## 2 单元测试（离线，`run_test` + 假客户端）

```sh
sidecar/.venv/bin/python -m pytest sidecar/tlb_agent/tui/tests -q
# 39 passed in 2.86s
```

36 → 39 新增三项：

- `test_resume_replays_previous_session_after_restart` — 新进程只凭 `<数据根>/tui/sessions/` 里的会话文件，`/resume <id>` 后界面重新显示上一轮 user/assistant 内容（对应 R2 门④ 的界面层）。
- `test_tool_cards_pair_by_name_and_tolerate_missing_start` — 同名工具并行按后进先出配对；`tool_end` 无对应 `tool_start` 时兜底新建卡片，不串位。
- `test_approval_shows_full_long_command` — 审批弹层必须能读到长命令的**尾部**（先写用例、在旧实现下确认红：`assert 'rm -rf /tmp/tlb-should-not-run' in ...` 失败，旧实现 `clip(detail, 1200)` 把它截掉了），并断言存在可滚动容器 `#approval-scroll`。


覆盖 R2 门的既有用例：`test_auth_prompt_defaults_to_deny`（弹层默认焦点在拒绝）、`test_approval_allow`、`test_ctrl_c_cancels_active_run`、`test_streaming_text_and_tool_card`、`test_render_ui_surface_downgraded_to_text`。

## 3 本轮代码改动（最小面）

1. `ToolCard._name` → `ToolCard.tool_name`（与 `ApprovalScreen.tool_name` 一致），删除 `app.py` 里 `# noqa: SLF001`。
   原因：项目 `AGENTS.md` 禁止用 `noqa` 绕过检查规则；`_finish_tool` 需要可读的工具名做配对。
2. `_pending_tools` **保留**。上轮记录曾把它当成「待清理残留」，本轮核对为**工具卡 start/end 配对的活代码**（声明 + `_mount_tool_start` 追加 + `_finish_tool` 逆序弹出并兜底），并补了边界用例（见 §2）。
3. 新增两条测试（见 §2）。

## 4 真机证据（协议层，`scripts/tui-live-probe.py` 复用 `tlb_agent.tui` 的实例发现与客户端）

### 4.1 一轮含工具的对话（本轮复跑）

```sh
sidecar/.venv/bin/python scripts/tui-live-probe.py \
  --message "请用 shell_exec_global 对 /tmp/tlb-tui-r2-gate.txt 执行 chmod 644 ..." \
  --conversation tui-r2-gate-allow --verbose
```

- run `e8f2961f-0555-45ec-90ca-4de544b68f7d`，终态 `completed`
- 事件：`tool_start(shell_exec_global)` → `approval_decision{decision:allow, source:reviewer, mode:auto_review}` → `tool_end(真实输出 exit_code=1)` → `token` → `done`
- 正文 188 字符，含真实退出码与 stderr

### 4.2 取消（本轮）

```sh
sidecar/.venv/bin/python scripts/tui-live-probe.py \
  --message "请从 1 开始逐个数字数到 100 ..." --conversation tui-r2-gate-cancel --cancel-after 3
```

- run `8de8391f-97c6-4bd9-8f49-6d47358ec504`
- `cancel → {'run_id': ..., 'cancelled': True}`，事件出现 `cancelled`
- run 终态 `cancelled`，之后无新的 token/tool 事件

## 5 审批弹层：长内容不截断（含外部反例）

弹层是 `ModalScreen`，会遮住正文；因此「到底要执行什么」只能在弹层里核对。原实现 `clip(detail, 1200)` 会截掉长命令的尾部，命中同类终端 agent 已报告的两个反例：

- `open-octo/octo-agent#1092` — 审批弹层把被批准内容截到 30 runes，用户在实际看不到完整命令的情况下批准。
- `NousResearch/hermes-agent#38582` — 弹层只说"见上方全文"，但模态遮住正文，用户无法核对。

修复：`VerticalScroll(#approval-scroll, max-height 16)` 内放完整 detail，去掉 `clip`，并加一行提示「请在此核对完整内容（↑↓ 滚动）；Esc 拒绝 · y 允许」。默认焦点仍在「拒绝」。改动由 `test_approval_shows_full_long_command` 固定（旧实现下该用例先红、修复后绿）。

同类终端产品的档位口径（据 Claude Code 官方文档 `code.claude.com/docs/en/permission-modes`，2026-10-27 抓取）：审批档位**由终端客户端自己持有**——`--permission-mode` 启动参数、`permissions.defaultMode` 设置、会话内 `Shift+Tab` 切换、状态栏显示 `⏸ manual mode on` / `⏵⏵ auto mode on`；其内置默认也是 `auto`（分类器审查），与 Trilobite 默认 `auto_review` 同类。差别在于：Claude Code 的档位属于 CLI 自身，Trilobite 的档位权威在 Host 的会话存储里，而 TUI 没有写入口（见 §6）。这支持把「TUI 自带档位入口」作为方案 B 的依据，但落地需改 `src-tauri/`。

## 6 审批门的关键发现：TUI 会话拿不到人工审批档

`tlb_agent.tui` 自建 `conversation_id`（16 位 hex，存 `<数据根>/tui/sessions/`），**不写入 Host 的 `conversations/`**。因此 Host 侧查不到该会话的档位条目：

- 档位解析优先级（`src-tauri/src/commands/conv_history.rs:280 resolve_approval_mode`）：会话自己的条目 → 新会话默认 → 最保守值。
- 本机 `<数据根>/conversations/_approval_default.json` = `"auto_review"`；`_approval_modes.json` 无 TUI 会话键。
- 结果：该 run 的审批事件是 `approval_decision`（`mode: auto_review`，审查器放行），**不是 `auth_required`**。
- 写入口只有 Tauri 命令 `set_conv_approval_mode` / `set_default_approval_mode`（GUI）；Host API 只有 `GET /conversations/:id/approval-mode`（`src-tauri/src/host_api.rs:508`），**无写路由**。

结论：**默认配置下 TUI 的审批弹层不可达**——弹层逻辑有单测，但真机走不到；「人工档下的 allow/deny 弹层」与 parity 的「审批」项要真机验证，必须先解决「TUI 会话如何选择审批档位」。

已尝试的替代路径与边界：临时改写 `<数据根>/conversations/_approval_modes.json` 可让指定会话走 `user` 档，但那是 Host 管理的存储文件，绕过 Host 写入口且可能与 `history_lock` 冲突，本轮**未执行**（仅备份验证文件可回退），留作需要用户决定的入口。

## 7 未验证项（不得当作通过）

| 项 | 状态 | 原因 |
|---|---|---|
| TUI 界面本体真机交互（textual 全屏跑在 Terminal.app 里） | 未验证 | 本轮只跑了协议层探针；界面层是 `run_test` 离线驱动 |
| 审批弹层真机 allow / deny | 未验证 | 见 §5，`auto_review` 档下不发 `auth_required` |
| 退出重开读回（真机会话文件） | 未验证 | 只有 `run_test` 用例；真机 TUI 尚未产生会话文件 |
| R1 无窗口 Host | 未实现 | `protected()` 阻断 `src-tauri/`，需用户决定 |

## 8 回退

- 代码：本轮改动集中在 `sidecar/tlb_agent/tui/`（新增目录）与 `scripts/tui-live-probe.py`、`sidecar/pyproject.toml` 的可选依赖组，回退为 `git revert` 单个提交或直接删除新增目录。
- 未改动任何保护文件（`src-tauri/`、`.harness/`、`sidecar/tests/`、`research_agent.py` 等）。
- 未改动 Host 会话存储（`_approval_modes.json` 仅备份，内容未修改）。
