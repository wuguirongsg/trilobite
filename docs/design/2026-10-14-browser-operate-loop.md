# 浏览器最小操作闭环：感知元素 → 点击/输入/滚动 → 读取结果

状态：**implemented / experimental**（2026-10-14）。真机与真实模型闭环尚未由用户验收，
`feat-browser-agent-adapter` 与 `feat-browser-control-privacy` 保持 `passes=false`。
需求：REQ-92。承接 `docs/design/2026-10-14-browser-chat-readonly.md`（只读对话 + 按需当前页感知）。

## 1. 方案取舍：为什么是「宿主驱动的有界循环」

| 方案 | 说明 | 取舍 |
| --- | --- | --- |
| A. 给主 ReAct 智能体挂浏览器工具，经 Host 反向调用 CEF | 架构最"通用" | 需要新增 Host↔sidecar 调用路由、AppState 会话→管道注册表、工具注册与提示词；改动面最大，且把网页操作权接进通用 Agent 面 |
| **B. 宿主自有有界循环（本方案）** | 宿主进程串行驱动 `observe → 单步模型决策 → 单一结构化动作 → 回读结果` | 复用现有私有管道与 `/chat/runs`；页面永远拿不到工具；模型只"提议"，宿主与渲染器各自校验。**改动面最小且守住"网页不是授权旁路"** |

选 B。理由：这是"最小操作闭环"，且项目既有边界（`browser_readonly` 强制空工具、网页文本非授权）
要求模型不能通过页面把动作"升级"为工具调用。方案 A 保留为后续增量（届时动作仍须经同一套门禁）。

## 2. 协议（私有父子管道，无新端口）

浏览器 → 宿主（子进程 stdout）：
- 既有：`ready` / `send` / `stop`；新增：`operate`（`{type,text}`，仅目标文本）、`handover`、`resume`。
- 结果：`op_result`（`{id, ok, data}`）——对宿主 `op` 的回执。

宿主 → 浏览器（子进程 stdin）：
- 既有：`connected` / `token` / `done` / `error` / `cancelled` / `disconnected`。
- 新增：`op`（`{id, op:{kind:"observe"|"act", action?}}`）、`step`（操作日志一行）、`control`（`agent|user`）。

渲染器进程消息（固定程序，非任意 JS）：
- `tlb.page.inventory.v1` → `tlb.page.inventory.result.v1`（`assets/inventory.js`）
- `tlb.page.act.v1` → `tlb.page.act.result.v1`（`assets/act.js`，动作经 base64 注入）
- 既有 `tlb.page.snapshot.*` 不变。

## 3. 门禁（三层，逐层收紧）

1. **模型层**：sidecar `browser_operate` 模式强制空工具、跳过项目选择，改用操作员提示词
   （只输出一个 JSON：`{"kind":"act","action":{...}}` 或 `{"kind":"final","answer":"..."}`）。
2. **宿主层**（`src-tauri/src/browser_chat.rs`）：`parse_operator_step` 只认 `act`/`final`，
   `act` 的键必须 ⊆ `{type,ref,text,dy}` 且 `type ∈ {click,type,scroll}`；每个动作执行前重新
   检查 `cancel` 与 `control`。
3. **渲染/浏览器进程层**（CEF crate）：`parse_page_action` 是**权威**动作校验（ref∈1..=80、
   文本非空≤2000、|dy|≤5000 且非 0、未知键即拒）；`act.js` 再次拒绝非 `INPUT/TEXTAREA` 的输入、
   已失联元素、以及没有最近元素清单的情况。

元素清单（`inventory.js`）：≤80 个元素、名称≤120 字、总名长≤12000；跳过 password/隐藏/iframe/
不可见元素；**不回传输入值**；URL 去查询串/fragment/凭据。`validate_inventory` 再校验一遍。
登录/验证码/密码页返回 `blocked:true` → 宿主不接受，提示改用「我来操作」。

## 4. 接管与立即停止

- **我来操作**（`/handover`）：宿主立即置 `control=user` 并取消当前 run；循环在下一次动作前
  （含刚返回的模型决策）终止，不再发出任何页面操作；此后 `op` 一律被拒，直到「交还给 Agent」。
- **交还给 Agent**（`/resume`）：恢复 `control=agent`。
- **立即停止**（`/stop`）：取消当前 run（含操作循环），页面不再被操作，发送恢复可用。
- 因为动作执行以"每个动作前检查一次"为粒度，停止/接管对**当前正在执行的模型调用**是丢弃其
  结果，而不是中断网络请求——这一点在文档与日志里如实标注。

## 5. 明确不做（本切片）

任意 JS、截图、多标签/多 frame、登录 popup、支付/发信类动作的专门拦截、持久恢复、Windows、
把浏览器操作权接入通用 Agent 工具面（方案 A）。自动操作仍受既有导航门约束（仅公网 http/https）。

## 6. 回退

- 行为开关在用户侧：不点「交给 Agent 操作」时，行为与只读版完全一致（`browser_readonly` 路径未改）。
- 代码回退：本切片集中在 `experiments/cef-browser/{assets,src}` 与 `src-tauri/src/browser_chat.rs`
  及 sidecar 两处；未改 features 的 `passes`、未改监督边界。
