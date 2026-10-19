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


## 工具栏样式对齐 WK 工作区（2026-10-12 追加）

用户反馈 C1 工具栏「太丑」，要求对齐 WK 工作区外观。按 `ui/src/App.css` 浅色主题令牌重做原生工具栏：

- 工具栏背景 `--ink-surface` (#ffffff)；底部加 1px 发丝线 `--ink-outline-variant` (#e2e8f0)，
  模拟 WK 的 `border-bottom`。
- 三个图标按钮改为**扁平**（无边框/底色）、统一 30 高、水平居中，符号用 ← → ↻（原为 ◀/▶/⟳）。
- 地址框底色 `--ink-background` (#f8fafc)、保持圆角描边；占位文案改为
  「输入网址，例如 www.1688.com」。
- 地址框右侧新增**「打开」按钮**（提交地址，等价回车）。
- `AddressSync` 不再把 `data:` URL 写进地址栏——本地夹具的 data URL 会显示成一长串乱码，
  现改为留空（与 WK 隐藏其 demo scheme 的做法一致）。
- 工具栏行加内边距（`inside_border_insets` 9/12），控件水平居中。

实机验证：地址栏正常显示 `https://example.org/`；输入 `example.net` 点「打开」成功跳转到
Example Domain 页面、地址栏同步 `https://example.net/`，无弹窗遮挡。
证据 `c1-toolbar-styled.png`（工具栏条带）/ `c1-toolbar-open-button.png`（点打开跳转）。

与 WK 仍有差异（CEF Views 原生控件限制）：地址框内没有地球图标；WK 工具栏还有「测试页」
按钮与「用户操作」状态位，CEF 侧未加。


## Chrome 式统一标题栏（2026-10-12 追加）

用户要求像 Chrome 那样把地址栏与操作按钮放进标题栏。用 CEF Views 的自定义标题栏机制实现：

- `ProbeWindow`（WindowDelegate）新增三个回调：
  - `is_frameless` → 1（去掉系统标题栏）；
  - `with_standard_window_buttons` → 1（**保留 macOS 红黄绿**）；
  - `titlebar_height` → 40（把顶部 40px 交给我们的工具栏）。
- 工具栏行高度改 40、左内边距 78（让开交通灯），于是工具栏与交通灯**同处一行**，
  即 Chrome 的统一标题栏形态。新增常量 `TITLEBAR_HEIGHT`。

实机验证：窗口无独立系统标题栏，红黄绿与 ← → ↻ / 地址框 / 「打开」在同一行
（证据 `c1-titlebar.png` 顶部条带）；本地夹具页在左视图正常渲染
（`c1-titlebar-fixture.png`，说明该改动未破坏内容布局）。

**踩坑与更正（2026-10-16）**：曾尝试用 `--use-mock-keychain` 消除 macOS「Chromium Safe Storage」
钥匙串授权框，一度结论为「`command_line_args_disabled: 1` 让该开关无效；这是新签名 app 首次访问
钥匙串的正常行为」，已回退。**该结论作废**：`command_line_args_disabled` 只挡进程 argv，而 `main()`
又拒绝任何非 `-psn_` 的 argv，所以那次开关从未真正进入 CEF 的命令行——不是无效，是没送到。

真实机制：helper 是 ad-hoc 签名（`codesign -dv`：`Signature=adhoc`、`TeamIdentifier=not set`、
`Internal requirements count=0`），DR 退化成该次构建的 cdhash；每次重建 cdhash 都变，
「始终允许」写进 ACL 的授权对下一个构建不再成立，因此**每次启动都弹**（不是「首次」）。
本机 `security find-identity -v -p codesigning` 为 0 个身份，做不到稳定签名，所以这不是配置问题。
条目名「Chromium Safe Storage」来自未品牌化的 libcef，不随本 bundle 的 DisplayName 变；该条目由
所有未品牌化 Chromium/CEF 二进制共用。弹窗存在期间会挡住网络页面加载（本地 `data:` 夹具不受影响）。

现行做法：在 `ProbeApp::on_before_command_line_processing` 里追加 `use-mock-keychain`
（保持 `command_line_args_disabled: 1` 不放宽），按 CefSettings 文档，钩子里追加的参数仍会被应用。
代价：该 profile 里此前用钥匙串密钥加密的 cookie/登录态将不可解（需重新登录），本地数据也不再受
钥匙串保护。**发行前仍需稳定签名（打包阶段）才是正解**；C0 无人值守跑测试则可接受此折中。


## 真图标 + 可拖拽标题栏（2026-10-12 追加）

用户反馈两点：按钮还是文字符号；且无边框标题栏拖不动窗口。

**真图标**：用 SF Symbols 渲染成 PNG 并嵌入（`tools/gen_icons.swift` 生成
`assets/icons/{back,forward,reload}{,@2x}.png`）。`host.rs` 里 `image_create()` +
`add_png(1x/2x)` 后用 `LabelButton::set_image(NORMAL/HOVERED/PRESSED/DISABLED)` 挂到按钮，
按钮文字置空；此前是 ← → ↻ 文字符号。

**可拖拽窗口**：无边框窗口默认不可拖。用 CEF
`Window::set_draggable_regions([DraggableRegion{bounds, draggable}])` 把标题栏左侧留白
（交通灯一带，`TITLEBAR_GUTTER_LEFT = 100`）与右缘 16px 声明为拖拽区；工具栏左内边距相应改为 100。
（CEF 头文件说明：`SetDraggableRegions` 设置「窗口拦截鼠标事件以支持拖拽」的区域，未限平台。）

实机验证：
- 图标：`c1-toolbar-icons.png`（工具栏条带）——三枚真图标清晰、无底色、大小一致。
- 拖拽：用 `tools/drag_probe.swift` 合成鼠标拖拽，窗口位置由 `0,34 → 201,34`（水平）与
  `0,34 → 0,69`（垂直），确认无边框窗口可被拖动。

仍与真 Chrome 有差异：无标签页条、无站点图标；可拖拽区主要是交通灯右侧的留白
（地址框等交互控件不参与拖动）。
