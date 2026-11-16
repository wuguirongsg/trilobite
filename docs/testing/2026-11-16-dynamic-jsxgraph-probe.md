# JSXGraph 按需加载：独立可行性探针

- 日期：2026-11-16
- 状态：**浏览器机制探针通过；产品功能尚未实施/验收**。
- 关联：[第二阶段计划](../design/2026-11-16-presentation-runtime-phase2.md)。

## 验证对象

本轮将 JSXGraph 发布包下载至 `/private/tmp/trilobite-presentation-probe-20261116/`，使用现有 Python Playwright 启动临时 HTTP 服务与 Chromium。没有安装项目依赖、修改 package/lock、引入库代码到产品源码，也没有启动真实 Trilobite、模型或麦克风。

Playwright CLI 在本机未就绪，本轮停止其启动尝试并使用 sidecar 虚拟环境已安装的 Python Playwright。网络下载、本地监听和 Chromium 启动在受管环境外执行，自动审批通过；浏览器请求被限制为本次临时 loopback 服务。

## 依赖凭据

- registry 元数据：`https://registry.npmjs.org/jsxgraph/latest`，本轮解析版本 **1.14.3**，随后使用精确版本发布包。
- tarball：`https://registry.npmjs.org/jsxgraph/-/jsxgraph-1.14.3.tgz`。
- 发布包 19,189,528 bytes；下载后校验 registry 提供的 SHA-512 integrity。
- 提取 `distrib/jsxgraphcore.js`（996,214 bytes）、CSS（4,822 bytes）、MIT 许可与 package metadata，未执行安装脚本；此版本声明无运行时 dependencies。
- JS SHA-256：`3b256219e90c83e183f253374ffcecab0cfbb1350a7b4252a69af134a684ee43`。
- CSS SHA-256：`c82ee298a077701100fd99e85374b7e572ebe483fc287fd13cf72a6e5f86d64c`。
- 完整 integrity、其他文件 hash 与临时缓存位置见输出中的 `dependency-receipt.json`。

官方仓库说明可以使用独立浏览器 JS/CSS：[JSXGraph](https://github.com/jsxgraph/jsxgraph)。探针使用的是实际发布内容，非模拟库。

## 实际运行

临时父页面没有库专用代码，只传递通用 `action/args` 并记录回执。子页面为 `sandbox="allow-scripts"`，无 allow-same-origin；通过 MessageChannel 连接，子页面使用 JSXGraph 绘制 `y=a(x-h)²+k`、顶点、参数控件与说明文字。

子页面 CSP 禁止外网连接、对象与表单，脚本仅来自本地探针服务，没有 unsafe-eval；样式允许本地资源和 inline（此探针设置不作为最终产品策略定稿）。

| 检查 | 证据 |
|---|---|
| 初始绘制 | SVG 实际路径 13,546 字符、400 个采样点，f(2)=4 |
| 用户修改 | 使用浏览器 slider 输入 a=-2、h=1，实际曲线路径变化，f(2)=-2、顶点(1,0) |
| 通用消息控制 | set_parameters 设置 a=0.5、h=-1、k=1，f(2)=5.5、顶点(-1,1)，曲线实际可见 |
| 输入校验 | a 为字符串时返回错误，不修改合法状态 |
| 保存与恢复 | JSON checkpoint 写磁盘，关闭 Chromium，再启动新 Chromium 进程，从本地资源/状态重建同一图形与参数 |
| 视图重开 | 保存状态后销毁子 frame 并重开，参数恢复 |
| 布局 | 1200×820 与640×960检查，后者无横向 viewport 溢出；属于桌面窄窗探针 |
| 隔离 | 子页面访问 parent.document 被浏览器拒绝；Chromium 页面不存在 Tauri 对象（不能据此证明原生 IPC 隔离） |
| 日志与网络 | 最终运行 page errors=0、console errors=0、外网请求=0 |

总计七组运行断言通过，另检查两张实际截图。曲线数值、顶点与图形一致。初期 `functiongraph` 用法在该探针环境中出现数值正确、SVG 路径为空；最终改用显式 JS 的 x/y 参数曲线和固定采样后，路径与截图均正确。**没有确认初期问题的完整根因**，不据此断言是库缺陷或单一 CSP 原因；没有放宽 unsafe-eval 来绕过。

## 可检查的本地输出

输出均在 `output/playwright/presentation-runtime-probe/`（忽略的运行产物，不含下载的 JSXGraph 库）：

- `desktop.png`：实际曲线、顶点、控制区。
- `compact.png`：窄窗口图形与控制区上下排列。
- `report.json`：每组断言、实际 SVG 路径、数学值、日志与资源请求。
- `dependency-receipt.json`：依赖版本、integrity、文件 hash。
- `probe.py`：本轮可检查的探针源码；重跑依赖前述临时缓存，非生产 SDK。

最终探针源码 SHA-256：`3ae6e69dae5b037d062d0484d2eef71fa69d289b17c05ea012d3b2cd8fb3ac9c`。运行命令：`rtk proxy sidecar/.venv/bin/python /private/tmp/trilobite-presentation-probe-20261116/probe.py`。服务在退出时关闭，没有保留后台监听。

## 不能由此宣称的能力

- 这是本轮编写的探针 adapter，不是产品内真实语音 Agent 自主检索、选库、生成和验证的闭环。
- 没有实现通用包服务、正式 SDK/schema、可信资源 lease、任意 ESM 构建、并发/幂等/取消、历史迁移或共享资源回收。
- 新 Chromium 进程恢复不等于真实 Trilobite 完整重启恢复；临时 JSON 不等于已有 voice results 数据库集成。
- 没有测试 WKWebView/WebView2 的 Tauri 注入、原生权限、真实音频/插话，也未证明任意第三方库安全。
- 外网请求被路由阻断且最终为零，说明该探针本地资源足够；不等于所有浏览器网络能力/导航/消息攻击面均已覆盖。
- 未验证化学、3D、CAD；正式 P06 要求额外第二库及真实原生端到端证据。

各功能 passes 继续为 false。本轮是计划与可行性证据，版本号不变。
