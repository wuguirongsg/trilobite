# ADR：协作浏览器先做一等应用视图，成熟后再插件化

- 日期：2026-09-11
- 状态：Proposed；以 [2026-10-10 真实可见协作浏览器 ADR](2026-10-10-visible-shared-browser.md) 和详细方案顶部修订为准。中间的画面流方案已因用户澄清撤回；功能仍未实现。
- 关联能力：Playwright 浏览器工具、Chromium runtime artifact、AppAction、工具授权、动态工作流 HumanTask

## 背景

用户希望在 Trilobite 内提供类似 Atlas 的左右分栏：左侧显示浏览器，右侧保留 Agent 对话。用户可以委托 Agent 在同一浏览器会话中执行跨境电商选品等任务；当网站需要登录、验证码或人工判断时，用户可直接接管，完成后把控制权交还 Agent。
仓库已有 Playwright 浏览与交互工具、可分发 Chromium artifact、右侧可调整宽度的 AgentPanel、在线授权弹窗和 Host AppAction receipt。但当前 Playwright 工具每次调用都会以 `headless=True` 新建浏览器和 context，调用结束后关闭，因此不保留页面、标签页或登录态，也不存在共享控制权。

## 决策

### 1. 产品形态

第一版作为 Trilobite 的一等 `browser` 应用视图实现，而不是直接做通用 UI 插件：

- UI 增加 `BrowserWorkspace`，主内容区显示浏览器画面，右侧复用 `AgentPanel`；
- sidecar 增加 browser capability/tool pack，Agent 通过类型化命令操作会话；
- Host/Supervisor 管理浏览器生命周期、控制端点、profile 路径、权限与审计；
- 领域能力（选品规则、结果抽取、表格产物）以 skill/workflow 模板叠加，不耦合进浏览器内核。

当前仓库没有可让第三方同时注入 Tauri 原生生命周期、React 路由和 Python 工具的完整插件 ABI。先把跨层协议稳定下来，再抽象为插件，可避免一开始把内部实现误当稳定扩展接口。

### 2. 共享会话

浏览器从“一次工具调用一个临时进程”改为持久 `BrowserSession`：

- `session_id`、`profile_id`、当前 target/tab、URL、标题、状态、创建时间和 owner instance；
- 使用 Trilobite 专用 user-data-dir 保存 Cookie/localStorage，不复用用户日常 Chrome profile；
- profile 存放在 app data，不写入工作区、不进入 Git；同一 profile 同时只允许一个活跃实例；
- 页面、标签页和登录态由用户与 Agent 共享，应用/sidecar 重启后可恢复 profile，运行中浏览器进程仍受实例管理和进程树清理约束。

### 3. 显示与输入

推荐跨平台主路径为受管 Chromium + CDP/Playwright：

- Browser worker 通过 CDP screencast 或按变化截图向 UI 发送帧；
- React 左侧画布显示帧，并把鼠标、滚轮、键盘、触摸、视口尺寸和剪贴板操作转换为类型化输入事件；
- Agent 通过 Playwright locator/可访问性树观察和操作同一个 page；
- UI 不直接获得裸 CDP 地址，控制服务只绑定随机 loopback 端口并要求每实例 token。

Tauri child WebView 可作为后续平台优化，但不作为首个跨平台权威实现：macOS 使用 WKWebView、Windows 使用 WebView2，其自动化和 profile 行为不同；同时 current Tauri child-webview builder 仍需要 unstable feature。若仅做 Windows，可评估 WebView2 + CDP 的原生嵌入快速路径。

### 4. 单一控制权与人工接管

每个 BrowserSession 同一时刻只有一个输入 owner：`agent | user | none`。

- Agent 动作进入串行 command queue，带 action id、前置页面 revision、TTL 和 receipt；
- 用户在浏览器区首次输入时获取 user lease，停止发放新的 Agent 动作；已在执行的动作应尽快取消或在安全边界结束；
- Agent 检测到登录、验证码、二次确认或无法可靠定位时，创建 `waiting_user` 任务并说明需要用户完成什么；
- 用户完成后点击“交还给 Agent”，系统重新抓取页面观察并从 checkpoint 恢复；
- 不允许用户输入与 Agent click/fill 并发，避免误点、重复提交和页面状态竞争。

现有 `auth_required` 适合在线、短时的单次工具批准，其 120 秒内存等待不能承担登录或跨重启接管。协作浏览器应使用可持久化 HumanTask/BrowserTask；在动态工作流运行时落地前，可先实现同一应用会话内的 `waiting_user` MVP，但不能宣称支持跨重启恢复。

### 5. 观察与动作协议

避免继续扩展任意 CSS selector + `evaluate(script)` 作为产品协议。首版稳定能力建议为：

- 会话：create/list/close、acquire/release control；
- 导航：open/back/forward/reload、list/switch/close tab；
- 观察：页面截图、URL/title、可访问性/交互元素快照、有限正文抽取；
- 动作：click、type、select、scroll、hover、wait、download；
- 人工：request_takeover、resume_after_user、cancel_task；
- 结果：结构化 observation/action receipt、页面 revision、失败原因和审计引用。

Agent 优先使用 role/name/test-id 等稳定 locator 与短期 element ref。密码、Cookie、Authorization header、localStorage token 和隐藏字段不得进入模型上下文或日志。

### 6. 风险边界

- 浏览/搜索/筛选可在用户委托范围内自动执行；
- 登录、验证码、密码、支付信息由用户在 privacy takeover 模式完成，期间 Agent 不接收输入内容或页面观察；
- 下载、上传、向供应商发消息、提交询价、加入采购单等按风险分级并生成 receipt；
- 下单、付款、删除、发布、群发等不可逆动作始终逐次显式批准，不得因“用户允许 Agent 选品”而获得扩大授权；
- 所有跳转域名、下载文件、动作、人工接管和最终结果写入审计，敏感字段脱敏。

## MVP 建议

1. `BrowserSessionManager`：单会话、单标签、专用持久 profile、生命周期与随机控制端点。
2. `BrowserWorkspace`：地址栏、后退/前进/刷新、帧显示、鼠标键盘转发、右侧 AgentPanel。
3. 新 browser tools：snapshot/click/type/scroll/navigate/request_takeover，替换当前一次性函数的内部实现。
4. 控制租约与同会话人工登录：Agent 暂停，用户接管，显式交还后继续。
5. 选品样板：浏览若干商品、抽取字段、保存 CSV/Markdown；禁止下单、付款和自动发送消息。
6. 再补多标签、下载/上传、跨重启 HumanTask、领域 skill/workflow 与插件 ABI。

## MVP 验收

- 用户和 Agent 看到并操作同一个 page，登录前后的 Cookie 与标签页连续存在；
- 用户接管后 Agent 不再注入输入，交还后先重新观察再继续；
- Agent 遇到登录/验证码不会新开临时浏览器，也不会在 120 秒超时后丢失任务上下文；
- 控制端口不能被任意本机网页调用，CDP endpoint 与 profile secret 不暴露给 UI/LLM；
- 选品任务可生成带来源 URL 的结构化结果，任何下单/付款/发消息动作均被策略拒绝或要求逐次显式批准；
- browser 进程随 RuntimeInstance 被完整回收，profile 数据保留且不进入工作区/Git。

## 结果

该方案能复用现有 Chromium 分发、Playwright、AgentPanel、授权与 AppAction 基础，同时补齐持久会话、人机接管、控制仲裁和可恢复等待。它是提高真实环境感知和受监督行动能力的产品主模块；插件化应发生在协议与权限模型稳定之后。

# 状态
需求待实现
