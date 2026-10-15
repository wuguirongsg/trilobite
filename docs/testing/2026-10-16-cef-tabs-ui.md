# CEF 标签栏与单标签关闭修复（experimental）

## 用户反馈与根因

新建标签后顶部只有加号，旧页面无法切回。`toolbar_sync_script()` 原先通过单行 Rust format! 拼接 JavaScript，遗漏最外层闭合括号，整段脚本无法解析。宿主里的标签可登记/切换，不代表工具栏已显示标签；上一轮测试未覆盖这条可见渲染链。

关闭任意标签时，Alloy 默认 DoClose 向顶层窗口派发关闭事件，导致全部标签退出。窗口 delegate 还持有初始 BrowserView 引用，阻碍单独销毁初始标签。

## Implemented

- 同步代码提取为独立 `assets/toolbar-sync.js` 函数；Rust 只传 base64 编码的数据。标题仍用 textContent 渲染，保留 no-script/no-network CSP 和固定表单命令校验。
- 顶部 40px 标签/原生窗口控制区，下方 52px 导航与地址栏；总高度 92px。标签有独立关闭按钮、激活态、长标题省略和选中标签滚动可见。
- 多标签 Alloy DoClose 在下一 UI task 中只移除待关闭的 BrowserView；关闭后台标签保持当前页，关闭当前标签选择相邻页，最后一个标签沿用整个窗口正常退出路径。
- 窗口创建时将 BrowserView 所有权交给视图树，不额外保留初始视图。移除视图前释放 registry 的 RefCell 借用，避免 CEF 回调重入。

## 验证

- Rust：`cargo test --locked --offline --no-default-features` 49 passed（含 Node 检查真实 Rust 生成脚本语法）。
- Node toolbar/snapshot 定向回归 6 passed；新加三项检查实际同步函数的标签渲染、切换/删除、非可信标题按文本处理和编辑中地址保留。
- `cargo clippy --locked --offline --bins -- -D warnings` 通过。
- 全 bins build / bundle 通过，已更新开发包。
- 额外运行 operator.test.mjs：既有 inventory 精确比对仍缺 rect 字段，组合 9 passed / 1 failed；本轮未改 inventory/act/operator 测试文件。

原生脚本 `experiments/cef-browser/scripts/probe-tab-ui.py` 使用独立临时 Profile、loopback 虚构 A/B 页面，真实鼠标点击工具栏；不访问用户站点或凭据。通过 Playwright 连接既有 CEF CDP 后，使用 Input.dispatchMouseEvent，以免宿主取消表单导航后 Playwright locator 一直等待。

首轮完整原生验证通过：新建标签可见；地址栏导航 B；切回 A 后原输入保留；关闭后台 B 保持 A；关闭初始活动 A 后选中剩余标签；关闭最后标签进程 exit 0。工具栏截图已检查，标签在顶行，地址栏在下行。

开发签名/重复 observer 日志仍存在，不宣称所有 CEF 功能或原生站点验收通过；features 状态不变。

最终确认回归再次通过：真实点击新建/导航/切回/关闭，旧页输入保留，后台与初始活动标签可单独关闭，末标签 exit 0；1024px 工具栏 viewport 下顶部两行和打开按钮无越界。CEF Alloy 不支持 Browser.getWindowForTarget，因此 1024px 检查使用 Emulation 设备指标，仅证明工具栏 CSS，不冒充原生窗口尺寸验证。

截图：[默认宽度](../../experiments/cef-browser/.impeccable/review/tabs-toolbar-desktop.png)、[1024px](../../experiments/cef-browser/.impeccable/review/tabs-toolbar-1024.png)。最终日志临时目录：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-tab-ui-zu26akub/`。

机械设计检查只有既有 13px 字号与标签顶部圆角两项 advisory；顶部圆角已回归现有 8px。独立设计 sidecar/旧 surface 元数据存在历史漂移，本轮未扩展迁移；可后续用 document 同步。
