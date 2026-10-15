# Ozon 商家首页：手动 Chrome / Playwright Chrome 同机对照

状态：VERIFY，真实公网只读访问；未登录、未操作商家账户、未改浏览器实现。

## 条件与结果

- 同一台 macOS、同一系统安装的 Google Chrome 155.0.8059.79、同一初始地址 `https://seller.ozon.ru/ch/`；两组分别使用全新的临时 Profile，没有复用日常 Chrome 数据。
- Playwright 组：`chromium.launch_persistent_context(..., channel="chrome", headless=False)`。首次导航的 HTTP 状态为 **403**，最终 URL `https://seller.ozon.ru/ch/?__rr=1`，页面标题 `Antibot Challenge Page`，正文仅见 `fab_chlg_20261015075704_01M4Z914WGDTNJRR9P5ZWBYG5G`；页面中读到 `navigator.webdriver === true`。
- 手动组：通过系统 `open -na /Applications/Google Chrome.app` 配合另一个临时 `--user-data-dir` 启动，不连接 Playwright。用户提供截图显示 Ozon Seller 中文公开首页正常渲染，地址栏为 `seller.ozon.ru/ch/?__rr=1&abt_att=1`。本组未以程序读取 HTTP 状态或 `navigator.webdriver`。
- 两组初始地址一致，重定向后的查询参数不同；测试为先后进行而非同时进行。足以支持“仅换正式版 Chrome 或全新 Profile 不能解释差异”，但不足以归因到单一自动化信号。

## 解释边界

本地 Playwright 启动日志证实它使用相同的 `/Applications/Google Chrome.app` 可执行文件，但额外使用远程调试管道、独立 Profile，以及禁用扩展、同步等默认参数。`navigator.webdriver=true` 是已观察到的差异，但 403 出现在首次导航响应，不能仅据此断言 Ozon 的服务器使用了该页面 JavaScript 属性作为唯一判据。页面脚本层覆盖或更改浏览器标志即使改变属性读数，也不等于消除其他启动与请求差异，且 Playwright 官方警告自定义启动参数可能破坏兼容性。

本次创建的两个临时 Profile 与测试截图在确认相关进程退出后已清理。H5 真实站点验收仍为 false。

## 单变量复验：页面可见的 `navigator.webdriver`

- 同一系统 Chrome 155、有头 Playwright、同一初始 URL `https://seller.ozon.ru/ch/`，两组各用全新临时 Profile，串行测试；均只访问公开页面，不登录或执行账户操作。
- 基线组不加脚本：在中性页面与 Ozon 页面读到 `navigator.webdriver=true`；Ozon 导航响应 HTTP **403**，最终 URL 为 `https://seller.ozon.ru/ch/?__rr=1`，标题 `Antibot Challenge Page`。
- 实验组在导航前通过 `BrowserContext.add_init_script` 将 `Navigator.prototype.webdriver` 的 getter 改为返回 `false`：在中性页面与 Ozon 页面均读到 `false`；Ozon 仍为 HTTP **403**、同一最终 URL 与同一标题。
- 结论：页面可见属性覆盖已经生效，但**仅改变该属性不足以使此站点放行**。本实验不能识别 Ozon 使用了哪些其他信号，也不代表其他网络或账户条件下的结果。
- 没有把覆盖写入产品代码。测试进程退出后已清理本轮两个临时 Profile；H5 验收状态不变。
