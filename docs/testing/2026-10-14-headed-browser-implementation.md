# research_agent × 可见浏览器首批实施验证

状态：implemented / experimental（H1–H3 的代码骨架与本地夹具验证）；真实模型、主应用真机和真实站点尚未验收，`feat-headed-browser-*` 全部 `passes=false`。

## 本次交付

- `sidecar/tlb_agent/tools/visible_browser.py`：异步 Playwright 管理器。每个对话一个专用 profile（应用数据根下 SHA-256 分桶），可见 Chromium，单步 observe/open/click/fill/scroll/evaluate、标签与导航；单会话串行。关闭上下文自动释放内存句柄；sidecar shutdown 关闭所有会话。正常重开使用同一 profile。
- `sidecar/tlb_agent/agents/research_agent.py`：用户启用 `visible_browser` 后，沿用现有 ReAct/LLM 工具循环，只绑定这个对话的可见浏览器工具；普通对话沿用原工具面，独立 CEF 只读/操作员模式仍无工具。避免浏览器模式通过 shell/Python/旧 Playwright 绕过接管门。
- `sidecar/tlb_agent/server.py`：供 Trilobite UI 调用的状态、启动、接管、交还与关闭接口；限制 Origin 为 Tauri 或固定 Vite dev 来源。接管先改所有权再等待正在运行的单步动作结束；排队中的动作在第二次校验时被拒。
- `ui/src/components/AgentPanel.tsx` 与 `chatRunClient.ts`：主聊天顶部显示打开/接管/交还/关闭和操作权状态；启用后当前对话请求带 `visible_browser`。接管时停止当前聊天运行；交还后下一轮先重新观察。
- `docs/design/2026-10-14-headed-browser-implementation-plan.md`：H1–H5 拆分及验收标准。

## 结果

- 本地实机有头 Chromium 集成测试：`TLB_RUN_VISIBLE_BROWSER_TEST=1 ... pytest sidecar/tests/test_visible_browser.py -q`，**4 passed**。覆盖两个 loopback 站点 Cookie 隔离、人工接管、已排队动作拒绝、交还、JavaScript 返回、LangChain 工具调用、关闭重开后两站登录态。
- sidecar 定向回归：`test_research_agent_dsml.py`、`test_visible_browser.py`、`test_tool_execution.py`：**39 passed、1 skipped**（默认跳过需桌面的有头测试）。
- UI：`chatRunClient.test.ts` **15 passed**；TypeScript `tsc --noEmit` 与前端生产构建通过。构建原有动态导入/大包提示，不影响结果。
- API Origin 与完整控制状态流在 TestClient 夹具中通过；未进行真实 Tauri 主聊天窗口点击验收。

## 仍需补齐

1. 独立测试进程未配置可用的模型凭据，所以没有真实模型自行选择/调用 `visible_browser` 的证据；当前只是现有 research_agent 的工具绑定与 LangChain 调用验证。
2. 主应用尚未完整重启加载新 sidecar，也未做按钮/浏览器窗口原生组合验收；因此 H1–H3 的 features 仍 false。
3. 允许任意 `page.evaluate` 是用户明确要求的实验取舍。它能够读取网页可访问的数据或发请求；提示词和日志不是可靠的敏感信息/交易阻断。交易、真实账号和跨境电商验收前，需要处理该能力与授权边界的冲突。
4. H4 的业务 checkpoint、崩溃后副作用对账，以及 H5 的 Ozon/1688 实站、Windows 验证尚未实施。登录 profile 保留不代表业务任务可恢复。
