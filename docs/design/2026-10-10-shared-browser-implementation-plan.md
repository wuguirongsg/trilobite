# 协作浏览器工作区：研究与实现方案

- 日期：2026-10-10
- 状态：完整协作方案仍为 **Proposed / planned**；后续已启动 **experimental 手动浏览原型**，见[最小原型任务计划](2026-10-10-browser-prototype-tasks.md)。未接入 Agent、未实际登录 1688；是否完成只以 features.json 为准。
- 用户已确认：**macOS 优先，Windows 随后**；左侧是真实可见、可直接操作的浏览器，右侧 Agent；用户和 Agent 共享页面与登录态。用户已明确纠正：**不是无头浏览器**。
- 范围：Trilobite 内置能力，首个纵向场景为受监督的跨境电商选品；不是浏览器内核重造，也不是完整电商 ERP。
- 关联：[当前有效修订 ADR](../../.harness/registry/decisions/2026-10-10-visible-shared-browser.md)、[9 月概念 ADR](../../.harness/registry/decisions/2026-09-11-shared-browser-workspace.md)、[已被修订的画面流 ADR](../../.harness/registry/decisions/2026-10-10-shared-browser-implementation.md)。用户随后确认内置独立窗口、首轮仅手动显示与操作；Sprint/features 已按该收窄范围规划，右侧首轮不挂载 AgentPanel。

## 当前有效修订：真实可见的人机协作浏览器

以下修订取代本文件原第 1、3–5、9、13–14 节中的引擎、显示和输入技术选型；原文保留为研究历史，不再是实施指令。任务持久化、私密接管、授权与证据等设计可继续复用，但需按最终引擎重新评审。

### 产品定义与交互

不是给无头浏览器做画面镜像，而是让用户正常使用一个真实浏览器，同时允许 Agent 在**同一活动页面、同一标签页集合、同一登录会话**中操作。

- 左侧：真实网页视图、地址栏、前进/后退、刷新与有限标签页；原生鼠标、键盘、中文输入、复制粘贴和网页登录。
- 右侧：复用 AgentPanel，呈现任务、动作摘要、人工等待与选品结果。保留现有视觉体系和正常聊天入口，不做全量 UI 重写。
- 控制状态始终可见：用户操作 / Agent 操作 / 等待用户。共享使用不等于双方同时输入；实际动作需要仲裁。
- 用户正常打开网站并登录，可点击“交给 Agent”；Agent 遇到登录、验证码或不明确操作时停止，请求用户接管。
- 用户可随时请求接管；可信宿主撤销 Agent 输入权、等待已发输入完成或对账后再开放人工输入。登录默认进入私密模式，暂停 Agent 的 DOM、截图等观察；用户明确交还后，Agent 重新观察再继续，不使用旧坐标和旧元素引用。

### 推荐架构：原生显示面 + 受控 Agent 适配器

```text
Trilobite / Tauri 窗口
├─ 左：BrowserSurface（真实原生网页视图；不可信外站）
└─ 右：AgentPanel（可信 React UI）
              │
Python Agent ─┴─ 鉴权 Host API → Rust BrowserBroker
                                  ├─ 控制权、隐私、策略、审计
                                  ├─ 原生视图生命周期、布局、焦点、弹窗
                                  └─ NativeBrowserAdapter → 同一 BrowserSurface
```

Agent 仍使用现有 ReAct 和 `get_llm()`。先做内置 BrowserWorkspace + browser tool pack，选品是技能/任务模板；暂不建设通用可安装 UI 插件 ABI。外站视图不得获得可信 React 页面的 Tauri IPC、Host token 或任意工具权限。

**不再默认需要** Python BrowserWorker、帧传输 WebSocket、Canvas 镜像和人工 IME 转发。Agent 按需截图属于观察，不是左侧网页的显示方案。仅设置 Playwright `headless=False` 会打开外部浏览器窗口，不能因此宣称已实现应用内嵌入。

### 引擎决策门：先验证，不提前替换框架

| 候选 | 当前建议 | 必须验证的代价或缺口 |
|---|---|---|
| Tauri 原生子 WebView | **首先做 macOS P0**，最小增量；不是已选定的最终引擎 | macOS WKWebView 的 Agent 自动化、原生输入仲裁、登录弹窗、持久会话与目标站兼容性；Windows 后续需 WebView2 适配 |
| 原生嵌入 CEF / Chromium | 原生 WebView 不达标时评估 | Rust/C++ 桥、原生窗口和消息循环、子进程、独立运行时分发、签名更新；不能直接把现有 Playwright Chromium artifact 当 CEF 库 |
| Electron 浏览器应用/工作区 | 仅在另行批准扩大范围后评估 | 可用 WebContentsView 承载真实网页，但引入另一桌面栈；本次不据此替换 Tauri |
| 外部 headed Chrome | 可作为共享控制实验，不是完整交付形态 | 独立窗口不满足内置左侧浏览器要求，且原生人工输入也需仲裁 |

