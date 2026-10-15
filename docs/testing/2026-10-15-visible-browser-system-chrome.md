# 可见浏览器：系统 Chrome 试用

状态：experimental。仅验证浏览器启动与受管协作回归；Ozon 真实站点兼容性未验收。

> 后续已切换为“独立 Chrome 进程 + CDP 附着”作为 macOS 默认路径。本页记录之前的 Playwright 直接启动试验；当前配置见 [CDP 实现与验证](2026-10-15-visible-browser-cdp.md)。

## 改动

- macOS 上可见 Playwright 浏览器默认使用 `channel="chrome"`，即系统已安装的正式版 Google Chrome；Windows 暂沿用 Playwright 自带浏览器，待独立验证。
- 继续使用 Trilobite 数据目录中的对话专属持久 Profile。系统 Chrome 使用 `visible-browser/chrome-profiles/`，与日常 Chrome Profile 及之前 Chrome for Testing 使用的 `visible-browser/profiles/` 都分开。既有测试版登录态不会自动迁入。
- 不运行 `playwright install chrome`，不下载、安装、覆盖或修改系统 Chrome。
- 临时对照可在启动 sidecar 前设置 `TLB_VISIBLE_BROWSER_CHANNEL=bundled`；也可显式设置为 `chrome`。切换后必须关闭旧浏览器会话并重启 sidecar。

## 验证

- 本机 `/Applications/Google Chrome.app`：155.0.8059.79。
- `sidecar/tests/test_visible_browser.py` 与 `sidecar/tests/test_browser_workflow.py` 以 `TLB_RUN_VISIBLE_BROWSER_TEST=1` 运行：12 passed。覆盖有头启动、人工接管、虚构双站登录态、关闭重开，以及 H4 未知回执不重复提交。
- 初次在执行沙箱内运行时，本地 fixture 端口绑定被拒；放开本地端口和桌面窗口权限后同一测试通过。

## 待用户实测

重启 Trilobite/sidecar，在主聊天打开“可见浏览器”，访问 Ozon 商家站点并记录完整 URL、页面结果与是否出现站点挑战页。此轮采用新的专用 Profile，首次访问需重新手动登录。此前一次性临时试验中，Playwright 驱动系统 Chrome 155 访问 `seller.ozon.ru/ch/` 返回 HTTP 403 `Antibot Challenge Page`；因此本改动不宣称修复 Ozon 风控。若仍被拒，保留错误截图/事件号，后续再比较同 URL 的普通手动 Chrome、CEF 与受管 Chrome 路径。
