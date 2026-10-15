# 可见协作浏览器：独立 Chrome + CDP

状态：experimental。macOS 本地夹具已验证；真实 Ozon 登录、交易流程和 Windows 尚未验收。

## 已实现

- macOS 的可见浏览器默认由 Trilobite 启动**系统已安装的正式版 Chrome**，每个对话使用独立的持久 Profile，再由原有 Python Playwright 通过该进程的 CDP WebSocket 附着。不是附着用户日常已打开的 Chrome，也不接触其默认 Profile。Windows 暂保持原 Playwright 启动路径。
- 浏览器工具 `visible_browser` 的 `open`、`observe`、点击、填写、JavaScript、导航和多标签等接口不变；`research_agent`、人工接管/交还、H4 未知回执门禁仍沿用现有链路。CDP 导航在响应提交时返回，随后由 `observe` 读取页面，以免站点长时间不触发 DOMContentLoaded 时把已打开的页面误判为失败。
- Profile 位于 Trilobite 数据目录 `visible-browser/cdp-profiles/<对话 ID 哈希>/`。它与用户日常 Chrome、此前的 `chrome-profiles/` 和 `profiles/` 分离，旧登录态**不会自动迁移**。正常关闭先通过 CDP 让 Chrome 自行退出，确保 Cookie 写回；sidecar 退出时也会关闭其启动的浏览器进程。
- 启动使用回环地址和随机非零调试端口，只接受刚启动的 Chrome 在 stderr 报告的匹配 WebSocket 端点；没有远程调试端口固定为 9222，也不会向 Agent 暴露裸 CDP 地址。浏览器后端可由 `TLB_VISIBLE_BROWSER_BACKEND=playwright` 临时回退；该模式仍用 `TLB_VISIBLE_BROWSER_CHANNEL=chrome|bundled`。`TLB_VISIBLE_BROWSER_CHROME_PATH` 可指定正式版 Chrome 可执行文件。切换后应关闭当前浏览器会话并重启 sidecar。

## 验证证据

- macOS 系统 Chrome 155.0.8059.79，Playwright 1.61。`TLB_RUN_VISIBLE_BROWSER_TEST=1 ... pytest sidecar/tests/test_visible_browser.py -q`：**8 passed**。CDP 与旧 Playwright 后端均覆盖：有界面启动、人工接管阻断排队动作、虚构双站手动登录、Agent 操作、JavaScript、多标签、正常关闭重启后两站 Cookie 保留。
- 定向回归 `test_visible_browser.py`、`test_browser_workflow.py`、`test_research_agent_dsml.py`、`test_tool_execution.py`：**47 passed、3 skipped**（默认跳过有头测试）。没有真实账号、下单或付款操作。
- CDP 模式初次实现中，直接断开 Playwright 后立即终止 Chrome 导致测试 Cookie 丢失；改为先发 `Browser.close` 后重测通过。用户自行关闭浏览器时给 Chrome 短暂写回时间。

## 边界与待验证

- CDP 回环端口**没有鉴权**；同机其他进程在会话存续期间理论上可访问，所以仅对独立 Chrome/Profile 开启，不对包含可信 UI 的 CEF 进程开启。远程或共享机器部署前须重新设计该边界。
- CDP 附着并不保证任何网站放行，亦不能承诺 `navigator.webdriver`、指纹或风控结果。此前公开 Ozon 页面只读探针见 [CDP 附着可行性](2026-10-15-ozon-cdp-attach.md)；本次集成测试不等于 Ozon 账号后台通过。
- 下一步在用户授权的测试中，比较同一网络和 URL 下普通 Chrome 与 Trilobite 受管 CDP Chrome 的页面结果，并由用户手动完成登录。若出现挑战页，保留截图与事件号，但不自动尝试绕过站点风控。Windows 需单独验证 Chrome 查找、端口、窗口/退出和 Profile 持久化。