Tauri 在 macOS 使用 WKWebView、Windows 使用 WebView2，不能拿当前 Chromium Playwright 工具直接控制两者。[平台引擎说明](https://v2.tauri.app/reference/webview-versions/)。以下必须针对仓库锁定的 **Tauri 2.10.3 / wry 0.54.4** 验证，而非照搬 latest 文档：

- 锁定版本的子 WebView builder 受 `unstable` feature 约束；不能默认稳定 API 已覆盖需求。
- macOS 可研究经原生 WKWebView handle 调用带 completion handler 的 JS 接口；这是待实现的适配器，不是已有 Playwright 支持。2.10.3 源码没有 latest 文档中的 `eval_with_callback`；若依赖升级，须另行评审。JS 合成点击也不能替代所有原生用户激活、跨域 iframe 与系统认证操作。
- WKWebView 的 `data_store_identifier` 支持 macOS 14+；不能承诺任意旧系统上的独立持久 profile 目录，也不能未经确认提高最低系统版本。用引擎专属 profile descriptor，不沿用“所有引擎都有 Chromium userDataDir”的假设。
- 登录 popup 在 macOS 需要共享正确的 WebView configuration；Windows 需要对应的 environment。不能只沿用 React 的 `window.open` 补丁。

依据：[锁定 Tauri 2.10.3 源码](https://raw.githubusercontent.com/tauri-apps/tauri/tauri-v2.10.3/crates/tauri/src/webview/mod.rs)、[Apple evaluateJavaScript](https://developer.apple.com/documentation/webkit/wkwebview/evaluatejavascript(_:completionhandler:))。Windows 可研究原生 WebView2 的 [CDP 调用接口](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/chromium-devtools-protocol)，不必默认暴露远程调试 TCP 端口。CEF 与 Electron 仅为候选，见 [CEF 官方说明](https://github.com/chromiumembedded/cef/blob/master/README.md)、[WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)。

### 原生输入是新的关键安全点

只限制 Agent 命令队列，不会阻止用户直接点击原生 WebView。必须在宿主/原生层处理输入权：Agent 操作时，人工点击先触发接管并被拦截；旧动作完成或进入结果不明处理后，再启用用户输入。需实测原生覆盖层、输入事件拦截或等效机制，React DOM 遮罩不保证覆盖原生子视图。快捷键、菜单、弹窗和原生对话框也要纳入暂停规则。

做不到这一点，P0 不通过；不能只显示“Agent 已暂停”便称为可靠接管。登录私密模式也需阻止其他同 run 工具绕过观察闸门，不允许全局截图、任意脚本或 profile 文件读取成为旁路。对同 OS 用户恶意代码的强隔离仍不在现有能力中。

### 修订后的实现顺序与验收

1. **P0 原生技术验证**：在现有 Tauri 窗口嵌入真实网页，正常中文输入与人工登录；Agent 经适配器观察/导航/执行受控搜索，并证明操作的是同一页面，没有另开后台 Chromium。验证真实输入接管屏障、popup 配置、独立持久数据存储、重启后的登录态和外站无法调用宿主权限。先用受控测试站，再由用户实际验证 1688；后者未验证。
2. **P1 工作区与会话**：加入地址栏、有限标签页、现有 AgentPanel 和引擎适配接口；Host 管理视图生命周期/焦点/布局。profile 与引擎绑定，不承诺不同引擎间自动迁移 Cookie 或登录态。
3. **P2 人机接管闭环**：控制权版本、排队动作失效、私密人工模式、重新观察、runs.db 内 HumanTask/checkpoint/suspend/resume。页面和未提交表单不保证崩溃后复原；恢复先对账，不自动重放结果不明的外部动作。
4. **P3 选品场景与发行验证**：受控搜索/筛选/查看、来源和时间标注的候选清单、macOS 签名发行；不允许采购、付款或发信。Windows 随后实现 WebView2 适配和原生验收。

若 P0 不满足目标站、自动化或安全要求，停在设计决策门，提交 CEF 代价与原型结果再选型，不静默换成画面流或更换桌面框架。当前仅修订设计，所有阶段均为 **planned / 未验收**。

---

## 修订前研究存档（非当前实施指令）

以下保留的是按最初“无头”描述形成的技术方案。其画面流主路径与原生窗口仅作降级的判断已撤回；不得绕过上面的原生 P0 决策门。源码核对、授权和任务持久化分析可作为参考，不代表所有旧建议仍有效。

## 1. 结论与产品边界

**当前项目可以实现，但不是把现有浏览器工具加一个画面就完成。** 已有 Chromium 分发和 Playwright 是基础，缺少的是持久浏览器服务、用户输入通道、控制权仲裁、隐私隔离，以及可恢复的人工等待。

推荐形态为 **BrowserWorkspace（内置应用视图）+ BrowserBroker（可信宿主边界）+ BrowserWorker（持久 Chromium）+ browser tool pack（Agent 能力）**。选品逻辑独立为 skill/任务模板。先稳定协议，再考虑可安装插件；不先建设横跨 Rust、React、Python 的通用插件平台。

“无头”描述浏览器进程没有原生窗口，不意味着用户看不见页面。用户看浏览器输出的画面，输入由受控通道送回该浏览器；Agent 操作的也必须是这一个 context/page，而不是另开临时浏览器。

首版承诺的闭环：

> 打开网站 → 用户委托选品 → Agent 搜索/查看 → 遇到登录暂停 → 用户接管并登录 → 明确交还 → Agent 重新观察并继续 → 输出有来源的候选清单。

首版不承诺：所有网站都允许自动化、验证码可自动解决、登录永不过期、与完整 Chrome 一样的原生交互、自动采购/付款/发消息、任意进程下的强凭据隔离、任意历史任务无损续跑。

该模块直接提高真实环境感知与受监督行动能力，持久任务也提高跨时间持续性；它不依赖已退役的旧自主层，也不把“能浏览网页”包装为已经实现自主探索。

## 2. 当前项目到底有什么

以下为本次源码核对的 **implemented 基础**，不等于协作浏览器已经实现。

| 现有模块 | 核对结果 | 复用方式 / 缺口 |
|---|---|---|
| `ui/src/components/knowledge/WebViewer.tsx` | HTML 查看器实际是 iframe | 不是 Playwright 显示层；不与其共享页面或 Cookie |
| `sidecar/tlb_agent/tools/browser.py` | 每次 `_run_playwright` 新建 headless browser、非持久 context，finally 关闭 | 保留旧工具兼容；另增持久服务，不能直接沿用生命周期 |
| 同上 | `interact` 可 click/fill/evaluate；fill 输出包含输入文本；screenshot 只返回字节长度 | 不适合作为共享登录工具协议；禁止把密码送进此路径 |
| `scripts/build-chromium-runtime.py` | 下载 Chromium 并保留 Playwright cache 布局，作为签名 runtime manifest 输入；注释明确不打入桌面安装器 | 沿用按需 runtime 分发，补版本配对与能力检测 |
| `src-tauri/src/runtime_install.rs`、`sidecar.rs` | 可解析已安装 browser artifact，并在发行环境注入 `PLAYWRIGHT_BROWSERS_PATH` | 复用解析；新增 worker 也需同样配置，不能依赖开发机 cache |
| `sidecar/uv.lock` | Playwright 锁定 `1.61.0` | 方案应针对锁定版本验证，不能只写 `>=1.44` 即认为 API 可用 |
| `ui/src/App.tsx`、`AgentPanel.tsx` | 有应用视图与可复用 Agent 侧栏；目前没有 browser 视图 | 增量加入工作区；保留既有聊天、项目、设置入口 |
| `core/chat_run_supervisor.py` | 已有 `runs.db`、`chat_runs`、`chat_run_events`、单调 seq 和 SSE 重放 | 是任务状态真相源；**重放不是执行 checkpoint** |
| 同上 + `chat_admission.py` | 重启将活动 run 标为 interrupted；同 conversation 单活动槽；启动按 turn 去重 | 必须新增明确 suspend/resume；不能把重复 start 当恢复 |
| `ui/.../chatRunClient.ts` | 支持 pending run、after_seq 重连与会话恢复显示 | 增加等待/恢复事件投影；不另建前端任务真相源 |
| `core/auth_gate.py` | 内存 Future，120 秒超时 | 只适合短时审批，不适合用户离开、跨重启登录等待 |
| `agents/research_agent.py` | 显式 ReAct 工具循环；非授权工具可能 `asyncio.gather` | 浏览器动作需按资源串行，人工等待需在工具结果配对后的边界挂起 |
| `src-tauri/src/host_api.rs` | Rust 已有带 Host bearer 的 axum API | 可接 sidecar 控制调用；Host token 不能交给 React 或网页 |
| `crates/trilobite-runtime/src/manager.rs`、protocol `instance.rs` | ManagedChild 可扩展，但 receipt/children 只列 sidecar、local_ai | 浏览器进程登记、关闭、崩溃回收还需真实扩展，不是已有能力 |
| `server.py`、`tauri.conf.json` | sidecar CORS 为 `*`；当前 CSP 为 null | 不能认为 localhost/CORS/CSP 已保护新控制端点，必须另做鉴权 |
| tool packs / skills | 有动态工具包与领域技能机制 | 足以承载工具和选品规则；没有完整跨层 UI 插件 ABI |

另外，旧世界观察 / OrganismCore 于 2026-10-08 退役，设计不得继续依赖旧 autonomy 事件链；以退役 ADR 和当前代码为准。README 中残留的旧“已具备”描述不作为实现证据。

## 3. 技术路线比较

| 路线 | 是否满足同一浏览器与登录态 | 主要代价 / 风险 | 本次判断 |
|---|---|---|---|
| iframe 装外站 + 旧 Playwright 工具 | 否：两套引擎/会话 | 外站可禁止 framing；跨域 DOM 不能直接操作 | 排除 |
| Tauri child WebView | 可在各自原生引擎内实现，但不是同一套 Chromium 自动化 | macOS WKWebView、Windows WebView2；自动化、数据目录和弹窗适配分裂 | 不作 macOS 优先主路径 |
| 受管 Chromium + 画面流 + Playwright | 是：用户输入、Agent 动作落同一 page/context | 需做好帧传输、中文输入、仲裁；不是完整原生浏览器交互 | **推荐主路径，先做验证原型** |
| CEF / Electron 独立浏览器应用 | 能力方向匹配，原生网页交互更完整 | 引入另一桌面运行栈、打包与更新体系；改造边界较大 | 主路径交互验证不达标时再评估 |
| 系统 Chrome 扩展 + native messaging | 共享用户在 Chrome 中的会话 | 另装扩展、权限与版本治理；不自然地形成应用内左侧页面 | 可作后续独立产品，不作本版 |
| 外部 headed Chromium + Agent | 可以共享，但用户可绕过应用直接输入 | 原生窗口输入无法仅靠 broker 硬性仲裁 | 仅作人工兼容降级，不宣称完整嵌入闭环 |
| 远程云浏览器 | 可共享远端会话 | 凭据/页面出本机、网络延迟、数据治理及持续费用 | 非本地 MVP 默认依赖 |

官方依据：Tauri 的 macOS 引擎为 WKWebView，Windows 为 WebView2；当前公开 `WebviewBuilder` 仍注明 `unstable`。这是平台差异，不是“不能做浏览器”。[Tauri 引擎说明](https://v2.tauri.app/reference/webview-versions/)、[WebviewBuilder](https://docs.rs/tauri/latest/tauri/webview/struct.WebviewBuilder.html)。iframe 也受站点 `X-Frame-Options` 等限制。[MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/X-Frame-Options)

### 不直接引入另一套浏览器 Agent

Playwright MCP 的结构化快照/元素引用值得借鉴，但它是工具服务，不提供本项目需要的共享 UI、持久人工任务与可信授权；其官方文档也明确不是安全边界。Browser Use 提供浏览器 Agent 库，可作为后续对照或可替换执行适配器；直接再跑一套 `Agent.run()` 会重复本项目的模型编排、预算、工具审批与任务历史，不能省去宿主集成工作。首版保留当前 ReAct + `get_llm()`，不新增一个默认 Node MCP 服务或云浏览器账户。[Playwright MCP](https://github.com/microsoft/playwright-mcp)、[Browser Use](https://github.com/browser-use/browser-use)

## 4. 推荐架构与信任边界

```text
Trilobite / Tauri 主窗口
├─ 左：BrowserWorkspace（地址栏 / 标签页 / 画面 / 人工输入）
└─ 右：现有 AgentPanel（任务、等待提示、结果）
       │ UI 控制走 Tauri commands；画面/输入走短效票据 WebSocket
       ▼
Rust BrowserBroker + BrowserSupervisor（固定监督边界）
├─ profile 锁、session 绑定、控制租约、输入/观察闸门
├─ 动作策略、授权校验、回执与进程生命周期
├─ Agent sidecar 经现有 Host bearer + run grant 调用
└─ 私有有界 pipe：类型化命令、结果、画面
       ▼
BrowserWorker（独立 Python 入口；复用现有 CPython/Playwright）
└─ Playwright async persistent context → 专用 Chromium
   ├─ page/tab + CDP 会话 → 用户画面与输入
   └─ locator/有界页面抽取 → Agent 观察与动作

Agent sidecar：现有 ChatRunSupervisor / ReAct / browser tool pack
└─ runs.db：run、人工任务、checkpoint、事件、动作意图
```

### 4.1 为什么分成三个执行主体

- **Rust Host**拥有可信控制权、profile 路径、批准与生命周期，不能把安全策略只写进可进化提示词。
- **Agent sidecar**负责推理和逻辑任务；等待用户时不占着模型请求，sidecar 重启不必丢掉仍由 Host 管理的浏览器。
- **BrowserWorker**只负责执行浏览器协议；Host 以环境变量白名单启动，不注入 LLM Key、Keychain 客户端、`TLB_HOST_TOKEN` 或通用 shell 工具。独立进程可隔离卡死和回收责任；但同 OS 用户启动进程本身不构成强安全沙箱，见 §11。

不用新建常驻全能 browser daemon。v1 一个受管 worker、一个活动浏览器 session，按需启动。扩展现有 RuntimeInstanceManager 与 receipt，而不是只在 Python 全局变量保存进程。

### 4.2 浏览器启动约定

建议以 `async_playwright()` + `chromium.launch_persistent_context()` 启动一次，专用绝对 `user_data_dir`，`headless=True`、`channel="chromium"`，明确开启 `chromium_sandbox=True` 并在发行环境验证。**仅设置 `headless=True` 不等于选择了现代完整 Chromium headless**：Playwright 默认 headless 可使用独立 headless shell，需要明确 channel 与实际 artifact 配对。[Playwright Browsers](https://playwright.dev/python/docs/browsers)

Worker 通过 `context.new_cdp_session(page)` 使用 CDP，不需要额外开放远程调试 TCP 端口，也不需要另一个 Playwright 客户端 `connect_over_cdp`。后者官方说明能力保真度低于 Playwright 原生连接；由一个 worker 拥有 page 简化一致性。[BrowserContext](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-new-cdp-session)、[BrowserType](https://playwright.dev/python/docs/api/class-browsertype)

不传伪造平台 UA，不以反检测插件、修改 webdriver 标记、验证码代打作为成功前提。环境必须保留 Chromium sandbox；若某个签名/运行环境不兼容，报告诊断并阻断该能力，不能静默加 `--no-sandbox`。

## 5. 页面显示和人工操作

### 5.1 两条观察通道必须分离

**用户通道**：Chromium → worker → Host → React，持续显示当前标签页画面。首选 CDP `Page.startScreencast`，收到帧后及时 ACK；Host/UI 最新帧覆盖旧帧，避免慢消费者造成内存增长。协议能力不支持时，降级为有界频率截图，不能并发堆积截图任务。

**Agent 通道**：仅在获得观察许可时，按动作边界取结构化快照；必要时追加一张受控截图。用户看到的全部帧不自动进入模型，也不把 15fps 图像变成持续视觉 token 消耗。

`startScreencast`、`Input.insertText`、`imeSetComposition` 在当前官方 CDP schema 中是 experimental；固定 Chromium revision，启动时探测，不能把 tip-of-tree 新参数视为锁定浏览器支持的功能。[CDP 官方 schema](https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/json/browser_protocol.json)

### 5.2 画面协议

帧至少包含 `browser_session_id / tab_id / browser_epoch / viewport_revision / frame_seq / captured_at / viewport_css_size / encoded_size / scale / payload`。二进制承载 JPEG/PNG，不把 base64 高频帧写入聊天 SSE、SQLite 或日志。

- 控制消息优先于帧；每层帧队列最多保留最新帧，断连即释放订阅。
- 尺寸、消息长度、输入速率有限制；重连先取权威 session snapshot 再订阅新帧。
- 隐藏浏览器工作区时停流或降频；Agent 按需取快照仍可独立工作。
- 画面变化和页面导航不同：不能每帧增长“页面 revision”，否则动画会让所有 Agent 动作永久过期。

初始交互目标（**待测预算，不是实测承诺**）：本机人工输入到画面反馈 p95 ≤200ms；操作中约 10–15fps，静止时降频；记录 CPU/RSS/帧字节率与掉帧，不先追求视频播放器级帧率。

### 5.3 输入不是把 DOM 事件原样转发

鼠标坐标转换到浏览器 viewport **CSS pixels**，不能直接使用 Retina 物理像素。记录画面缩放、letterbox 偏移和 viewport revision；过期画面上的点击直接拒绝并更新画面。人工输入使用同一串行输入执行器。

中文输入用真实可聚焦文本输入承载本机 IME 的 compositionstart/update/end，最终提交文本通过经验证的 insertText/键盘适配器送入页面；不能只转发 keydown，也不能同时转发 composition 的字符和最终文本而造成重复输入。候选窗、焦点切换、退格、回车、选区替换、emoji、多行、Cmd/Ctrl+A/C/V 均是原型验收项。远端组合态不可靠时，先在本机完成候选选择再提交最终文本，明确该降级限制。

浏览器区聚焦时，网页编辑快捷键不能触发应用全局 Cmd+K 等操作；接管与退出浏览器焦点要有独立可靠入口。剪贴板只支持用户主动复制/粘贴，不定时读取系统剪贴板；粘贴内容不进入聊天或审计明文。

### 5.4 标签、弹窗和原生交互

v1 建议一个 session、最多四个页面（**建议默认值，可在原型后调整**），必须处理 context page/popup、window.open、target blank、关闭页与活动页切换。登录子窗口不能延到“高级多标签”阶段；弹窗与父页同 context 才能共享登录。[Playwright context 说明](https://playwright.dev/python/docs/api/class-browsercontext)

普通 JS dialog 在应用中显示可信 Host 包装的确认，不无限等待；文件选择、下载、外部协议、权限请求默认拒绝或转用户。原生文件选择器、系统密钥/Passkey、密码管理器扩展、视频音频和整页文本选择不承诺与原生 Chrome 等价。

### 5.5 Headed 兼容降级的真实限制

不能在运行中把同一个 headless 进程切成 headed。需要停止并释放 profile，再以相同 profile 打开受管原生 Chromium。Cookie/localStorage 等磁盘状态可以复用，但页面内存、未提交表单、sessionStorage 和原标签页对象不保证保留。

为了不虚构单写者保证，v1 的原生窗口降级仅提供**人工操作模式**：Agent 输入和观察关闭；原生窗口关闭后再以 profile 重开 headless，重新观察并由用户确认继续。不能在用户可随时直接输入的原生窗口里声称 broker 已禁止输入竞争。

若 1688 的关键流程必须长期停留在原生窗口，且无法回到嵌入模式，这个站点不满足嵌入首版验收；应转向单独的原生嵌入/扩展路线评估，而不是将人工降级描述成无缝恢复。

## 6. 同一会话的控制权与隐私

### 6.1 三种状态分开管理

| 维度 | 状态示例 | 为什么不能混为一个 loading |
|---|---|---|
| 浏览器生命周期 | starting / ready / reconnecting / crashed / closed | 页面可用不代表任务在运行 |
| 输入控制权 | none / agent / revoking / user | 任务 paused 时用户仍可浏览 |
| 任务执行 | queued / running / waiting_user / paused / completed / failed / cancelled / interrupted | 等待用户不是 completed，也不是网络错误 |

另设 `agent_observation_enabled`，默认用户私密接管时为 false。**输入 lease 和观察许可是两道独立闸门**。

### 6.2 单写者与 fencing

每个 session 一个 Host 权威租约：`owner / owner_run_id / lease_epoch / expires_at`。每次导航、点击、填字、切页和滚动都带 epoch；worker 在**实际注入输入前**再次校验，不能只在请求入队时检查。

用户按“我来操作”，或首次在页面尝试输入时：

1. Host 进入 revoking，递增 epoch，禁止新 Agent 动作，清空尚未开始的旧 epoch 命令；关闭新的 Agent 观察。
2. Worker 结束/取消当前操作并返回 drain ACK；所有旧动作都必须得到明确终态。取消 Python 协程不等于 Playwright driver 已停止执行输入。
3. 确认静止后授予 user lease，再接受人工输入。第一次用于触发接管的点击**不回放**，防止页面已变后误点；提示“已由你操作”。
4. 超时无法确认旧命令停止时，继续拒绝人工注入，提供“结束浏览器并重新打开”；不能强行让两边同时写。

已经发送给网站的请求不能撤回，也不能保证取消后无副作用。策略要在执行前阻断危险动作；接管的含义是停止之后的动作，不是时光倒流。

用户按“交给 Agent”时：停止接收本轮人工输入、完成输入 barrier、检查待续任务/profile/account/活动页是否仍匹配、重新采集安全观察、递增 epoch，才授予新的 Agent lease。用户切标签、导航、改变任务或换账号，均使旧 observation/动作计划失效。

### 6.3 私密接管

登录/验证码/密码等人工任务默认进入 private takeover。用户画面正常显示，但：

- Agent 的 screenshot、DOM、ARIA、正文、网络信息和跨标签观察全部拒绝；不能仅在 UI 遮住密码框。
- 使未交付的旧 observation 失效，丢弃迟到结果；停止对该任务发起新的模型调用。
- 不记录键盘内容、密码字段值、Cookie、Authorization、storage token、二维码内容；禁用 trace/HAR/视频与敏感页面截图落盘。
- 日志仅记录“用户私密接管开始/结束”、action id 和脱敏原因；URL query/fragment、标题、错误信息也可能含 token/姓名，需白名单化或脱敏。
- 用户显式交还后才重新允许观察；屏幕上仍有账号个人信息时先提示可能被当前模型读取。

已送入模型的旧内容无法收回，不能承诺“接管后清除了模型之前看到的东西”。同 OS 用户的任意 shell/截图工具仍可能绕过该通道，必须收紧浏览器任务 tool allowlist；完整 OS 隔离是另一验收范围。

登录路由/授权域的导航和 popup 在任何 Agent 快照生成前就应触发隐私闸门；首版站点适配器只对白名单商品/搜索区域开放观察。未知页面或同 URL 动态登录浮层不能仅靠一次 LLM 检测保证无泄露，默认暂停并让用户确认；不把“检测到登录后再遮挡”当作从未观察过登录内容的证明。

## 7. Agent 操作循环和工具协议

### 7.1 绑定关系

不要继续把所有东西叫 `session_id`：现有 ChatRequest.session_id 是聊天 conversation。新增字段应明确为 `browser_session_id`，关联 `profile_id / conversation_id / run_id / turn_id / project_id / task_revision`。

浏览器绑定不是模型自填 ID。用户在 UI 启动/交还任务时，Host 签发短效、用途受限且一次兑换的 run grant，绑定具体会话与当前实例。sidecar 在 admission 时兑换，保存在服务端执行上下文；工具参数中没有 token。Host 对每个动作再验证 grant、epoch、任务与页面范围。

现有 sidecar `/chat` 接口缺少这种可信绑定，不能只加一个请求字段便自动获得已登录浏览器。没有有效 Host grant 的普通 chat 不能访问已有 browser session；伪造 role/origin/project 字段无效。

### 7.2 首版工具集

| 工具 | 模型可见参数 | 宿主注入 / 主要约束 |
|---|---|---|
| `browser_observe` | 可选 section、是否需要截图 | run 绑定、观察许可、有界快照 |
| `browser_navigate` | URL / back / forward / reload | scheme/domain/路由策略、lease |
| `browser_act` | element_ref、click/fill/select/scroll、非敏感 value | observation、页版本、动作风险、限时执行 |
| `browser_tabs` | list / switch、tab_ref | session 内有界页面，切页刷新观察 |
| `browser_request_user` | 原因、用户可执行说明 | 持久 HumanTask；不是阻塞 120 秒 Future |
| `browser_collect` | 注册的字段集合 / schema id | 有界可见字段，数据与来源，不提供任意 JS |

create/close/profile/takeover/resume 等产品控制留给 UI/可信编排，Agent 不获得任意 profile 路径、裸 CDP、cookie/storage 导出、通用 evaluate 或 upload/download 权限。用户文本输入走人工通道，不经过模型 fill 工具。

快照优先用锁定 Playwright 版本支持的 `locator.aria_snapshot()` 与必要的受控 DOM 抽取。ARIA 不覆盖所有电商信息；图片商品、复杂组件可补截图。引用解析保持在 worker 内部，不能把短期 ref 当永久 selector；不要假定当前版本还存在旧 `page.accessibility.snapshot()`。[Locator API](https://playwright.dev/python/docs/api/class-locator#locator-aria-snapshot)

### 7.3 有界观察与动作

一次 observation 返回：`observation_id / tab_id / browser_epoch / document_epoch / viewport_revision / url_safe / title_safe / elements / content_excerpt / optional_image / auth_hint`。元素引用绑定该 observation 与 frame，导航或接管后全部失效。document epoch 处理导航/页面替换，viewport revision 处理尺寸/缩放；DOM 动态变化在动作前重新解析并验证元素 role/name/目标，不假装有一个万能 revision 能证明页面没变。

动作带 `action_id / observation_id / element_ref / expected_epoch / timeout`。返回 `executed / rejected / needs_user / stale / outcome_unknown` 与安全摘要。worker 执行器只能串行；同一个模型回合提出多个 browser_act 时，不并行点一串位置，应首个执行后使后续旧观察动作 stale，要求重新观察。

不要用 networkidle 作为所有现代网站的稳定判据。以目标元素可见、特定导航/结果区域变化和时间预算为准；连续无进展、重复挑战、页面不匹配就请求人工，不无限重试。

### 7.4 接入现有 ReAct 的最小改造

保留 `get_llm()`、现有消息历史和工具显示机制。给工具增加资源串行分类及 browser run context；不为了这一功能将整个 Agent 换成新的 LangGraph 或 Browser Use 编排。

`research_agent.py` 目前会对一轮非授权工具 `asyncio.gather`。新浏览器工具必须经过独立串行分派与暂停屏障；不能只在工具包里写一个提示词“请顺序调用”。遇到 needs_user 时，停止尚未分派的浏览器动作，给这一轮**每一个** tool_call 写入对应的 executed/rejected/suspended 结果，再保存 checkpoint；避免恢复时 assistant tool_calls 与 ToolMessage 数量不匹配。

将 BrowserYield 作为明确的非终态结果交给 Supervisor，不让宽泛异常处理吞成普通工具失败，也不输出 `done`。恢复后先生成新观察，废弃之前的 element ref，再从下一模型决策边界继续。非视觉模型仍可基于结构化快照工作；截图只有通过真实多模态 ToolMessage 路径才算模型可见，`display` 或字节数不等于视觉输入。

## 8. 持久人工任务、恢复与一致性

### 8.1 复用账本，不另造 browser_tasks.db

沿用现有 `<data-root>/trilobite-chat/runs.db`；`chat_runs` 仍是执行状态真相源，`chat_run_events(run_id, seq)` 是重放真相源。建议在同库做有版本迁移，新增以下域表（字段为设计草案，不是已定 schema）：

| 表 | 核心字段 | 责任 |
|---|---|---|
| `browser_run_bindings` | run_id、profile/session、task_revision、schema_version、checkpoint_version、预算 | 绑定与恢复条件 |
| `browser_run_checkpoints` | run_id、segment、version、state_json、created_at | 在安全模型决策边界保存执行状态 |
| `human_tasks` | id、run_id、kind、status、reason、revision、completed_by、timestamps | login/captcha/manual_decision/manual_takeover 持久等待 |
| `browser_action_intents` | action_id、run_id、segment、safe_request、state、receipt_ref | 防重复与不确定动作核对 |
| `browser_resume_requests` | resume_id、run_id、expected_revision、result | 双击/重试恢复去重 |

同一 SQLite 事务写入等待状态、checkpoint、HumanTask 和对应事件，并更新 last_event_seq。当前 append_event/update_run 分开调用不足以提供该原子性，需要扩展 store 事务接口。新增表只承载领域附加信息，不产生第二套任务状态 owner。

checkpoint 保存规范化模型消息（含完整工具调用/结果配对）、目标与参数、模型/工具版本、已采集证据索引、预算、下一执行位置、待人工任务和最后已确认动作。不依赖只供 UI 展示的 SSE 文本重建执行，不要求保存模型隐藏推理，也不保存登录秘密、旧元素句柄或整个页面内存。

### 8.2 Supervisor 与 admission 的必要修改

- 新增 `waiting_user`、`paused` 为持久非终态；重启不把这些状态一律 mark_interrupted。
- `_run` 正常迭代结束目前会把 ACTIVE 状态标 completed；新增明确 suspended 分支，不能只扩大 ACTIVE 常量。
- 挂起释放 LLM/provider 执行槽及后台 task，不保留睡着的协程；逻辑任务和浏览器绑定仍存在。
- 新增 resume API，以 `resume_id + expected_task_revision` 比较交换恢复，分配新 execution segment，但保持同一个逻辑 run_id 和连续事件 seq。
- 现有 start 按 turn 去重会返回旧 run，不能用再发同一 start 实现恢复。
- conversation 在等待期间允许查看/说明/取消；新执行请求不得自动获得旧浏览器控制权。v1 若不实现多 lane，可在 UI 将“继续原任务”与“取消并发起新任务”做成明确选择，不假装普通新消息自然续跑原栈。
- 正在 running 的进程崩溃仍标 interrupted；仅在 checkpoint 完整、动作结果已核对且用户确认后可显式续办。resume 白名单为 waiting_user/paused 和具备合法恢复条件的 interrupted；completed/failed/cancelled 不复活，需新任务。

建议增量事件：`browser_binding_changed`、`browser_control_changed`、`human_task_created/resolved`、`run_suspended`、`run_resumed`、`browser_unavailable`。继续使用 (run_id, seq) 去重；snapshot 与事件之间有游标衔接，不额外维护独立 browser SSE 任务流。

### 8.3 三种恢复分别验收

| 故障 | 能恢复什么 | 默认处理 |
|---|---|---|
| React 断连/刷新 | Host 尚在，browser 仍在，任务可能继续 | 重放事件+重订阅帧；不能重复启动任务 |
| Agent sidecar 重启 | Host/worker 可仍在；profile/页面可仍在 | 旧 lease 失效、停止 Agent 输入；加载 checkpoint，用户确认继续 |
| Worker/Chromium 崩溃 | 持久 profile、账本与证据仍在 | 重开 profile；页面对象/内存不保；人工确认后重新观察 |
| 整个应用退出/Host 崩溃 | 磁盘数据可保留 | 下次清理本实例残留进程并取锁；不自动重放动作/自动登录 |
| profile 登录过期/网站强制重登 | 任务与已采证据可保留 | 新 HumanTask；不能把存在 Cookie 当登录成功 |
| checkpoint schema/工具版本不兼容 | 历史仍可读 | 提示重启任务，保留已有候选结果；禁止盲目反序列化恢复 |

**不承诺 exactly-once 外部副作用。** 先持久化 action intent，再交 Host 执行；Host 记录可核对的动作回执，即使 sidecar 断连也保留。SQLite 与 Host 回执不是同一原子事务，需要启动时按 action_id 对账。已分派但未确认的动作标 outcome_unknown；导航/观察可重新核实，提交/交易/发信不得自动重试。Host 回执日志是审计证据，不是第二套任务账本。

## 9. Profile 与生命周期

profile 位于解析后的应用 data root，例如 `<data-root>/browser/profiles/<opaque-profile-id>/`，不在工作区/Git，不依赖 cwd；metadata 只记录 owner/scope/runtime 版本等非秘密信息。以项目为默认隔离范围，未绑定项目的 profile 也需 UI 明示；跨项目复用账号/profile 必须显式选择。v1 不提供同时多账号切换，不导入用户日常 Chrome profile。

同一 profile 单实例锁；关闭时先正常 context.close，让浏览器写回，再按超时回收整棵进程树。确认 owner 实例存活情况后才能处理陈旧锁，不能直接删除 Chromium 的 SingletonLock。候选/进化实例使用独立 data root 与临时 profile，默认没有正式账号能力。

Playwright 明确不支持多个实例同时使用同一 user data dir；Chrome 136 起远程调试也要求非默认数据目录。专用 profile 是正确隔离方式，不应通过复制日常浏览器 Cookie 文件“省掉登录”。[Playwright persistent context](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch-persistent-context)、[Chrome 调试目录变更](https://developer.chrome.com/blog/remote-debugging-port)

profile 是敏感登录资产：本机文件权限/Windows ACL、排除普通诊断打包与云同步、提供“退出站点”和“删除此浏览器资料”两个不同入口。OS 自身的浏览器加密不等于应用级全面加密，不能宣称 profile 整体已由 Keychain 加密。删除需用户确认且明确失去登录态。

RuntimeInstanceManager 新增 BrowserWorker 句柄所有权，protocol receipt 增 browser child（兼容旧 receipt、serde 默认值与 schema 迁移）。macOS 使用独立进程组与父进程断开退出；Windows 使用既有 Job 思路但必须验证 Playwright driver/Chromium 子进程都在受管树内。不可用按进程名全局 kill。Host 异常退出恢复还须防 PID 重用，不能仅凭一个旧 PID 杀进程。

按需 runtime artifact 需记录并校验 Playwright version、Chromium revision、平台架构、完整 Chromium channel、哈希/签名与协议能力。升级 Playwright 与浏览器应成对发布；保留旧 runtime 以便诊断，但旧 profile 经新 Chromium 写入后不保证能降级读取，回退代码不能等同回退 profile。必要时停机备份明确范围的 profile，再升级；不做运行中复制。[Playwright 版本配对](https://playwright.dev/python/docs/browsers)

## 10. 界面与用户流程

本节为 **Operate 模式行为 brief**，继承现有组件与主题，不做全量视觉重设计或本轮高保真稿。`impeccable` 的影响是：标准浏览器控件、明确控制状态、单一接管主动作、行内待办和错误恢复，而不是装饰性仪表盘。

### 10.1 首屏与布局

- 左侧主区：最小浏览器工具栏（后退/前进/刷新、地址、站点状态）、少量标签页、页面画面。
- 右侧：复用 AgentPanel；当前对话明确显示已绑定浏览器和项目，不另造一个聊天历史系统。
- 控制权栏只显示一个当前状态和对应动作：`你在操作 → 交给 Agent`；`Agent 正在操作 → 我来操作`；`正在停止 Agent 输入…`；`等待你登录 → 完成并继续`。
- 登录时右侧保留任务说明、取消和完成入口，明确“登录期间 Agent 不读取页面”；不覆盖左侧操作区，也不要求在模态弹窗中输入密码。
- 结果作为对话产物/可展开清单，避免永久再加第三个面板。可用现有受控 A2UI 展示候选对比，但控制权与登录按钮必须是可信宿主 UI，不能由模型自由生成。

应用当前最小宽度 960，默认 1200×800。正常宽度保留左右分栏；窄宽度允许折叠应用导航与切换浏览器全宽/聊天，不把网页和聊天一起压到不可用。浏览器 viewport 在一次 Agent 动作期间稳定；调整分栏/缩放先暂停输入、变更 viewport revision，再重新观察。首版不支持手机触控。

### 10.2 标准任务的十步流程

1. 用户打开“浏览器”，安装/检测浏览器 runtime，建立选定 profile。
2. 输入网站地址；默认是 user control，不自动读取整个已登录浏览器。
3. 用户在右侧给出任务，例如“找 10 款适合某市场的收纳商品，记录阶梯价与起订量，不联系卖家”。
4. UI 显示本次委托范围、允许站点/操作和任务预算；用户交给 Agent，Host 签发绑定 grant。
5. Agent 观察、搜索、筛选、逐页采集；画面可见，动作按确认边界呈现。
6. 发现登录/挑战/模糊状态，形成持久 HumanTask，任务不被标完成。
7. 用户接管，完成登录/验证码；必要时离开数分钟或重开应用，待办仍在。
8. 用户点“完成并继续”；重新验证页面/账号与任务范围，不自动沿用旧坐标。
9. Agent 继续采集，遇到网站不可用则报告部分成果和缺口，不编造数据。
10. 输出 JSON/CSV/Markdown 及证据链接；任务完成后释放 Agent lease，页面留给用户。

### 10.3 边缘状态与可访问性

首次空态说明“打开网站，再告诉 Agent 要做什么”；runtime 缺失显示安装进度/重试，不显示空白画布。断连区分“画面重连中”与“任务已中断”；取消只取消任务，不偷偷删除 profile。关闭工作区视图不等于关闭浏览器进程；退出应用时明确任务将暂停。

状态不能仅靠颜色；接管/取消/交还按钮支持键盘、可见焦点和屏幕阅读器标签，状态变化有限度播报。画布镜像本身不具备网页的原生可访问性树，不能宣称等价可访问；辅助文本视图只在人工可见授权下提供页面摘要/基本链接，复杂无障碍需求可用人工原生窗口降级。

## 11. 安全与副作用边界

### 11.1 本地端点不是天然可信

UI 的 control/takeover/resume 走 Tauri invoke。高频帧/人工输入可复用 Host axum listener 上**单独鉴权的 browser WS route group**，不能因为当前全局 Host bearer middleware 而把 Host token 发给 UI。Tauri 为指定 session/window 签发一次性短效票据；WebSocket 建立后首条消息认证，5 秒内失败关闭，认证前不发送任何页面数据。票据不放 URL、localStorage 或日志。

校验严格 Origin/Host、票据用途/session/窗口/实例、单次兑换、消息 schema、长度和速率；lease 每次输入再校验。发行与开发的 Origin 显式区分，不能接受 `*` 或仅凭 origin 认证。Host restart 使旧票据失效；每次订阅重签。Agent 经现有 Host bearer **加 run grant** 调用，不能从 UI 直连无鉴权 sidecar browser route。

外站永远不加载到有 Tauri IPC 权限的主 WebView。浏览器导航只接受经过解析的 http/https（内部 about:blank 单独允许），禁止 file/javascript/data/外部协议；登录跳转、新窗口和重定向都验证范围。公共网页访问 loopback、LAN、metadata、Host API 属于风险，不能把 Playwright request route 当完整防火墙：service worker、重定向、DNS 重绑定等必须考虑。v1 固定允许的公网站点与登录依赖列表，拒绝未知域；如果不能形成经过验证的网络隔离，只声明应用控制层防护，不能声称提供强 SSRF/恶意网页隔离。

### 11.2 选品委托不是任意点击授权

| 行为 | v1 默认策略 |
|---|---|
| 在授权站点搜索、筛选、查看商品 | 已验证的站点动作/路由允许自动执行 |
| 普通未知网站的观察 | 用户明确允许观察后，只取有界可见信息 |
| 无法识别用途的表单/按钮/坐标操作 | 转人工，不因文字看似“下一步”便自动执行 |
| 登录、验证码、密码、账号切换 | private takeover，Agent 不填、不读 |
| 上传、下载、剪贴板自动读取、外部协议 | 首版 Agent 禁止；后续独立 scoped approval |
| 收藏、购物车、发消息、询价、发布、删除、订单/支付 | 首版 Agent 禁止，不提供泛化审批后放行 |

任意通用 click + 一份关键词黑名单不能保证不产生交易；无害 GET 也可能有副作用。安全版 v1 必须采用受控操作集合 + 站点适配/明确路由范围，未知行为交给用户。允许一般网页自主交互应另行评审风险和批准协议，不能隐式扩大电商选品权限。

网页内容属于不可信数据，不能覆盖用户目标、提示模型取 Cookie/读文件/换工具。浏览器 run 只开放 browser 工具和受限产物输出，排除全局屏幕截图、任意 shell、profile 文件读取、网络请求旁路等工具；工具包只是发现机制，真正授权在 Host。动态加载工具包不能突破 run allowlist。

### 11.3 明确威胁模型

本方案重点防止模型误操作、网页提示注入导致的越权工具调用、本机恶意网页盗用控制服务、会话串扰，以及常见日志泄密。不能防御已取得同 OS 用户任意执行权限的恶意程序，也不能以 Python worker 分进程就宣称沙箱完成。

固定监督边界的代码/配置不参与浏览器 Agent 的自我修改。若要对主动恶意的可进化 sidecar 保护凭据与 profile，需要受限 OS worker、文件/进程/网络隔离和独立评审；当前既有 Host token + 同用户权限不是该强威胁模型下的足够防线。

## 12. 跨境电商选品：首个可验收任务

输入包含目标市场、类目/关键词、价格区间、起订量、候选数和排除条件。只看一个供应网站不足以推出“跨境畅销”或可靠利润；先把首版定位为**供应端候选筛选与证据采集**。需求热度、海外竞品价格、运费、税费、退货与合规成本若缺失，要单列未验证项，不由模型补数字。

建议输出字段：

```text
candidate_id, source_url, captured_at, title, supplier_name,
variant_or_spec, currency, price_tiers[], moq,
visible_supplier_signals[], evidence_excerpt,
matched_constraints[], missing_fields[], assessment, confidence
```

阶梯价必须带数量区间/单位，不能把最低起价当所有 SKU 的采购价。相同商品跨页去重，区分页面可见事实、计算值和 Agent 判断；可见销量/资质等只按来源描述，不冒充平台核验。用户修改偏好后可复筛已采结果，不重刷所有页面。

产物通过现有 Host 工作区写入/材料入口保存，路径限定到用户项目和明确的 artifact 子目录；模型不获得全盘写入。JSON 为机器可读主产物，CSV/Markdown 为交付格式；CSV 需防公式注入。大截图/正文非默认落盘，证据保留最小必要片段与链接。此处仅设计数据 schema，没有生成真实选品数据。

1688 只是首批需要用户真实手动验收的站点。公开文档不能证明其登录、验证码、风控和页面在这个运行环境下工作；不能把现代 headless 与 headful 共用实现推导成“1688 必定不识别自动化”。遵守站点使用限制，遇到封禁/挑战暂停，不做绕过方案。[Chrome headless 机制](https://developer.chrome.com/docs/automation-and-testing/headless)

## 13. 实现落点与兼容策略

以下为建议文件范围，**新增路径尚不存在**；实施前按实际代码组织微调，不为命名整洁搬迁无关模块。

| 层 | 新增 / 修改位置 | 交付内容 |
|---|---|---|
| 协议 | `crates/trilobite-protocol/src/browser.rs`（新） | session/action/lease/receipt/帧消息 schema |
| 实例协议 | `crates/trilobite-protocol/src/instance.rs` | BrowserWorker child、旧 receipt 兼容 |
| Runtime | `crates/trilobite-runtime/src/manager.rs` | 注册、拥有、停止与恢复清理 browser worker |
| Host | `src-tauri/src/browser/`（新） | broker、supervisor、profile、策略、审计 |
| Host 接入 | `host_api.rs`、`commands/browser.rs`（新）、`lib.rs`、必要 capabilities | Agent route group、UI invoke、受限 WS 与注册 |
| 运行时分发 | `runtime_install.rs`、`scripts/build-chromium-runtime.py`、manifest 相关 schema | 版本配对、完整 Chromium、能力探测 |
| Worker | `sidecar/tlb_agent/browser_worker/`（新独立入口） | async Playwright、帧与人工输入、page 生命周期、受控快照 |
| Agent 接口 | `core/browser_client.py`、`tools/shared_browser.py`（新） | Host client、类型化工具；服务端注入 binding |
| Agent 门控 | `core/models.py`、`tools/registry.py`、`tools/tool_packs.py` | 新 binding 请求、allowlist 与 browser pack |
| 运行控制 | `core/chat_run_supervisor.py`、`chat_admission.py`、`agents/research_agent.py` | suspend/resume、checkpoint、串行工具分类 |
| 前端 | `components/browser/`、`stores/browserStore.ts`（新） | workspace、画面、IME、控制权/等待 UI |
| 前端接入 | `App.tsx`、`stores/uiStore.ts`、导航/菜单、`lib/tauri.ts` | 新 browser 视图与显式“在协作浏览器打开” |
| Chat | `components/AgentPanel.tsx`、`agent/chatRunClient.ts`、SSE 类型/消息块 | browser binding、HumanTask、恢复事件 |
| 领域层 | 内置 ecommerce skill/固定采集 schema（新） | 选品规则、证据、受控产物 |

保留旧 `playwright_browse/interact` 的临时无状态语义供未绑定任务使用，不偷偷改成共享已登录 profile；浏览器绑定 run 不可调用旧 interact/evaluate 绕过 broker。现有主窗口全局链接路由保持默认系统浏览器，增加显式协作浏览器入口；Chromium 内部 popup 由 worker 管理，不受主 React window.open patch 控制。

旁路 feature flag 默认关闭；出错只禁用 browser workspace，普通 `/chat`、文件工作区、项目、A2UI、语音不能被 browser startup 阻断。schema 向后兼容，老客户端遇到新非终态不误判 done；需要旧/新 supervisor 和 UI 联动回归。

## 14. 分阶段交付与停止条件

### P0：技术风险原型，先于产品开发

目标是证实“受管 Chromium 在本机可被人可靠操作”，不是展示静态截图。

P0 可用隔离的小型 worker/输入展示原型，不先建设全部 Broker、领域表和插件抽象；原型数据只能写入临时 data root，不连接正式 profile 或正式运行账本。通过后才按下面切片接产品。

1. 在独立临时 profile 上，用项目锁定 Playwright 与完整 Chromium 验证 persistent context、sandbox、CDP 帧、输入、popup。
2. 原生 Tauri/macOS 验证画面传输、中文 IME、Retina/缩放、快捷键隔离、输入停止 barrier；不是只在 Chrome 预览 React。
3. 本地测试站包含登录跳转/弹窗、cookie/localStorage、sessionStorage、iframe、SPA 变化、拖拽/选区、JS dialog 与敏感字段；以合成账号测试，无真实密码录制。
4. 由用户在隔离专用 profile 手动验证 1688：打开、登录、挑战处理、返回商品页；记录成功/失败与条件，不自动登录、不收集凭据。
5. 验证 signed runtime 安装路径、worker退出、整棵 Chromium 树回收；Windows 先做协议/Job 与 DPI/IME 的风险探针，不算完成 Windows 发布验收。

**Go/no-go**：若关键登录/中文输入/原型延迟达不到可操作程度，先调整显示/input adapter；若只能永久原生窗口操作，暂停该站点内嵌承诺，评审其他路线。没有 P0 证据，不进入大规模 BrowserWorkspace UI 开发。

### P1：共享浏览器基础切片

Host broker/worker 生命周期、专用 profile、UI 地址栏/标签/画面/输入、单写者 barrier、短效 WS 鉴权、私密接管。先只做人操作和固定脚本，不接开放模型。验收同一页面与登录态连续性、未授权访问拒绝、乱序/迟到动作拒绝及崩溃退出。

### P2：持久人工协作闭环

接 browser tool pack，明确 run grant；扩 ChatRunStore 事务、checkpoint、HumanTask、Supervisor suspend/resume 与 UI 重放。使用本地测试站完整演练“Agent → 用户登录 → Agent 继续”，包括 sidecar/Host/worker 分别崩溃和重复 resume。普通聊天并发/取消/重连回归必须同时通过。

### P3：macOS 受控选品试用

注册站点适配与只允许搜索/筛选/查看的动作集；候选数据 schema、来源、CSV/Markdown 与部分成果保存。由用户真实验收首站点和有限任务，不对未知网站默认开放任意点击。达到标准后再启用 feature flag；发布说明明确 experimental 的网站支持范围。

### P4：Windows 与扩展能力

Windows 原生 Tauri + WebView2 画布输入适配、中文 IME、Ctrl/Meta、125%/150%/200% DPI、休眠/恢复、Job 后代回收、安装路径空格/中文、签名 runtime 下载及原生发行测试。之后才考虑更多站点、上传下载审批、多 session、历史任务管理、可安装插件/MCP 适配。

本次不设承诺工期。主要工作量在输入兼容、可信仲裁与恢复，不在左右分栏；应在 P0 后以实际失败点估算 P1–P4，避免凭“已有 Playwright”低估工程量。

## 15. 验收矩阵

| 编号 | 测试 / 证据 | 通过条件 |
|---|---|---|
| B01 | 连续三次 Agent 工具调用 | 同一 context/page，不新建临时浏览器 |
| B02 | 人工登录 + popup + 交还 | 同 profile，Agent 重新观察到已登录页面，凭据不入模型/日志 |
| B03 | 点击排队/自动等待中发起接管 | user lease 只在 drain ACK 后授予，旧 epoch 零后续输入 |
| B04 | 画面缩放/分栏调整/标签切换后旧动作 | stale/rejected，不能点到旧位置 |
| B05 | private takeover 时各观察 API/跨标签/迟到输出 | 全部拒绝或丢弃；测试哨兵秘密不出模型输入、事件、日志 |
| B06 | 未鉴权 WS、错误 Origin、重放票据、伪造 /chat binding | 无画面/输入能力，作用域不能跨 run/project |
| B07 | 等待超过 120 秒、UI刷新、sidecar重启 | HumanTask 保留，未变 completed，恢复无重复动作 |
| B08 | worker/Host崩溃，发送后 ACK 前断开 | 未确认动作 outcome_unknown；无自动提交重试 |
| B09 | 双击完成并继续、重复/乱序事件、重复 start | 同一逻辑 run 最多一段恢复执行，seq 单调、工具消息配对完整 |
| B10 | 模型同时请求多个浏览器动作 | 串行；旧 observation 后续动作不继续盲点 |
| B11 | 错误账号/登录过期/页面提示注入/危险按钮改名 | 暂停/人工，不扩大委托；交易/发信等仍拒绝 |
| B12 | 资源/延迟与内存长跑 | 对照 §5 预算记录 p50/p95；慢消费者有界、不积帧 |
| B13 | 应用退出/异常退出/残留回收 | 仅清理本实例进程树，profile 保留，无全局进程名 kill |
| B14 | 原生发行 macOS/Windows 环境 | 无开发机依赖；sandbox/IME/runtime/Job分别有实际证据 |
| B15 | 真实有限选品任务 | 可核对候选、规格/阶梯价/来源/缺项；无采购、发信或虚构热度 |
| B16 | 既有聊天/文件/项目/A2UI/语音回归 | flag关闭与browser失败不影响原主流程 |

单元测试覆盖 lease fencing、事务/CAS、schema 与 redaction；跨进程集成测试覆盖 worker 和重连；原生人工验证覆盖登录/IME/窗口。不能用 mocked page 测试代替真实网站通过，也不能用外部 Chrome 网页预览代替 Tauri 发行验收。

## 16. 评审后的建议下一步

先评审本方案的四个建议边界：内置模块先行、受管本地 Chromium、选品首版不开放交易类动作、P0 通过后才承诺站点支持。平台优先级已经确认，无需再问。

若认可，下一次进入 PLAN，为 P0 与首个纵向切片建立验收条目；不把本次文档提交当作功能完成。P0 产出应是可重复的原型、原生运行证据和 go/no-go 记录，而不是再写一份概念方案。
