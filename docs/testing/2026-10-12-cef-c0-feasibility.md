# CEF C0 可行性实验记录

状态：**experimental，部分实机证据完成，C0 未整体验收**。2026-10-12，macOS arm64。
用户本轮只批准 C0；主应用的 WKWebView 入口未替换，Agent/sidecar 未接入。

## 实现与可复现入口

独立 Rust workspace：`experiments/cef-browser/`，不修改主应用 Cargo 依赖。
构建/运行步骤见 [README](../../experiments/cef-browser/README.md)。
生成 app 位于 `experiments/cef-browser/target/c0-bundle/trilobite-cef-c0.app`，
bundle ID 为 `com.trilobite.cef-feasibility`，不冒充主应用。

固定 `cef` / `cef-dll-sys` 为锁文件中的 `154.5.0+154.0.34`，匹配运行时为
`cef_binary_154.0.34+g14c5a08+chromium-154.0.8037.98_macosarm64_minimal.tar.bz2`。
下载器核对上游 SHA-1 `b7081f6609e5edccf07be96b5d7977329fbe1bdf`；
这不是产品发行的签名清单/SHA-256 验证。上游源码出处和 MIT 许可见
[UPSTREAM](../../experiments/cef-browser/UPSTREAM.md)。开发 app 约 326 MB，
尚未完成发行签名、公证或 Windows 打包；SDK/app 均留在忽略的 `target/`。

宿主使用真实 CEF Views/windowed 页面，不是截图流；macOS 主线程消息循环、
framework/helper 布局、原生编辑/缩放菜单与退出清理已实现。
复用原手动夹具 HTML，不新增产品视觉体系。独立设计复核按 impeccable
契约替代角色执行，结论仅为此测试窗口可交付，不代表 C0 安全验收。

**本次增量（experimental）**：窗口现在用 CEF Views 水平分栏。左侧仍是允许的
手动网页；右侧为 300px 固定 data-URL 本地状态视图，使用独立、非持久 Cookie 的
request context。两侧不是 iframe 关系、没有共享 DOM，也没有 renderer→host 消息
桥接。右侧 CSP 禁止脚本、网络连接、表单与 base；请求回调只允许其确切 data URL。
这只是 C0 的窄隔离证据，不是未来 Agent IPC 或恶意网页对抗的完整安全证明。
**窗口框修复（实机复验）**：上一版宿主窗口用 CEF `RuntimeStyle::ALLOY`，标题栏为自绘紫色胶囊，不符合方向契约的原生窗口要求；已改为 `RuntimeStyle::DEFAULT`。2026-10-12 14:17 真机启动隔离 app 复验：窗口显示 macOS 原生红黄绿按钮、紫色胶囊消失；`trusted-pane-desktop.png` 已据新构建重拍。

## 已取得的证据

| 检查 | 结果与边界 |
|---|---|
| 真正的网页显示 | 原生 CEF 窗口显示本地测试页及 `https://example.com/`；非主应用 WebView |
| 手动操作 | ASCII 输入、全选、中文粘贴、两行粘贴、按钮点击改变状态可用；未证明中文 IME 或复制往返 |
| 原生窗口 | 宿主窗口改用 CEF `RuntimeStyle::DEFAULT`；2026-10-12 14:17 真机复验显示 macOS 原生红黄绿按钮，已不再是 Alloy 自绘紫色胶囊；焦点、缩小重排、查看菜单放大与 Cmd+0 复位可用 |
| 持久化 | 同一测试服务端口 52502、同一私有 profile，正常退出/重启后服务读到虚构 Cookie |
| 生命周期 | Cmd+Q 与关闭按钮分别验证正常退出；退出后宿主及其 helpers 无残留 |
| Popup | 测试页打开弹窗被拒绝，记录 `C0 popup denied`，未创建新窗口 |
| 双视图隔离 | macOS 实机显示左网页/右固定本地状态视图；右视图独立 context、无 Cookie 持久化、无 iframe/DOM/消息桥接；中文 UTF-8 内容正常显示 |
| Sandbox 配置 | 编译启用 sandbox、`no_sandbox=0`；helper 参数含 seatbelt，未使用 `--no-sandbox`；实机日志出现 `process_requirement.cc` 签名校验失败 `Code=-67030`（ad-hoc 开发签名），仍不等于有效隔离审计 |
| 自动检查 | 6 项测试、全部 bins 构建、开发 bundle、严格 Clippy、fmt 与 diff 检查通过 |

复核截图（均为虚构输入，无账号数据）：
[常规窗口](../../experiments/cef-browser/.impeccable/review/desktop.png)、
[缩小窗口](../../experiments/cef-browser/.impeccable/review/compact.png)、
[公共网页](../../experiments/cef-browser/.impeccable/review/public-page.png)、
[左右隔离视图](../../experiments/cef-browser/.impeccable/review/trusted-pane-desktop.png)。
系统截图指示图标不属于应用 UI。独立界面结论见
[review.md](../../experiments/cef-browser/.impeccable/review/review.md)。

