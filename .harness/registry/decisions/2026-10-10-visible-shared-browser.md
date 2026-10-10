# ADR：按用户澄清改为真实可见的协作浏览器

- 日期：2026-10-10
- 状态：**Proposed / planned**；产品语义由用户明确，技术选型待 P0，未实施或验收。
- 阶段：DESIGN；不切当前 Sprint，不更改 features。
- 修订：[上一版技术 ADR](2026-10-10-shared-browser-implementation.md)。其无头 Chromium + 画面流默认路线已撤回。
- 当前方案：[详细方案顶部的有效修订](../../../docs/design/2026-10-10-shared-browser-implementation-plan.md#当前有效修订真实可见的人机协作浏览器)。

## 用户澄清

“不是无头……就是用户和 agent 可以共同操作的浏览器，类似 atlas 浏览器。”保留 macOS 优先、Windows 随后，左网页右对话，以及用户登录/验证码后让 Agent 在同一会话接续的要求。不研究或声称复制 Atlas 内部技术实现。

## 修订建议

1. 左侧必须是真实可见、可直接操作的网页视图，不以无头画面镜像替代；用户和 Agent 共享页面、标签页与登录态。共同操作采用受控轮流接管，不承诺同时输入。
2. 保留 Tauri + React + Python、AgentPanel、现有模型和工具循环。增加 BrowserWorkspace、Host BrowserBroker 与引擎专属 NativeBrowserAdapter；先内置能力，后讨论插件 ABI。不默认新增帧 WS 或 Python 浏览器 worker。
3. 先做 Tauri 原生 WebView P0。macOS WKWebView 与当前 Chromium Playwright 不可直接复用控制连接；必须验证原生自动化和宿主输入屏障。Tauri 2.10.3 子视图 API、回调适配、macOS 14+ 数据存储标识和 popup configuration 均是锁定版本约束。
4. P0 不达标再评估原生 CEF 嵌入；其运行时/FFI/发行不是现有 Chromium artifact 的零成本复用。引入 Electron 或另一浏览器应用需另行批准扩大范围，不在本次自动换栈。
5. Host 保留控制权、观察许可、动作策略和审计。人工原生输入也必须经过接管边界；React 遮罩/只取消模型不能证明停止。私密登录时停止所有 Agent 观察，明确交还后重新观察。
6. 继续复用 runs.db 作为持久人工任务与 checkpoint 的真相源，但这些能力仍需实现；SSE 重放不是执行恢复。原生视图生命周期由宿主管理，仅采用独立 Chromium/CEF 子进程时再扩相应进程 receipt。

## 决策门与边界

P0 必须证明：原生正常浏览/中文输入、同页 Agent 动作、人工登录后共享会话、真实输入屏障、popup、独立持久存储和外站无宿主权限。先测试站再由用户验证 1688；无兼容性承诺。若原生控制/站点/隔离失败，回来评审，不自动降级为无头镜像。

本次仅设计修订，没有真实网页原型、登录、兼容性或性能结果。现有 UI 不重写，采购/支付/发信仍排除。前端设计沿用既有视觉体系，明确可见控制状态和正常浏览体验。

## 依据

- [Tauri 平台引擎](https://v2.tauri.app/reference/webview-versions/)
- [Tauri 2.10.3 源码](https://raw.githubusercontent.com/tauri-apps/tauri/tauri-v2.10.3/crates/tauri/src/webview/mod.rs)
- [Apple JS completion API](https://developer.apple.com/documentation/webkit/wkwebview/evaluatejavascript(_:completionhandler:))
- [WebView2 原生 CDP](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/chromium-devtools-protocol)
- [CEF](https://github.com/chromiumembedded/cef/blob/master/README.md)、[Electron WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)
