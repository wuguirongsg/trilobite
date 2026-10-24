# Trilobite 主智能体 TUI 终端界面 · 设计

状态：**draft（R2 可立即实施；R1 需用户授权 Host 补丁）**
日期：2026-10-24
关联：`docs/design/2026-10-24-tui-host-windowless-patch.md`（Host 侧补丁提案）

## 1. 结论先行

真实证据把目标拆成了两条互不阻塞的路线：

| 路线 | 含义 | 前置条件 | 现状 |
| --- | --- | --- | --- |
| **R2 附着模式** | TUI 作为 sidecar 协议客户端，附着到**已在运行**的 Trilobite 实例（GUI 进程在跑，窗口可以最小化） | 无。已实测 sidecar 可发现、可访问、无鉴权 | 立即可做 |
| **R1 无窗口模式** | Host 以 `TRILOBITE_WINDOWLESS=1` 启动，不建主窗口，只跑 host_api + sidecar，由 Host 拉起 TUI | 需要一次用户授权的 Host 修改（`src-tauri/` 是自主目标的固定边界） | 阻塞在授权 |

R2 与 R1 共用同一套 TUI 代码（都是 sidecar 协议客户端），差别只在「谁启动谁、有没有窗口」。
所以先做 R2 不浪费：它就是 R1 的客户端本体。

## 2. 进程拓扑

```mermaid
flowchart LR
  subgraph R1["R1 无窗口模式（需 Host 补丁）"]
    H1[Host 进程<br/>无主窗口] -->|env: TLB_PORT_FILE| S1[sidecar<br/>127.0.0.1:随机端口]
    H1 -->|拉起子进程| T1[TUI 终端]
    T1 -->|HTTP + SSE| S1
    S1 -->|host_client + token| H1
  end
  subgraph R2["R2 附着模式（当前可实现）"]
    H2[Host 进程<br/>带窗口（GUI 运行中）] --> S2[sidecar]
    T2[TUI 终端] -->|读 run/instance-receipt.json| D[(数据根 run/)]
    T2 -->|HTTP + SSE| S2
    S2 -->|host_client + token| H2
  end
```

关键点：**TUI 不需要 Host token**。agent 的所有工具执行发生在 sidecar 内，sidecar 用自己
环境里的 `TLB_HOST_PORT`/`TLB_HOST_TOKEN` 回调 Host（`src-tauri/src/sidecar.rs:516-519`）。
TUI 只跟 sidecar 的 loopback 端口通信，而该端口**无鉴权中间件**（`server.py:105-110` 仅 CORS）。
这解决了上一轮遗留问题「TUI 如何拿到 port/token」，答案是：不需要，token 继续只在内存。

## 3. 实例发现（实测）

数据根 `<TRILOBITE_DATA_DIR or ~/.trilobite-dev>/run/` 下：

- `sidecar.port`：纯数字端口（`crates/trilobite-runtime/src/port.rs:5-7`）
- `instance-receipt.json`（实测内容，已脱敏）：

```json
{
  "instance_id": "baseline",
  "data_root": "/Users/wuguirong/.trilobite-dev",
  "host_pid": 49577,
  "sidecar": {"kind": "sidecar", "pid": 50504, "process_group_id": 50504,
              "port": 49545, "endpoint": "http://127.0.0.1:49545/health"},
  "local_ai": null
}
```

实测 `GET http://127.0.0.1:49545/health` → `{"status":"ok",...}`（2026-10-24 22:31 本机）。

TUI 启动时的发现顺序：`--port` 显式参数 → `instance-receipt.json` → `sidecar.port` → 报错并提示先启动 Trilobite。
receipt 里没有 token，也不需要；不回写数据根。

## 4. 协议面（TUI 复用，不改契约）

| 用途 | 端点 | 备注 |
| --- | --- | --- |
| 提交一轮对话 | `POST /chat/runs` | 返回 run_id；与 GUI 同一条路径 |
| 事件流 | `GET /chat/runs/{id}/events` | SSE；事件 `token` / `tool_start` / `tool_end` / `done` / `error` / `cancelled` / `queued` |
| 取消 | `POST /chat/runs/{id}/cancel` | Ctrl-C / Esc |
| 审批应答 | `POST /auth/{request_id}/decision` | 工具人工审批复用，不新造授权通道 |
| 历史 run | `GET /chat/runs` | 恢复/回放 |
| 记忆 | `GET /memory/user`、`POST /memory` | 查看与写入 |
| 技能 | `GET /skills`、`POST /skills/{id}/toggle` | 与 GUI 同源 |

事件必须按 seq 单调渲染与回放（`chat_run_supervisor.py` 账本已保证）。

## 5. 会话与历史归属

