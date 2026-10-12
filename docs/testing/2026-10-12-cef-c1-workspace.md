# CEF C1 手动工作区（experimental）

状态：**已实现并可手动浏览**，2026-10-12。需求 REQ-84。这不是完整 C1 验收：中文 IME、
有效 sandbox、Windows 最小宿主仍待验；功能完成状态以 `.harness/state/features.json` 为准。

## 本次增量

在 C0 隔离宿主上加了第一条真实工具栏，使 CEF 具备手动浏览能力：

- `host.rs` 的窗口根由水平布局改为「上工具栏 + 下内容」垂直布局；内容行仍是
  「左真实网页 + 右 300px 固定本地可信面板」。
- 工具栏：后退 ◀ / 前进 ▶ / 刷新 ⟳ 三个 `label_button_create` 按钮 + 一个
  `textfield_create` 地址输入框。
- 地址同步：主浏览器 Client 增加 `DisplayHandler::on_address_change`，把已提交的
  主框架 URL 写回地址框（`set_text`）。
- 提交路径：`TextfieldDelegate::on_key_event` 捕获 Return（`windows_key_code == 13`
  且为 RAWKEYDOWN/KEYDOWN），经 `lib::address_to_url` 规范化后
  `browser.main_frame().load_url(...)`；不绕开既有 `navigation_allowed` 顶层导航闸门。
- 主浏览器句柄在 `LifeSpanHandler::on_after_created` 捕获首个创建的浏览器
  （主页面先于可信面板创建）。

## 自动化证据

- `cargo build --locked --bins` 通过。
- `cargo test --locked --no-default-features`：lib 5 项 + fixture 2 项通过；新增
  `address_is_normalized_but_is_not_the_gate`（空输入返回 None、已带 scheme 的输入原样
  透传，明确「规范化 ≠ 安全闸门」）。

## 原生验证（macOS 实机，隔离数据根）

1. 工具栏渲染：窗口顶部出现 ◀ ▶ ⟳ 与地址框，标题栏为 macOS 原生红黄绿按钮。
2. 地址同步：以 `TLB_CEF_URL=https://www.baidu.com/` 启动，地址框显示
   `https://www.baidu.com/`，左侧渲染真实百度页面（证据 `c1-toolbar-baidu.png`）。
3. 手动导航：点击地址框 → 全选 → 输入 `example.org` → 回车，左侧渲染真实
   "Example Domain" 页面，地址框同步为 `https://example.org/`
   （证据 `c1-address-navigation.png`）。

## 期间修正的问题

- `Textfield::set_font_list` 触发 CEF 断言崩溃（`EXC_BREAKPOINT`），已移除该装饰性调用。
- 当前 CEF 的 `on_after_user_action` 在**每次文本编辑**都触发（不是「回车/失焦」），
  会造成边输入边导航；已改为只用 `on_key_event` 捕获 Return。
- `on_window_created` 里取不到主浏览器句柄（`BrowserView::browser()` 返回 None），
  地址栏提交无效；改为在 `on_after_created` 捕获首个浏览器。
- `Textfield::text()` 返回 `CefStringUserfree`，需经 `CefString::from(&..)` 再转字符串。

## 未完成 / 阻断

- 中文 IME 组词/候选未验（本机未做输入法测试）。粘贴中文不算 IME 证据。
- 有效 sandbox 未证；实机日志仍有 `process_requirement.cc` 签名校验告警 `Code=-67030`。
- **新发现**：macOS 上 CEF/Chromium 会弹「Chromium Safe Storage」钥匙串授权框
  （用于 cookie 加密），弹窗存在时会阻塞导航。C2 需要决定用 mock keychain 还是接受
  一次授权，避免无人在场时卡住。
- Windows 最小宿主未做。
- 尚未把主应用左侧图标切到该宿主（C2）；WK 入口未改。

## 边界

未接入 Agent/sidecar/凭据；未改聊天与 Python 层；未打开 CDP/IPC；未使用真实账号。
