# ADR：协作浏览器的受管 Chromium、控制仲裁与持久人工等待

- 日期：2026-10-10
- 状态：**历史方案，技术主路径已撤回**。用户澄清不是无头浏览器；以 [真实可见协作浏览器 ADR](2026-10-10-visible-shared-browser.md) 和详细方案顶部修订为准。下文保留研究历史，不再作为实施指令；功能仍未实施。
- 承接：[2026-09-11 概念 ADR](2026-09-11-shared-browser-workspace.md)。本 ADR 对其技术细节和首版范围作修订，不更改当前 Sprint 或 features。
- 详细方案：[协作浏览器实现方案](../../../docs/design/2026-10-10-shared-browser-implementation-plan.md)。

## 背景与源码证据

用户要求 Atlas 式左浏览器、右 Agent，用户可手动登录 1688 等网站后原位交给 Agent；确认 macOS 优先、Windows 随后。

当前 HTML 查看器是 iframe；Playwright 工具每次创建并关闭临时 browser/context。已存在 Chromium 按需 runtime artifact、AgentPanel、Host bearer API、ChatRun 账本和 SSE 重连，但不存在共享浏览器服务。

本次进一步确认：ChatRun 重放不能恢复 ReAct 执行；auth_gate 是 120 秒内存等待；ReAct 工具可并行；RuntimeInstanceManager 的 receipt/children 仅 sidecar/local_ai；旧自主层已退役。不能把这些基础能力写成完整的人机协作已经实现。

## 决策建议

### 1. 内置模块，暂不通用插件化

增加 BrowserWorkspace 应用视图，复用 AgentPanel；能力通过 browser tool pack 发现，选品逻辑为独立 skill/受控 schema。待跨层协议稳定再抽插件 ABI，不为本需求替换 Tauri 或现有 Agent 内核。

### 2. 单 worker 持有完整 Chromium 持久会话

Rust Host 管理独立 Python BrowserWorker；复用项目 CPython/Playwright runtime。worker 用 async persistent context 与专用 profile，明确完整 Chromium channel，使用内部 CDP session 输出帧/注入人工输入，Agent 通过相同 page 的类型化工具操作。

不开放裸远程调试 TCP 端口，不连接用户日常 Chrome profile，不默认引入第二套 Node MCP/浏览器 Agent 编排。不依赖已退役 autonomy/OrganismCore。

### 3. Host 仲裁是执行边界

Host 权威 session/run grant、lease epoch、策略和审计；worker 在实际输入前再次 fencing。用户接管必须撤销旧 lease 并收到 worker drain ACK，不能只取消 LLM 或 Python 协程便宣称已停。

输入控制与观察许可分离。私密接管期间禁止 Agent 对整个 session 的 DOM/ARIA/截图/网络读取，丢弃迟到输出，不记录人工输入与登录秘密。已发送给网站/模型的内容不可撤回。

UI 控制走 Tauri invoke；高频帧/输入走独立鉴权的 Host WS route group，使用 Tauri 签发的一次性短效票据，绝不暴露 `TLB_HOST_TOKEN`。Agent 经 Host bearer + run grant 调用；客户端自填 browser_session_id 或 origin 不足以授权。

### 4. 持久等待复用 ChatRun 真相源

沿用 runs.db/chat_runs/chat_run_events，在同库新增 browser binding/checkpoint/HumanTask/action intent/resume 去重域表；不建立 browser_tasks.db 或第二套任务状态机 owner。

扩 Supervisor 的 waiting_user/paused、事务性挂起、provider slot 释放及显式 CAS resume。同一逻辑 run_id 下分执行 segment，事件 seq 连续；保存完整工具结果配对的 checkpoint，不从聊天 SSE 文本伪造执行恢复。

活动执行崩溃仍 interrupted；续办必须有合法 checkpoint、动作对账与用户确认。外部动作结果不明不自动重放，不承诺 exactly-once 副作用。

### 5. 首版范围调整

相较 9 月 ADR 的“单标签先行、多标签与跨重启后补”，将**登录 popup/有限标签**、**持久人工等待与安全恢复**前移到可交付首版：这是满足登录闭环的必要条件。下载/上传、交易/发信审批、多 session 与插件市场后置。

选品版只允许受控搜索/筛选/查看、采集与 scoped 产物输出；未知按钮/路由交给人工。禁止 Agent 采购、支付、询价、联系卖家，不用关键词黑名单替代可靠授权。

### 6. 以原生 P0 证据决定承诺

先验证 macOS/Tauri 中的完整 Chromium、sandbox、帧输入、IME、Retina、popup、接管 barrier 与专用 profile，再由用户手动验证 1688。Windows 随后做原生 IME/DPI/Job 与发行验收。

Headed 降级不是原位切换：关 headless、释放 profile、开原生窗口，内存/sessionStorage 不保证保留。原生窗口可绕过 broker 输入，故 v1 降级只允许人工模式，关闭后重开 headless 并重新确认；不称为无缝共同操作。

## 被排除的主路线

- iframe：不是同一浏览器会话，并受站点 framing 和跨域限制。
- Tauri child WebView：macOS WKWebView 与 Windows WebView2 自动化分裂，不适合作为此次 Chromium/macOS 优先主路径。
- 直接换 Electron/CEF：未有 P0 证据前，代价超过本次增量边界。
- 直接接云浏览器/Browser Use Agent：不消除本地 UX、授权、恢复集成，还增加运行与治理面。

## 后果与未决项

优点是最大化复用现有运行时、ChatRun 和工具循环，保持账号本地，并明确可信边界；代价是帧镜像不等于原生浏览器，中文输入、系统认证、无障碍与网站风控需实际验证。

独立 worker 和 Host bearer 不是对同 OS 用户恶意代码的强沙箱；完整进程/网络/文件隔离不在已有能力中。网站支持范围、性能预算、最终 schema 和工期在 P0 后收敛。本次未运行真实网站登录或原型基准，不修改功能 passes。

## 官方依据

- [Playwright 浏览器与 channel/version 配对](https://playwright.dev/python/docs/browsers)
- [Persistent context 与 CDP 连接限制](https://playwright.dev/python/docs/api/class-browsertype)
- [内部 CDP session](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-new-cdp-session)
- [Chrome unified headless](https://developer.chrome.com/docs/automation-and-testing/headless)
- [CDP 官方 experimental 协议 schema](https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/json/browser_protocol.json)
- [Tauri WebView 平台引擎](https://v2.tauri.app/reference/webview-versions/)
