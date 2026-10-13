# CEF 用户链接转当前页修复（experimental）

## 实现

用户批准修复百度首页链接无反应后，保留“禁止创建 popup”的边界，仅对左侧
外部网页、CEF `user_gesture == 1` 且通过现有导航门的 HTTP(S) 目标，调用
来源 Browser 的主 Frame 加载。回调始终返回 1，仍然取消新窗口创建。

左侧和右侧的生命周期 handler 明确携带不同角色；右侧不允许转接，也不通过
全局 MAIN_BROWSER 路由，防止可信区弹窗请求变成左侧导航入口。自动 popup、
空目标、about/data/file/javascript/chrome 协议以及导航门原本拒绝的地址继续拒绝。
不记录目标 URL（避免日志泄露查询参数）。

## 验证

- `cargo test --locked --offline --no-default-features`：9 项通过，新增两项参数化
  用例覆盖用户手势/视图角色、非法协议、空目标、本地地址及精确测试端口例外。
- `cargo build --locked --offline --bins` 后重新运行 bundler，启动最新 macOS 包；
  使用隔离 profile 根 `/private/tmp/trilobite-cef-link-fix`，未登录真实账号。
- 内置手动测试页：Tab 聚焦 `target="_blank"` 的“测试弹窗限制”，Return 激活；
  地址栏变为 `https://example.com/`，日志出现 `C0 user link routed to current view`。
- 百度首页：键盘聚焦并激活“百度热搜”，左侧实际展示热搜榜，地址栏同步为
  `https://top.baidu.com/board?platform=pc&sa=pcindex_entry`；日志确认同一转接分支。
  右侧固定面板保持不变；点击宿主后退按钮成功返回百度首页。
- 严格 Clippy 仍被已有 `host.rs:116` 的 `collapsible_if` 拦住，未宣称通过。

## 未覆盖

自动弹窗/可信面板拒绝有单测和回调源码证据，未进行原生恶意页面攻击验收。
本次不实现多标签、弹窗登录、`window.opener` 或先打开 about:blank 再写入的流程，
也不保证所有百度控件或其他站点全面兼容。Windows/IME/有效 sandbox 仍待原计划验证。
不变更 `features.json` 的 passes 状态。
