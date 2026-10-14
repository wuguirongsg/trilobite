# 浏览器最小操作闭环：验证记录

状态：**implemented / experimental**（2026-10-14）。程序化证据齐备；真机 + 真实模型闭环
**未验收**，`feat-browser-agent-adapter` / `feat-browser-control-privacy` 保持 `passes=false`。
设计见 `docs/design/2026-10-14-browser-operate-loop.md`，需求 REQ-92。

## 改动范围

| 层 | 文件 |
| --- | --- |
| CEF 渲染器固定程序 | `experiments/cef-browser/assets/inventory.js`、`assets/act.js` |
| CEF 进程消息 | `experiments/cef-browser/src/perception.rs` |
| CEF 策略/协议常量 | `experiments/cef-browser/src/lib.rs` |
| CEF 宿主接线 | `experiments/cef-browser/src/chat.rs`、`src/host.rs` |
| 右栏 UI | `experiments/cef-browser/assets/workspace.html`、`assets/chat-sync.js` |
| 宿主操作循环 | `src-tauri/src/browser_chat.rs` |
| sidecar 操作员模式 | `sidecar/tlb_agent/core/models.py`、`sidecar/tlb_agent/agents/research_agent.py` |
| 测试 | `experiments/cef-browser/tests/operator.test.mjs`、`sidecar/tests/test_research_agent_dsml.py` |

## 自动验证（本次实跑输出）

| 验证 | 命令 | 结果 |
| --- | --- | --- |
| CEF 策略单测 | `cd experiments/cef-browser && cargo test --locked --offline --no-default-features` | **19 passed + 2 passed**（新增 5 项：动作白名单、清单有界/脱敏、清单超限与泄漏形状、动作结果有界、`/operate`+`/handover`+`/resume` 意图） |
| CEF 原生二进制 | `cargo check --locked --offline --bins` / `cargo clippy --locked --offline --bins -- -D warnings` | 通过（修掉 1 条 `single_match`） |
| 渲染器程序夹具 | `node --test tests/snapshot.test.mjs tests/operator.test.mjs` | **7 passed**（新增 4 项：清单纯净化、敏感页 blocked、click/type/scroll 与越界/不可输入拒绝、无清单即拒） |
| 宿主单测 | `cargo test --locked --offline -p tlb-tauri --lib browser_chat` | **11 passed, 1 ignored**（新增 3 项：`operate_goal` 边界、操作步骤解析、JSON 提取尊重字符串/嵌套；ignored 为需 GUI 的原生 probe） |
| sidecar 子集 | `pytest sidecar/tests/test_research_agent_dsml.py sidecar/tests/test_chat_run_supervisor.py -q` | **36 passed**（新增 `browser_operate` 与只读一致：跳过项目、强制空工具、契约含 `act`/`final`） |
| sidecar 全量 | `pytest sidecar/tests -q` | **1152 passed / 2 failed / 9 skipped（298s）** |

## 关于那 2 个 failed（与本次改动无关，未修）

- `test_vision_tool::test_read_file_redirects_image_to_read_image`：期望输出含 `read_image`，实际
  文案已是新的编码提示（backlog 早已记为"测试陈旧"）。
- `test_shell_exec::test_background_descendants_are_cleaned_on_normal_exit`：环境相关，历史基线里
  已在浮动清单中。
两条均不触碰 `browser_operate` / 浏览器路径，未在本次修复，也未据其声称回归通过。

## 已覆盖的拒绝分支（程序化）

- 动作：`eval`/未知类型、ref=0 或 81、空文本、>2000 文本、dy=0、|dy|>5000、非整数 dy、
  额外键（`selector`/`extra`）——全部拒绝。
- 清单：`blocked:true`、非 http(s) URL、81 个元素、名称 121 字、带 `value` 字段（泄漏形状）、
  总名长超限——全部拒绝。
- 意图：`/operate` 缺 `mode=operate`、`mode=other`、以及来自 toolbar/非 main-frame 来源——
  全部拒绝；`/handover` 只接受固定可信文档的用户手势 GET。
- 接管：`control=user` 时宿主不发出 `op`；子进程收到 `op` 也回 `ok:false`。

## 未验证 / 已知限制（不省略）

- **真机 + 真实模型闭环未跑**：未用重新启动的正式入口打开 CEF 并让真实模型完成一次
  感知→点击/输入/滚动→读结果→最终答复；也未验证 `browser_operate` 轮次在真实模型下的格式遵从率。
- **接管/停止的时序未做实机压力**：停止对"正在进行的模型调用"是丢结果而非断网；接管在同一处生效，
  未测多次快速接管/恢复与导航竞争。
- **未验证**：单步模型调用耗时对体验的影响（每步一次 `/chat/runs`）、真实站点上 `type` 对
  React 受控输入的兼容性（仅夹具覆盖原生 setter + input/change 路径）、滚动后新元素的增量感知
  （每步重新全量感知）。
- 右栏是**纯文本**呈现，不渲染 Markdown；操作日志只记动作与结果，不回显输入内容。
- 本切片**不做**：任意 JS、截图、多 frame、登录 popup、Windows、把浏览器操作权接入通用 Agent 工具面。

## 下一步（建议）

用户侧：完整重启主应用 → 从原入口打开 CEF → 用内置虚构测试页跑一次"在搜索框输入 X 并点击测试点击"
的操作任务，确认日志、接管、立即停止三处行为；再决定 `feat-browser-agent-adapter` /
`feat-browser-control-privacy` 是否可置 `passes=true`（由用户验收，执行者不自评）。
