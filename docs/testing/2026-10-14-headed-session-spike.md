# 有头持久浏览器最小闭环实验

状态：implemented / experimental，仅独立驱动底座；正式入口、research_agent 接入、真实站点和业务恢复未实现，不修改 features passes。

## 范围与运行

脚本：`experiments/cef-browser/scripts/spike-headed-session.py`。复用仓库已采用的 Python Playwright，不增加 CLI/npm 依赖；按 Playwright 技能完成 npx/浏览器前置检查，实机 Chromium 已安装。

```sh
rtk proxy sidecar/.venv/bin/python experiments/cef-browser/scripts/spike-headed-session.py
# 回归：模拟用户点击，不算真实人工验收
rtk proxy sidecar/.venv/bin/python experiments/cef-browser/scripts/spike-headed-session.py --automated
```

浏览器为独立可见 Chromium，不是 CEF。启用 `chromium_sandbox=True`（参数设置通过启动，不等于独立 sandbox 安全审计）；专用 mkdtemp profile，运行物位于忽略的 `output/playwright/`，不复用真实账户目录。两站点仅监听 loopback，以 127.0.0.1 和 localhost 区分 Cookie 域；虚构登录 Cookie 为 HttpOnly、SameSite=Strict、Max-Age=86400。所有页面请求仅允许两个 fixture origin；页面无脚本，POST 需随机 nonce，拒绝不匹配 Host/Origin。测试没有密码或真实交易。

## 已验证

自动化运行退出 0，9 项检查通过：

1. 两站点各自初始未登录，订单站登录后采购站仍未登录。
2. 人工阶段通过 Agent 命令门的读取/刷新均被拒绝，调用计数不增长。
3. 交还后重新读取订单 TEST-001 / 采购候选测试单价。
4. 同一 context 中多标签连续操作。
5. 正常关闭并重开同一 profile，两个站点测试登录 Cookie 均保留。

人工运行：用户初次反馈登录提交持续转圈。原因是同步 Playwright 等待 threading.Event 阻塞事件分发，而 context.route 回调也需要该线程。已改为 `page.wait_for_timeout(250)` 只泵浏览器事件，不读取 DOM/截屏/输入。重新测试，订单站真实人工登录/交还已由日志确认；采购站第一次未收到交还信号，用户再次交还后，日志确认采购站重新感知、多标签操作、两站点关闭重开后登录保留全部通过。人工进程退出 0，`output/playwright/headed-session-manual.json` 标记 real-human，记录完整 9 项检查。新建页面补 bring_to_front，避免站点标签未切前台。

语法 compileall 与 git diff --check 通过；本地虚拟环境未安装 ruff，未宣称 lint 通过。自动化截图已查看，显示虚构订单与登录状态。

## 不能据此推出

- 自动化模拟点击不是人工验收；两者报告文件分别标记 simulated-human / real-human。
- 没有调用真实模型或 research_agent，动作由脚本执行。下一步才是把 session-scoped 工具接入已有 ReAct，并通过工具事件与实际网页结果证明模型执行。
- 实验命令门不是生产级物理输入锁/撤销排空/跨进程 fencing；没有长期业务 checkpoint、进程崩溃恢复和副作用对账。
- 没有测试 Ozon/1688、真实登录有效期、反自动化策略、Windows 或发行包。
- 持久 Cookie 通过不代表采购/支付流程可安全自动化；首版最终交易仍人工。
