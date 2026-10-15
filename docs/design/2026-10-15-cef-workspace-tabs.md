# CEF 工作区多标签设计（2026-10-15）

关联需求：REQ-CEF-TABS。范围：`experiments/cef-browser/`（探针）+ 侧车一个工具 + 宿主 `/browser/op`。

## 1. 目标

跨站流程（Ozon 卖家后台 → 1688 采购 → 妙手 ERP 关联订单/物流）需要三个后台各自保持登录态并来回切换。
现状内容区只有一个标签，换站等于覆盖当前页——登录态要重来，Agent 也无法「从 A 页读、往 B 页写」。

目标：同一窗口内的内容区从「单页」变成「标签栈」，Agent 与用户都能开 / 切 / 关。

## 2. 现状（代码证据）

- `host.rs`：`MAIN_BROWSER: RefCell<Option<Browser>>` 是单点句柄（`main_browser()`）；`ProbeLife::on_after_created` 只在 slot 为空时写入，即「第一个内容浏览器」。
- 窗口布局：`root(vertical) = [toolbar 56] [hairline 1] [content(horizontal) = browser_view(flex) + trusted_pane(360)]`。
- 工具条：`assets/toolbar.html`（CSP `script-src 'none'`、`form-action https://trilobite-chrome.invalid`）。四个意图经 `lib.rs::toolbar_command()` 解析，严格校验：源必须等于工具条本文档、主框架、GET、有手势、无跳转；反例（`evil.invalid`、带端口、http、多余参数、`#x`）都有测试。
- 弹窗：`on_before_popup` 通过 `popup_link_allowed` 后把目标加载进 **opener 自己的主框架**（等于替换当前页），否则取消；无论哪种都取消原生弹窗。
- 关闭：`can_close` 遍历 `BROWSERS` 等全部浏览器退出；`on_before_close` 清 `MAIN_BROWSER` / `TOOLBAR_BROWSER`，全空则关窗。
- 动作漏斗：`chat.rs::page_op`（接管拒 → 隐私拒读 → 取 frame → observe/read/eval 走渲染器消息，act 走原生注入）；`page_result` 里有一条「必须等于 main_browser」的身份校验。

## 3. 方案取舍

### 3.1 标签怎么叠

- **A（选）** 内容区新增一个 fill-layout 的 stack 面板，所有标签的 `BrowserView` 都是它的子视图，切换只切**可见性**。
  理由：Chromium 自身对后台标签就是可见性切换；不销毁视图，会话 / 滚动位置 / 登录态都留着。
- **B（否决）** 切换时把 `BrowserView` 从父视图移除再重新添加。风险：视图脱离层级后行为未定义，回切容易踩坑。

### 3.2 标签条放哪

- **A（否决）** 原生 CEF Views 按钮条：安全性最好（完全不新增 Web 通道），但要另写一套按钮 / 布局 / 刷新代码，观感也差。
- **B（选）** 工具条 HTML 里加第二行：复用已有的、带测试的严格意图白名单，新增 `/tab/new`、`/tab/activate/<id>`、`/tab/close/<id>`，**不新增任何通道**。
- **C（否决）** 放右栏 pane：pane 的 `chat_command` 通道更宽，且要靠 handover 例外才能用，语义会乱。

代价：工具条行高度 56 → 92px（原生标题栏仍是 56，拖拽区与交通灯位置不变）。

### 3.3 动作作用于哪个标签

选：**所有页面动作只作用于当前激活标签**。要操作别的页先 `tabs activate`。

理由：一只手模型，可预测；也避免「在不可见页面上点击」这类看不见的副作用。

## 4. 数据模型与协议

- 宿主侧：`TABS: Vec<TabEntry { id, browser, view, url, title }>` + `ACTIVE_TAB: i32`；
  `active_browser()` 取代 `main_browser()`；`is_tab_browser(id)` 取代「必须等于 main_browser」的身份校验。
- 标签 id 用 CEF 自己的 `Browser::identifier()`（稳定整数），不另发号。
- op：新增 `{"kind":"tabs","action":{"type":"list|open|activate|close", ...}}`；`observe` 回包附带标签清单（数量与标题长度有界）。
- 工具条意图：路径段 + 纯数字 id，不接受查询参数（与既有 `/open?url=` 风格并存，但新意图更严）。
- 门禁：**接管与隐私保持全局**。隐私下 `tabs` 与 observe/read/eval 同门被拒；用户手动切标签走工具条通道，不受影响。

## 5. 未覆盖与风险

- **隐藏 BrowserView 的真实行为未经验证**：可能掉帧 / 回切不重绘 / 尺寸不更新。本轮只用一次真机运行判定；若失败，退回方案 B，或「只保留激活标签、其余按需重建」（代价是丢状态）。
- **不可逆动作仍无机制闸**：用户已定 1688 的边界是「Agent 备到提交前、付款由人按」。这是**策略**而非**机制**——当前系统不会阻止 Agent 点到「提交订单」。已记入开发日志，另立需求跟踪。
- `select`（下拉选择）与文件上传动作仍缺，ERP 填物流单会撞上；已另立需求登记。
- 未做（明确排除）：标签拖拽排序、恢复上次会话、站点图标、标签内前进后退历史隔离（后退是浏览器级的）。

## 6. 回退

改动集中在 `experiments/cef-browser/` + 侧车一个工具 + 宿主一个白名单条目；单次 commit 可整体回退。
