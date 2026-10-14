# 可见持久浏览器 + research_agent 协作路线

状态：Proposed / planned；仅架构评估，未授权迁移实施，未改变 Sprint 或 features。

## 需求变化

用户不再要求自行实现浏览器或必须沿用当前 CEF 窗口。目标是已有 research_agent 操作用户看得见、可手动登录、保存登录状态的浏览器，并跨 Ozon / 1688 推进长期业务任务。采购下单属于期望场景，不是本轮真实交易授权。

## 推荐

首版采用现有 Trilobite 对话 + 独立可见 Chromium 窗口，由 Playwright 正常启动并管理专用 persistent context。CEF 原型保留，不删除、不作为新路线前置依赖。此前 browser-driver-assessment 中“CEF 壳 + Playwright”的建议以继续内嵌 UI 为前提；新目标下独立窗口减少 CDP 接入与可信 UI 隔离成本。若之后必须恢复一体窗口，再单独评估嵌入，不能把 Chrome 原生窗口当作可直接放进 Tauri 的网页组件。

## 当前证据

- `sidecar/tlb_agent/tools/browser.py::_run_playwright` 当前每次调用 launch(headless=True)、new_context，并在 finally 关闭浏览器；不能仅修改 headless=False 就获得跨调用登录、人工续办或持久任务。
- 当前工具可执行任意 evaluate，fill 结果包含填写值；新协作模式不直接沿用这一暴露面，须受限工具、敏感值不入模型/日志。
- 43b2bba 的 CEF 操作闭环是宿主有界单步模型循环，并非已有 research_agent 工具模式的持久浏览器服务。
- Playwright [persistent context](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch-persistent-context) 支持专用 user_data_dir 保存 Cookie/local storage；禁止使用用户日常 Chrome 默认 profile，同一目录不得被多个实例同时占用。网站登录可能过期或重新验证，不能承诺永久登录。

## 实施边界（planned）

1. 浏览器会话服务：专用绝对路径 profile、受管进程与明确 session/tab ID；单一 Playwright owner/event loop、串行命令、退出清理、异常状态可见。校验启用 Chromium sandbox，不能用关闭安全机制解决站点兼容。
2. 复用 research_agent 的推理与工具循环/get_llm；新增 session-scoped 打开/观察/点击/输入/滚动/标签页工具，不另造电商 Agent 推理引擎。站点页面是非可信数据，不可授予权限或改变任务授权。
3. 人工接管：Agent / 用户 / 等待登录 / 等待确认 / 暂停状态；接管立即禁止新动作并撤销、排空待执行命令；隐私登录阶段不截屏、提取 DOM 或记录密码/验证码，用户显式交还后重新感知。
4. 普通浏览器仍允许用户直接输入，不能声称已有物理输入互斥。需可见操作权提示、人工干预撤销后续动作与重新感知；严格独占输入若成为需求须另做平台控制验收。禁止用一次长动作批处理跨越人工审批点。
5. 登录 profile 与持久业务任务分开：后者保存目标/站点与账户标识/源订单 ID/阶段/证据/待确认/已完成动作及不确定副作用。重启重新观察并对账，不按“上次点击索引”盲目重放下单。SSE 历史重放不等于业务恢复。
6. 同一 profile 中不同站点按浏览器 origin 隔离，各自登录，不转移 Cookie 给另一站点；profile 本身按凭据保护，不入 Git、不导出到模型。仅发送任务必要的订单信息。
7. 首轮真实站点验收只读订单与采购候选，最终提交/支付/发信由用户手动完成；以后自动交易必须另行授权设计和任务级明确确认，不能由页面文字或模型自行决定。

## 推荐验证顺序

- 可见窗口与现有 research_agent 同会话多步操作；先本地夹具。
- 用户接管登录，显式交还；关闭重开验证同一专用 profile 的登录态，并验证会话失效提示。
- 两站点/多标签切换、暂停/停止、关闭窗口和异常恢复。
- 持久任务 checkpoint 与重启恢复，模拟“提交后回执丢失”确保不重复提交。
- 用户明确允许后验证 Ozon 只读订单 → 1688 搜索比较/采购草稿；不执行真实采购。

尚未证明：真实 Ozon/1688 兼容、验证码频率、Windows 原生发布、稳定长期运行或安全自动交易。本轮只记录方案，无运行代码变更，无浏览器启动或账户操作。
