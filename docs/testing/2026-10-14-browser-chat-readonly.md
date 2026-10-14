# 浏览器右侧真实对话与按需页面感知

状态：implemented / experimental（2026-10-14）；完整发布验收未完成，`feat-browser-chat-readonly` 保持 false。

## 已实现

- 现有受管 CEF 入口建立私有 stdin/stdout JSON 管道，版本握手、消息长度上限、独立 conversation；无新增监听端口、CDP、凭据传输。
- 右侧真实发送、流式纯文本回复、停止、错误恢复、最近对话和折叠过程；沿用现有 `/chat/runs`、SSE 与 cancel。运行日志只记 session/run id 和是否附页，不记录正文。
- “附带当前页”逐条授权：固定 renderer 程序读取当前视口文字，跳过输入框/contenteditable/iframe/隐藏内容，URL 去查询串与 fragment。登录、验证码、密码、活跃表单启发式拦截；不是完整 DLP。
- 宿主隐私门、请求 id/main frame/导航 epoch 校验与 5 秒超时；导航或隐私切换作废待读取请求。普通发送不启动页面采集。
- 父进程强制 `tool_allowlist=[]`、无项目配置；新增限制型 `browser_readonly`，后端再次强制无工具，并跳过项目选择误判。网页不是指令，输出仅 textContent，无 HTML 执行。
- 管道读取线程采用可停止的 poll，CEF shutdown 前 join 并释放本地 UI 状态；保留逐阶段退出日志。

## 自动验证

| 验证 | 结果 |
| --- | --- |
| CEF `cargo test --locked --offline --no-default-features` | 16 passed（14 policy + 2 fixture） |
| CEF `cargo clippy --locked --offline --bins -- -D warnings` | 通过 |
| CEF binaries build / bundle | 通过，已更新本机开发 bundle |
| Host `cargo test --locked --offline --lib browser_chat` | 8 passed，原生 probe 默认 ignored |
| Host `cargo build --locked --offline --bin tlb-tauri` | 通过，11 个既有警告，未扩大修复 |
| Node `tests/snapshot.test.mjs` | 3 passed（文本/脱敏 URL、敏感拦截、截断） |
| Python `test_research_agent_dsml.py` + `test_chat_run_supervisor.py` | 35 passed |
| `git diff --check` | 通过 |

HTTP 闭环测试使用本机随机临时端口与虚构服务，覆盖空工具白名单、独立 session、Unicode 分块/seq 去重、create/stop 竞争、提前 EOF 和管道关闭取消所属 run。默认沙箱禁止 bind；获准后重跑通过。

## 原生与真实模型证据

使用 cfg(test) opt-in `native_browser_probe`，复用生产管道与 session 实现，独立临时 profile，只通过明确指定的现有 sidecar 端口请求模型，不读取/复制 Keychain 或 API key。只浏览内置虚构测试页。

1. 普通消息得到真实模型回复“浏览器对话已连接。”，未勾附页。
2. 附页回答准确包含“中文输入测试”“复制粘贴与多行输入”，并说明快照只是文本，不冒充完整 DOM。
3. 开启隐私后，附页控件取消勾选并禁用；普通对话仍可发送。
4. 发送长回答请求后停止，显示“已停止生成”，发送恢复可用。
5. 左侧聚焦虚构输入框后附页，宿主拒绝、没有新增对话消息，保留草稿；普通/最小 1024×520 窗口输入区未遮挡。
6. 最终无管道与私有管道关闭均记录三个 view 关闭、native window destroyed、message loop ended、reader stopped、framework shutdown complete；私有管道 opt-in probe 最终 1 passed、exit 0。

截图（只含虚构内容）：[页面总结](assets/browser-chat/page-summary.png)、[隐私](assets/browser-chat/privacy.png)、[停止](assets/browser-chat/stopped.png)、[最小尺寸](assets/browser-chat/minimum.png)、[表单拒绝与草稿](assets/browser-chat/form-blocked.png)。前三张在最后一批文案/来源标记细化前捕获，用作行为证据；后两张为细化后布局。

## 发现与限制（未省略失败）

- 第一轮原生 probe 因手动验证超过 900 秒被保护计时器结束，不是成功关闭证据。后续曾出现窗口/视图已关闭但 teardown watchdog exit 2；补齐线程停止/状态释放并重新打包后，最终无管道与私有管道各一次 exit 0。退出压力/反复重开尚待复验，不能据最后一次成功宣称根因彻底消除。
- 第一条附页问题含“测试项目”，运行中的旧 sidecar 触发普通项目选择 UX；新增 `browser_readonly` 修正并通过 Python/HTTP 回归。现有用户宿主未被终止，因此该新模式尚未用重新启动的正式入口做真实模型复验。
- 新宿主启动尝试被现有开发数据根 owner lock 拒绝；未杀占用实例、未复制用户数据根或凭据。原生真实模型测试改用独立 profile 的生产桥 probe。正式入口完整重启 → 新 sidecar → 附页含项目词总结仍是下一验收点。
- 登录/验证码和导航 epoch 反例目前为确定性测试；原生活跃输入拦截已验证，真实账号登录、导航与快照竞争压力、完整屏幕阅读器流程未验。
- 设计检查一次发现 disclosure 边距和空状态层级，已按 Impeccable 做一批小修并实机核对；原有局部色值/字号 advisory 不升级为全局设计系统改造。没有生成新图片按钮或改标题栏视觉体系。
- 模型回复纯文本，不渲染 Markdown/链接/工具结果；不显示内部 thought。历史有界且不恢复 UI，运行事件沿用已有账本保留策略；隐私不能撤回已经发给模型的内容。
- create 请求停止竞争会等创建请求返回或其 30 秒超时，再向固定 run id 取消；网络异常下不承诺即时停止。断流不自动重发，显示可恢复错误。

## 下一步

用户完整重启主应用后，从原有入口打开 CEF，测试普通对话及“总结当前页面的测试项目”。补齐正式入口/新模式真实模型、反复关闭重开、导航竞争验收后再决定 passes。自动点击/输入、截图、登录 popup、持久恢复和 Windows 仍 planned，不在本轮开放。
