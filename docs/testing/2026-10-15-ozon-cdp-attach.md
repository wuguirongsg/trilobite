# Ozon 公开页：独立 Chrome + CDP 附着可行性

状态：VERIFY，仅公开网页与临时 Profile；未登录、未操作商家账户、未改产品实现。

## 条件

- macOS 系统正式版 Chrome 155.0.8059.79，**不是由 Playwright 启动**。用全新临时 `--user-data-dir`、`--remote-debugging-address=127.0.0.1`、固定非零 `--remote-debugging-port` 启动可见窗口，初始地址 `https://seller.ozon.ru/ch/`。
- Playwright 1.61 随后通过 `chromium.connect_over_cdp(..., no_defaults=True)` 附着该进程；没有连接日常 Chrome Profile、已有账号或其他应用的调试端口。
- 初始只读 `CDP /json/list` 一度看到 `Antibot Challenge Page`、`/ch/?__rr=1`。随后、在 Playwright 首次附着时，同一标签已自行转为 `Ozon Seller 中国`，URL `/ch/?__rr=1&abt_att=1`，页面读取 `navigator.webdriver=false`。因此不能把短暂挑战页当作最终拒绝，也不能断言是 Playwright 附着让页面放行。

## 附着后的结果

- Playwright 成功取得同一浏览器中的 Ozon `Page`，能读取 URL、标题与 `navigator.webdriver=false`。
- 通过附着的 `Page.goto("https://seller.ozon.ru/")` 发起一次公开根入口导航；`wait_until="domcontentloaded"` 在 30 秒超时，**但标签随后显示正常 Ozon Seller 根页**。再次附着能读取俄文 Seller 标题、页面正文开头及 `navigator.webdriver=false`。不能把该等待超时当作导航失败；需要单独制定 CDP 模式的导航/就绪判定。
- 这证明“独立正式版 Chrome 先启动、Playwright 后附着”在本机可行，且本次公开页最终可读；**不证明**登录态、后续点击、跨站长期会话或 Ozon 商家后台放行。站点结果也可能随网络、地区和风控时机变化。

## 下一步门槛

1. 在现有可见浏览器会话实现中增加可选 CDP 附着后端，保持 `visible_browser` 的单步工具契约、人工接管与 H4 检查点。此项现已作为 macOS 默认路径实现，见 [实现与验证](2026-10-15-visible-browser-cdp.md)；真实 Ozon 登录与后台仍待用户验收。
2. 由 Trilobite 管理**专用持久 Profile 与浏览器进程**，调试端口仅绑定 loopback，防止附着到日常 Chrome 或暴露 Cookie/页面控制权；结束时只关闭自己启动的进程。
3. 用虚构站点验证导航等待、点击/输入、弹窗、多标签、重启登录保持、人工交还；再由用户在真实站点手动登录并做受控只读验收。H5 继续 `passes=false`。

本轮两个临时 Chrome 进程均已退出，其精确临时 Profile 目录已清理。另一个 `--remote-debugging-port=0` 预试验只短暂观察到挑战页，未等待最终状态，不作为固定端口对照结论。