测试命令（从实验目录执行）：

```sh
cargo test --locked --no-default-features
cargo build --locked --bins
cargo run --locked --bin cef-c0-bundle
cargo fmt --all --check
cargo clippy --locked --bins -- -D warnings
```

本机 Clippy 的另一构建哈希触发重新下载，沙箱内 DNS 不可用；指向已下载的
匹配 SDK 后成功：`CEF_PATH=<绝对匹配 SDK 路径> cargo clippy --locked --bins -- -D warnings`。
不能把该下载限制当作 CEF 运行失败。

## 安全边界与已知限制

专用绝对数据根、profile 子目录 0700；拒绝 profile 叶子符号链接和父路径穿越。
不复制 Safari/Chrome/WK 会话，不读 Keychain，不注入 JS bridge，不开放 IPC/CDP。
不接受外部 Chromium 命令行开关。宿主回调拒绝 popup、下载、文件对话框及权限请求；
除 popup 外，未做所有拒绝路径的原生安全攻击验证。

导航门只约束顶层 URL；阻止本地 IP 字面量/部分本地域名，不是 DNS、子资源、
重绑定或浏览器网络层沙箱。测试 loopback 仅按显式端口开放。
右侧 C0 状态视图与左外站已做独立 request context、固定 URL 和无 bridge 的最小
分离；尚未证明对恶意网页、子资源、导航竞态或未来 IPC 的安全性，不能把这一实现
冒充完整可信 UI 架构。

CEF 默认后台服务/组件下载仍存在；本次观察到 OptimizationHints、ActorSafetyLists、
Widevine 等组件缓存以及后台网络日志。没有 Agent 模型调用不等于没有浏览器后台网络。
生产接入前须审查隐私与组件/安全更新政策，不能以关闭安全更新代替设计。

本次专用数据根 `/private/tmp/trilobite-cef-c0.jo509f` 保留，内有虚构 Cookie 与组件缓存，
未自动删除；测试服务和所有 CEF 实验进程已停止。未操作已安装的 Trilobite 主实例，
未登录任何真实账号，未测试百度/1688、不自动处理验证码。

## 剩余 C0 门槛 / 下次开始位置

1. 用户原生中文输入法候选、组合、提交与剪贴板复制往返验证。
2. 默认 sandbox 有效隔离审计，以及 helper 发行签名/打包可行性验证。
3. 对分离边界做越权反例，并设计/验证未来 Agent IPC 的认证、来源和帧边界。
4. Windows 原生最小宿主、sandbox bootstrap、构建和启动证据（当前代码 macOS-only）。

`feat-browser-cef-feasibility` 仍为 false。C0 通过并获得后续批准后，才进入 C1
地址栏/Agent 工作区、C2 主应用接入分发、C3 网站与双平台验收。
CEF 不等于完整 Chrome，也不保证消除百度/1688 的风控。

## 23:07 标题栏可读性修复（experimental）

- 撤回此前“macOS 合成层忽略 Panel/按钮背景、必须更换宿主”的结论。此前
  验证路径只做 `cargo check` 与 bundler；浏览器可执行文件时间仍为 16:21，
  没有包含晚间源代码修改，不能据此判断平台能力。
- 匹配 SDK 的本地绑定明确说明：控件加入 Window 或主题变化时，CEF 会重置
  View 背景。现改为窗口级 `SetThemeColor`，首次显示前 `ThemeChanged`，并在
  `OnThemeColorsChanged` 重新应用；分隔线在自身主题回调重设背景。
- 保留统一标题栏与原生红黄绿按钮，复用已提交 `assets/icons`，没有生成新图片。
  工具栏暂固定 WK 浅色配色，不是完整明暗自动切换；不修改外站的颜色偏好。
  调整窗口大小时重新计算右侧拖动区域。
- 正确执行 `cargo build --locked --offline --bins` 后打包并启动新程序。
  macOS 暗色环境实机：初始测试页的图标/提示文字清楚；地址栏输入
  `https://example.com/` 并回车、后退/前进的地址同步、刷新、原生 zoom 后宽屏
  工具栏布局均已操作验证。窗口仍打开，测试 profile 为
  `/private/tmp/trilobite-cef-dark-toolbar`；未登录、未访问凭据。
- 7 项无默认 feature 测试与完整 binaries 构建通过；设计检测无发现。
  严格 Clippy 仍被既有 `host.rs:116` 的 `collapsible_if` 阻止，未将其描述为通过。
  Windows、运行中系统主题切换、IME、安全门槛仍未验，不变更任何 `passes`。
