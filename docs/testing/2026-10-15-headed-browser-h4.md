# 可见浏览器 H4 检查点与恢复验证

状态：implemented / experimental。真模型、原生主聊天与真实电商站点未验收；`feat-headed-browser-workflow-resume` 仍 `passes=false`。

## 实现范围

- `browser_workflow` 在浏览器模式下与 `visible_browser` 一起绑定到同一对话，不扩展普通对话的工具面。
- `workflows.db` 位于应用数据根 `visible-browser/`，与 Chromium profile 分开。检查点保存目标、阶段、证据摘要、下一步和修订版本，旧修订写入被拒绝。
- `reserve_external` 只登记结果未知的外部动作，不执行网页操作；同一动作标识不能重复登记。待核对期间 Agent 的点击、填写和页面脚本被拒绝；关闭/重开、人工交还或导航后必须先重新观察。`resolve_external` 要求新的页面观察和证据，保留最近动作结果供跨轮恢复。
- 浏览器工具卡片显示简短 `purpose`；旧记录缺少该参数时按动作/网址或元素目标生成备用描述，不把填写值、脚本正文或 URL 查询参数放进折叠标题。

## 验证

- sidecar 定向回归：`51 passed, 2 skipped`（默认跳过有头用例）。
- 真实有头 Chromium + 两类本地虚构夹具：`40 passed`。其中 H4 夹具模拟人工提交一次后丢失回执、关闭并新建浏览器管理器、重新观察回执；待核对期间 Agent 点击/脚本被拒，提交计数仍为 1，同一动作标识不能再次登记。
- 前端 `MessageBubble` 与 `chatRunClient`：`56 passed`；TypeScript 和生产构建通过。构建保留既有动态导入与大包告警。
- Impeccable 的 UI 机械检查无发现。未做本轮真实 Tauri 聊天窗口视觉/交互验收。

## 尚未达到的保证

首版允许任意 `page.evaluate`，浏览器动作无法可靠识别所有真实网站提交；即便核对完成，也不能阻止模型用新标识或任意脚本重新触发同一业务动作。因此夹具的“不自动重试”证据**不等于真实交易恰好一次**。真实采购、付款、消息和删除仍由用户手动执行。H4 通过前还需原生真实模型的跨轮/重启场景与不可逆动作授权、对账专项验证；H5 的 Ozon/1688 和 Windows 验证未开始。
