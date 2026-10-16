# CEF 全宽页面与下拉控制面板（experimental）

> 后续修复：原生 Overlay 在实机导致整窗无法点击，现已改用系统原生菜单，见 [点击故障回归](2026-10-16-cef-native-menu-input.md)。以下为此前浮层实现的历史验证，CDP 点击不能证明 OS 鼠标命中正常。

## 用户授权与实现

用户要求移除右侧浏览器助手对话栏，由主 Agent 对话驱动浏览器；改为地址栏右侧状态按钮/下拉面板，去掉独立打开按钮和地址栏前的手动浏览标签，并支持标题栏空白拖动。

Implemented：

- 页面使用全部内容宽度；原固定可信文档改成 340×360 原生 Overlay，右对齐导航下方，默认隐藏，不创建网页 iframe。
- 独立无 Cookie、无网络、无页面脚本的控制页保留隐私、接管/交还、停止与关闭；不再显示消息列表、附页或输入框。旧私有聊天协议实现保留以避免一次性删除依赖，但不提供浏览器内对话入口。
- 工具栏按钮从宿主状态投影未连接/手动/Agent 操作/用户接管/隐私及菜单展开态。接管与停止沿用主 Agent `/browser/op` 的真实拒绝门，并中止后续节奏输入；交还才恢复。
- 地址框内的转到箭头只在非空且改动后的 URL 上显示；Enter 可提交，Escape 恢复当前地址。删除常驻打开按钮与重复手动标签。
- CSS 标记顶行 drag、标签与新建按钮 no-drag；仅接收已知固定 toolbar 主帧的 CEF DragHandler 回调，并把区域裁到顶部 40px，映射到原生 Window。
- 菜单可用按钮/关闭按钮/Escape 收起，网页获得焦点时收起。
- Escape 不是 Chromium 激活手势，因此仅“关闭本地菜单”允许无 activation；隐私、接管、交还、停止等仍要求固定来源/主帧/用户手势/无重定向/精确 GET 路由。关闭不更改权限或网页状态。

## 验证与限制

Rust 50 项与 Node toolbar/snapshot 8 项通过；严格 Clippy、全 bins 构建及 bundle 通过。原生独立 Profile + loopback 虚构页面验证了全宽、真实输入显隐转到按钮、导航、状态切换、隐私/接管/停止拒绝主 Agent 请求及交还后可重新观察；没有真实账号/交易/模型请求。

系统拖窗自动化工具在隔离副本上超时，未把 CSS/DragHandler 接入等同“实际 OS 鼠标拖动已验”；须保留人工拖动确认。副本是独立 bundle ID、临时 Profile，没有操作用户现有浏览器。重复 observer/开发签名相关日志未在本轮解决。

隐藏 Overlay 的退出路径已验证：先结束其 Browser、销毁 Overlay，并在 shell 浏览器关闭后重新完成主窗口关闭；最终所有 Browser 回调完成、native window destroyed、框架 shutdown，进程 exit 0。

最终原生控制回归完整通过，包括 Escape 关闭菜单及 `C0 titlebar drag regions applied: 4/12`，确认动态区域已通过原生回调应用到窗口。系统鼠标真实移动仍按前述工具限制单独待人工确认。日志临时目录：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-tab-ui-yyfbeqlq/`。

截图：[工具栏](../../experiments/cef-browser/.impeccable/review/controls-toolbar.png)、[控制面板](../../experiments/cef-browser/.impeccable/review/controls-dropdown.png)。机械设计扫描只余原有字号 advisory；禁用按钮改用可读的既有 muted 色。


多标签确认回归亦通过：新建与地址栏跳转、切回后输入保留、关闭后台/初始活动标签、1024px 工具栏视口及最后标签 exit 0。日志：`/var/folders/9n/nrpr7x2d77n28d5zyrsgwhm40000gn/T/tlb-cef-tab-ui-6jj7aky7/`。本轮仅提交对应 CEF 改动，另一个工作流正在修改的 `docs/testing/2026-10-12-cef-c1-workspace.md` 保持原状。
