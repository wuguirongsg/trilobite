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

## 已取得的证据

| 检查 | 结果与边界 |
|---|---|
| 真正的网页显示 | 原生 CEF 窗口显示本地测试页及 `https://example.com/`；非主应用 WebView |
| 手动操作 | ASCII 输入、全选、中文粘贴、两行粘贴、按钮点击改变状态可用；未证明中文 IME 或复制往返 |
| 原生窗口 | 标准标题栏按钮、焦点、缩小窗口后页面重排可用；查看菜单放大和 Cmd+0 复位可用 |
| 持久化 | 同一测试服务端口 52502、同一私有 profile，正常退出/重启后服务读到虚构 Cookie |
| 生命周期 | Cmd+Q 与关闭按钮分别验证正常退出；退出后宿主及其 helpers 无残留 |
| Popup | 测试页打开弹窗被拒绝，记录 `C0 popup denied`，未创建新窗口 |
| Sandbox 配置 | 编译启用 sandbox、`no_sandbox=0`；helper 参数含 seatbelt，未使用 `--no-sandbox`；仍不等于有效隔离审计 |
| 自动检查 | 5 项测试、全部 bins 构建、开发 bundle、严格 Clippy、fmt 与 diff 检查通过 |

复核截图（均为虚构输入，无账号数据）：
[常规窗口](../../experiments/cef-browser/.impeccable/review/desktop.png)、
[缩小窗口](../../experiments/cef-browser/.impeccable/review/compact.png)、
[公共网页](../../experiments/cef-browser/.impeccable/review/public-page.png)。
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
可信本地 UI 与外站上下文隔离尚未实现，不能用“没有 bridge”冒充完整隔离证明。

CEF 默认后台服务/组件下载仍存在；本次观察到 OptimizationHints、ActorSafetyLists、
Widevine 等组件缓存以及后台网络日志。没有 Agent 模型调用不等于没有浏览器后台网络。
生产接入前须审查隐私与组件/安全更新政策，不能以关闭安全更新代替设计。

本次专用数据根 `/private/tmp/trilobite-cef-c0.jo509f` 保留，内有虚构 Cookie 与组件缓存，
未自动删除；测试服务和所有 CEF 实验进程已停止。未操作已安装的 Trilobite 主实例，
未登录任何真实账号，未测试百度/1688、不自动处理验证码。

## 剩余 C0 门槛 / 下次开始位置

1. 用户原生中文输入法候选、组合、提交与剪贴板复制往返验证。
2. 默认 sandbox 有效隔离审计，以及 helper 发行签名/打包可行性验证。
3. 最小可信本地 UI 与外站 renderer/context 分离及越权反例。
4. Windows 原生最小宿主、sandbox bootstrap、构建和启动证据（当前代码 macOS-only）。

`feat-browser-cef-feasibility` 仍为 false。C0 通过并获得后续批准后，才进入 C1
地址栏/左右分区、C2 主应用接入分发、C3 网站与双平台验收。
CEF 不等于完整 Chrome，也不保证消除百度/1688 的风控。
