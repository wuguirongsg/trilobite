# 浏览器驱动选型复核

状态：Proposed / 只读评估，未授权迁移。依据当前 HEAD `2c3a813`、最小操作闭环 `43b2bba`、打包修正 `c7e669f`；未运行新的浏览器实验、未开启 CDP、未改运行代码或 passes。

## 核实

- `43b2bba` 已实现宿主有界操作循环、接管/停止与固定 CEF inventory/act 脚本，但真实模型闭环/时序压力仍未验收。
- `c7e669f` 修正 CARGO_TARGET_DIR 下静默打入旧浏览器；旧 UI 不能据此归因于驱动路线。
- `2c3a813` 的 spike 记录证明 Playwright connect_over_cdp 可操作同一内嵌内容页，fill/click/读回/截图成功。但同一个无鉴权回环端点也枚举了工具栏与聊天面板；这是产品准入阻断，不是“Playwright 不可用”。
- 现有 `sidecar/tlb_agent/tools/browser.py` 每次启动新的 headless browser/context，不是共享可见浏览器适配器，不可原样复用。
- 自研 act.js 使用 HTMLElement.click、value setter 与 dispatchEvent，inventory 是 ≤80 个当前视口元素，跳过 iframe。不能把这一小套固定脚本等同于完整浏览器驱动；动态定位、事件链、遮挡/稳定/禁用态等待与复杂表单需要继续自建。

## 建议（待批准）

长期优先复用 Playwright 的操作/定位/等待能力，保留 CEF 可见浏览器、profile、原生人工操作，以及自研授权/接管/隐私/动作审计。不是用 Playwright 替换浏览器壳、Agent 框架或监督层。近期不直接打开当前 CDP 端点进入产品路径；原驱动保留为基线，不做全面迁移。

先做安全连接与同页对照验证，再决定后端替换：可信 UI 不可被控制端点发现或操纵；底层 CDP 不可旁路接管/隐私；稳定绑定内容 target；登录后沿用同一 context；等待中的动作在接管后不得继续派发；动态 DOM/受控输入/真实 Enter/iframe/长页滚动/重连需通过测试。Windows 的 CEF 宿主/打包/sandbox 仍是独立验收，不因选 Playwright 自动完成。

内容与可信 UI 分开是可选实现之一；不同 RequestContext/普通 renderer 进程分离不等于独立 CDP 权限边界。仅代理鉴权、仅筛选 pages 或随机端口，也不能修复仍可直连的底层端口。完整同 OS 用户恶意进程隔离仍需独立威胁模型，不能承诺绝对隔离。

另一个候选是 CEF 每 BrowserHost 的 ExecuteDevToolsMethod / AddDevToolsMessageObserver：官方接口无需开启 remote-debugging session，本机 cef 154 Rust binding 也有。这可供原驱动升级，避免继续手写 DOM 输入模拟；但它不直接等于 Playwright 官方连接协议，接入 Playwright 所需的 Target/session/事件转接成本尚未验证。

## 文档纠偏与官方依据

- Playwright 官方明确：connect_over_cdp 仅 Chromium，保真度低于原生 Playwright 协议；非 Playwright 启动参数也可能影响功能。CEF spike 不能推广为全部特性兼容。https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp
- Locator 每次动作重新解析元素；click 自动检查可见、稳定、可接收事件及启用态。https://playwright.dev/python/docs/locators 与 https://playwright.dev/python/docs/actionability
- 操作接口区分 fill、逐键输入和 press。https://playwright.dev/python/docs/input
- Spike 文档关于“page.route 经 CDP 本来就不支持”的断言没有本次实验支持，也不是 BrowserType 文档列出的普遍禁令；应视为待测，不以此否定网络拦截能力。https://playwright.dev/python/docs/api/class-page#page-route
- CEF BrowserHost 内部 DevTools API 不要求远程调试会话：https://github.com/chromiumembedded/cef/blob/master/include/cef_browser.h

当前本机 Playwright 包为 1.61.0；后续应记录并固定实际验收的 Playwright/CEF 版本组合，不以 pyproject 的 >=1.44 下限代表已验证组合。