- 会话账本由 sidecar SQLite 维护，TUI **不另建存储**，只带 `conversation_id`。
- R2 下 Host 仍在运行，`conversations-v1` 索引与项目绑定由 Host 正常维护，无兼容问题。
- R1 下 Host 仍存在（只是无窗口），索引同样由 Host 维护；TUI 不得直接写 `trilobite.db`。
- 因此本设计不需要新的存储归属方案，只需要不破坏既有账本。

## 6. 能力 parity 矩阵（TUI 侧入口 / 验证方式）

| # | 能力 | TUI 入口 | 依赖 | 验证方式 |
| --- | --- | --- | --- | --- |
| 1 | 一轮对话 + 流式正文 | 输入框 + 事件流 token 渲染 | sidecar | 真实一轮对话，正文逐段出现 |
| 2 | 工具调用卡片 | tool_start/tool_end 折叠卡 | sidecar | 任意一次工具调用可见参数与结果 |
| 3 | 工具人工审批 | 审批弹层 → `/auth/{id}/decision` | sidecar | 提交 allow/deny 后 run 继续 |
| 4 | 取消运行 | Ctrl-C → `/chat/runs/{id}/cancel` | sidecar | run 状态转 cancelled |
| 5 | 读/写/编辑文件 | 由 agent 工具执行，TUI 只显示 | **Host** | 真实写一次文件，落盘可见 |
| 6 | shell / shell_exec_global | 同上 | **Host** | 跑 `git status` 类命令 |
| 7 | 项目作用域查询 | `switch_project` 由 agent 调用；TUI 显示当前项目 | **Host** | 项目需求/任务查询一次 |
| 8 | 计划（create_plan 等） | 渲染计划步骤 | sidecar | 建一个计划并显示步骤 |
| 9 | 技能与工具包 | `/skills` 查看/开关 | sidecar | 列技能、切换其一 |
| 10 | 记忆与历史检索 | `/memory/user`、run 列表 | sidecar | 写入并读回一条记忆 |
| 11 | 求解器 / 后台任务轮询 | 工具卡 + 轮询状态 | sidecar（z3 依赖本机） | 一次 solve 调用 |
| 12 | 会话恢复 | run 列表 + 事件回放 | sidecar | 重启 TUI 后续看上一轮 |

判定：第 5/6/7 项必须 Host 在线——这就是「只连 sidecar 的空壳 TUI」不成立的原因，也说明 R2 必须
附着到真实运行实例（而不是自己起一个孤立 sidecar）。

## 7. GUI-only 例外（**待用户确认**）

| 能力 | GUI 形态 | 终端降级口径（建议） |
| --- | --- | --- |
| A2UI（`render_ui`） | Material 3 界面渲染 + 提交型控件 | 降级为编号选项列表/表格文本，提交型动作转为键入序号；不静默丢弃 |
| 可见浏览器（CEF/系统 Chrome） | 独立可见窗口 + 人工接管 | 保留 headless 浏览工具；`visible_browser` 相关工具返回「终端模式不可见」并提示回 GUI |
| 语音播报 | 音频播放 | 关闭并提示；语音设置只读 |
| 图库 / 设置 / 项目看板 | 图形界面页 | 只读文本视图或提示在 GUI 中操作（P2，可后置） |

## 8. 技术选型

Python + **textual**：与 sidecar 同语言（不需要再引入 Node 构建链）、SSE 客户端直接复用
`httpx`/`urllib`、可用 `run_test` 做自动化验收（本项目要求每步有可核查证据）。
落点：新增 `sidecar/tlb_agent/tui/`（不触碰 `companion_*`、`files.py` 等保护文件），
入口命令后续收敛为 `trilobite --tui` 或独立 `tlb-tui`。

## 9. 阶段门与验证

1. **R2 门**：TUI 连上运行实例 → 完成一轮真实对话 → 工具卡 + 审批 + Ctrl-C 取消各一次。
2. **R1 门**（授权后）：无窗口 Host 存活 ≥60s、host_api `/health` 200、sidecar `/health` 200、
   sidecar 环境含 `TLB_HOST_PORT/TOKEN`；默认（带窗口）模式回归正常。
3. **parity 门**：矩阵 1–12 逐项真实调用，不以「代码已写」计完成。
4. **例外门**：第 7 节三项取得用户明确接受。
5. **回归门**：`cargo check`、sidecar 目标 pytest、前端构建不受影响。

## 10. 开放问题

- 无窗口模式下的托盘图标 / 全局快捷键 / Dock 图标是否需要一并隐藏（补丁未处理）。
- R1 退出语义：TUI 退出后 Host 是否自动退出（需要 Host 监听子进程，属补丁增量）。
- 多实例并存：receipt 是单实例文件，同时开多个实例时的发现策略。
- 审批在终端里的默认焦点与「拒绝」安全默认值。
