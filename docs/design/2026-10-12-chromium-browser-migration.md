# 可见浏览器迁移至 Chromium：建议路线

状态：**迁移已批准（2026-10-12 用户拍板），执行中 C1→C2**，REQ-84。用户判定 WK 手动浏览不可用，决定将可见浏览器内核迁移至 CEF：以隔离实验宿主为基础先做可用工作区（C1），再切主应用入口（C2），保留 WK 回退。中文 IME、有效 sandbox、Windows 最小宿主门槛待验。

本轮已实现 macOS 独立原生 CEF 测试宿主，并取得显示、粘贴/点击/缩放、虚构 Cookie 重启保持及退出清理证据。中文 IME、有效沙箱、可信 UI 分离及 Windows 最小启动仍待验证，C0 保持未通过。详见 [实验记录](../testing/2026-10-12-cef-c0-feasibility.md)。

## 目标与边界

只替换可见浏览器工作区，不重写 Tauri 主应用、现有聊天、凭据层和 Python 智能层。延续用户已确认的内置独立窗口、macOS 优先/Windows 随后、本阶段手动操作范围；Agent 接管仍在后续独立阶段。

现有 Chromium 是 `sidecar/tlb_agent/tools/browser.py` 的 Playwright 无头工具，逐次创建 context 并关闭，以及 `scripts/build-chromium-runtime.py` 的发行打包流程。它不是内嵌控件，不能直接替换 WKWebView。CEF 需要单独的匹配运行时；可复用下载校验、版本化和进程管理的设计，不直接复用 Playwright binary。

## 推荐架构（待原型验证）

- Tauri 保留主应用。新增受管 `browser-host` helper，由主应用入口启动/复用并跟踪进程；不是启动用户安装的 Chrome，也不是另一个需要单独安装的产品。
- CEF helper 拥有完整浏览器工作区窗口，左侧真实 CEF 网页视图，工具栏和右侧可信本地 UI 分开承载。优先原生 windowed/Views 路线，不采用截图流或 canvas 镜像。
- 不把跨进程 CEF 原生视图直接塞入 Tauri 的现有 child WebView 槽；这不是直接替换 `WebviewBuilder` 的依赖。让 helper 独立运行 CEF 消息循环，避免第一版同时处理两套主线程约束。
- 可复用 React 展示组件、地址规范化和样式，但 `browserClient` 的 Tauri invoke/event 传输必须换为窄接口；`browser_attach` 的现有 WK 坐标逻辑不直接搬用。
- 可信 UI 与外站浏览器实例、存储及桥接权限隔离。外站不注入高权限 bridge；宿主按实例、frame、来源校验可信 UI 消息，不只相信网页传来的 URL 或 token。
- Tauri ↔ helper 使用私有、鉴权、带版本的本地 IPC（传输待 P0 定型），先只允许打开/显示、导航、前后退/刷新和状态事件。不开通用 JS、Cookie 导出或公开 CDP 端口。
- 首选评估 `tauri-apps/cef-rs` Rust bindings；它不是已支持当前 Tauri 应用的“一键 CEF 后端”。若关键 API/打包不满足，报告阻塞并评估薄 C++ CEF helper，不自动引入第二套实现。

## 顺序与退出门槛

| 步骤 | 产出 | 进入下一步的门槛 |
|---|---|---|
| C0 可行性原型 | 固定 bindings/CEF 版本与匹配二进制；macOS 最小真实窗口，可信 UI/外站分离；Windows 最小构建启动检查 | 原生输入/中文 IME/剪贴板/缩放/焦点正常；专用 profile 重启保留测试 Cookie；sandbox 与 helper 打包可行；不满足时先停下调整选型 |
| C1 手动工作区 | 左网页右说明、地址栏/历史/刷新/测试页；窗口关闭隐藏、复用、退出清理、异常可恢复 | 不依赖用户 Chrome 或真实数据；无残留子进程；外站不能调用可信桥接；macOS 操作与错误可见 |
| C2 接入与分发 | Tauri 入口切到受管 helper；认证 IPC、版本/hash 校验、发行打包/签名/更新与回退 | 新进程类型纳入 receipt/清理路径；macOS framework/helper 签名及 Windows DLL/资源包验证；不使用 `--no-sandbox` 作为发行解决方案 |
| C3 网站与双平台验收 | 百度人工验证、1688 用户人工登录；Windows IME/DPI/窗口与 Cookie 测试 | 与同网络普通浏览器做有记录的对照；不自动解验证码/使用用户账户；不能用 macOS 成功代替 Windows 证据 |

本轮仅开发 C0。C0 通过后才正式定版并批准后续实施；验证阶段保留 WK 原型供显式对照/回退，不自动偷偷切换内核。成熟后再删除旧实现，先核对依赖与回退路径。

CEF profile 使用新的实例私有绝对目录，不复制 Safari/Chrome/WK 登录数据。稳定保留同一 profile 与按键输入都要实测，不能仅凭配置声明完成。

## Agent 后续约束

手动版验收后再推进原 B02 的控制权/隐私闸门和 B03 的类型化同页操作。不得直接把当前每调用新建 context 的 Playwright 工具当作同页控制器。CEF DevTools/CDP 与 Playwright 的具体兼容需另测，不预设可连接；自动化接口应有观察、输入接管和 stale reference 屏障，不能对模型开放任意 JS。

## 代价与不保证项

CEF 增加运行时包、内存/进程、平台签名与 Chromium 安全更新维护成本；同一内核减少差异但不消除 IME/DPI/文件选择器差异。CEF 不等于完整 Google Chrome，也不保证解决百度/1688 风控或第三方登录政策。不能把一次验证码出现作为内核不兼容已证实的结论。

## 核查来源

- [CEF General Usage](https://chromiumembedded.github.io/cef/general_usage)：嵌入、多进程、原生窗口、消息循环与平台布局。
- [cef-rs README](https://github.com/tauri-apps/cef-rs)：Rust bindings 支持目标、匹配 CEF 文件和 macOS helper 打包要求；支持列表不代表本项目已验收。
- [Playwright Browsers](https://playwright.dev/python/docs/browsers)：有头 Chromium 与无头运行时路径，不能等同内嵌 CEF。


## 后续核实（2026-10-14）

本文件「CEF DevTools/CDP 与 Playwright 的具体兼容需另测，**不预设可连接**」一句**已被实验修正**：CEF 原生支持 `remote_debugging_port`，且实测 `playwright.chromium.connect_over_cdp` 能连上并按域驱动本实验宿主，包括真实 `fill` / `click`（触发页面 onclick）与 `screenshot`。

但**未变的部分同样重要**：CDP 端口是进程级的，会把**可信 UI 一并暴露**——实测 3 个 page target 里同时含工具栏、右栏聊天面板与内容页。因此「不开公开 CDP 端口」在产品路径上**依然成立**，除非先把内容页与可信 UI 拆到不同浏览器进程。

证据：[spike 记录](../testing/2026-10-14-cef-cdp-attach-spike.md)。
