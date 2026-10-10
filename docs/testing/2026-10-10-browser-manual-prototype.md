# 手动浏览器原型验证（experimental）

用户确认：macOS 优先、Trilobite 内置独立窗口；首轮只显示浏览器并手动操作。功能完成状态仅见 `.harness/state/features.json`，本文件是证据与复测说明，不是发布承诺。

## 实现范围

- 主界面左侧地球图标打开/复用独立窗口；左侧 Tauri 原生 child WebView，右侧明确 Agent 尚未接入。
- 手动地址栏、链接、前后退/刷新、内置虚构测试页；关闭先隐藏，重新打开保留当前页面及输入。
- macOS 14+ 专用 WK 持久数据存储，按绝对实例数据根派生 ID；不共享可信 UI 的默认存储。旧 macOS/Windows 明确返回不支持，不提高应用最低系统版本。
- 外站 `browser-page` 无自定义命令入口；插件 capability 从 window 改为精确可信 webview 列表。只允许公共 HTTP/HTTPS 顶层导航及固定测试页；不是完整网络沙箱。
- 不接入 Agent/模型，不自动登录，不实现多标签、登录 popup、下载管理或跨重启页面恢复。文件上传、1688 登录兼容性未验收。

## 自动化证据

- 前端：49 文件 / 382 项通过；包含 5 项浏览器地址规范化、危险输入拒绝、手动命令列表、非桌面状态及布局同步不清除导航错误的测试。
- TypeScript 和生产 UI 构建通过；已有大 chunk、Browserslist、文件查看器构建警告未扩展处理。
- Rust：完整 lib 回归 121 项通过；覆盖 URL、shell nonce、caller、profile、bounds、capability 与固定测试页协议。既有遥测测试需要回环监听，沙箱内权限失败不能当业务失败，已在获批环境重跑。
- UI 检测运行一次，返回 `[]`。这不证明原生安全边界或目标网站兼容性。

复测命令（仓库根；shell 按项目规则加 `rtk proxy`）：

```sh
cargo test -p tlb-tauri --lib --locked --offline --quiet
cargo build -p tlb-tauri --locked --offline
cargo build -p tlb-tauri --example browser_manual_smoke --locked --offline
```

前端目录运行 `npm test -- --silent`、`npx tsc --noEmit`、`npm run build`。

## 原生验证与已修问题

macOS 26.6.2 实机、隔离临时数据根；没有登录用户网站或提交外部表单。

1. 完整宿主已观察到独立窗口、公开网页加载、测试页中文粘贴、多行输入、按钮点击成功、popup 拒绝提示、隐藏重开保留输入。
2. 修复 shell 的自定义协议 opaque origin 比较导致导航误拒绝；保持完整 authority/path 与 generation nonce。
3. 修复新建 WebView 立即调用 `.url()` 的原生崩溃：wry 0.54.4 对未初始化 WK URL 调用 unwrap；子页地址改由加载事件缓存，不同步读新页面 URL。
4. 首次 about:blank 没有可靠 Finished 事件，测试页改为独立固定协议资源，不再把 HTML 写入远程页面文档。
5. 原生布局尺寸/标题栏偏移和缩放需要同一版本窗口证据；修正后使用下述最小宿主复测。
6. 原生测试发现导航错误被布局同步成功清除；分离连接错误与导航错误，并补回归测试。独立界面审阅指出实验状态文字在浅色/Vivid 下对比度不足，已局部改为正文前景令牌，没有修改全局主题。

最终生产 UI 构建后，重启无凭据宿主复测：输入 `http://127.0.0.1` 得到拒绝原因；1240×800 → 903×603 → 1240×800 缩放后提示仍可见，测试页不变，地址栏焦点环清楚。原生截图（2× 像素）保存在 [宽窗口](../../ui/.impeccable/review/browser-desktop.png) 和 [窄窗口](../../ui/.impeccable/review/browser-compact.png)。截图来自隔离 smoke host，不含用户账号；系统共享指示器/指针不属于应用界面资产。

Impeccable 文档复核：No changes；沿用既有 `--ink-*`、系统字体、图标、圆角与焦点状态。全局 DESIGN.md 缺失是既有文档缺口，本次普通扩展不凭空创建新视觉规范。初次界面审阅为 fix，最终限定修复清单 verdict 为 ship、两项 resolved；详见 [审阅说明](../../ui/.impeccable/review/browser-review.md)。此结论不改变功能验收状态。

完整宿主一次重新启动阻塞于既有 Keychain 读取流程；没有批准新的凭据访问，也没有修改凭据边界。为此新增 `src-tauri/examples/browser_manual_smoke.rs`：只注册同一份浏览器模块及静态 UI 协议，不启动 sidecar、模型、Keychain、文件工具或数据迁移。该宿主用于验证浏览器，不替代完整应用回归。

最小宿主需要显式绝对路径，使用新建临时目录，不能指向用户真实数据根：

```sh
TRILOBITE_UI_DIST=/absolute/project/ui/dist TRILOBITE_DATA_DIR=/absolute/test-directory cargo run -p tlb-tauri --example browser_manual_smoke --locked --offline
```

打开宿主的 Open manual browser 按钮。原应用的入口仍是左侧地球图标；使用 no-watch 开发模式时要完整重启开发进程，旧进程不会自动更新模块。

## 待验收

- 原生中文输入法组词/候选框（粘贴不等于 IME 验收）、复制后回粘、最小化/恢复及持续缩放。
- 外站真实自定义命令和插件权限拒绝测试；单测不是原生安全实测。
- WK profile 重启登录态、下载拒绝的平台有效性、目标站弹窗与登录兼容性；首轮不自动使用真实账户。
- 旧 macOS 错误提示和 Windows 真实适配。

B01 未满足全部验收前保持 `passes=false`；B02–B05 仅计划，不默认授权开发。
