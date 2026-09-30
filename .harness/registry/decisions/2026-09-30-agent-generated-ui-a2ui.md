# ADR：Agent 实时生成界面采用 A2UI v0.9.1 + 自有 Material 3 目录

日期：2026-09-30。状态：**Proposed / 设计完成，未实现**。用户要求实现"判断适合用界面表达时自动生成 UI"，使用成熟 A2UI 协议的 JSON 构建界面、基于 Material 3 设计语言，并请 Agent 一并设计交互逻辑与后端。本次只出设计与决策，未改运行代码、Sprint、`features.json`。

## 决定

1. **协议**：采用 A2UI **v0.9.1**（current production）四个 server→client 消息（`createSurface` / `updateComponents` / `updateDataModel` / `deleteSurface`）+ client→server `action`。不采用仍在 RC 的 v1.0（`actionResponse` 等未定稿）；版本收敛在单一 adapter 层，便于后续升级。
2. **生成侧**：主 ReAct 循环内新增工具 `render_ui(surface_id, messages, summary)`，参数即 A2UI envelope 数组，同 id 重发为增量更新；正文 ```a2ui fenced 块作为兜底解析路径。两次 schema 校验（envelope + catalog）放 sidecar（Python 智能层），失败按 A2UI 标准 `VALIDATION_FAILED` 回灌模型自纠一次，再失败降级文本且不产生用户可见错误。
3. **渲染侧**：前端自有 React 渲染器 + 自有 catalog `https://trilobite.app/catalogs/m3/v1`，**不引入 `@material/web`**（Lit 运行时 + 第二套样式体系与现有 Tailwind/`--ink-*` 冲突）。新增 `StreamBlock` 类型 `ui_surface` 内联渲染，未知组件渲染降级卡片。
4. **设计语言**：复用已存在的 `--ink-*` M3 色角色令牌（四套主题自动跟随），补齐 typography / shape / elevation / motion / state-layer 令牌（以 `--md-sys-*` 映射）；`createSurface.theme` 只开放少量可覆盖项并由 host 钳制，surface 不能推翻应用主题。
5. **交互**：分 L0 纯展示 / L1 本地交互 / L2 提交型 action。L2 必须先在对话留下**用户可见操作回执**再触发新 run；action 绑定 `surfaceId + revision`（过期拒绝）、带 `idempotencyKey`（幂等）、权限等同用户输入（高风险动作仍走现有审批门控）、dataModel 不跨会话回传。
6. **接线方式**：L2 action 作为结构化字段随下一次 `/chat` 发送（扩展 `ChatRequest`），复用现有准入、幂等、授权队列与事件账本；不新建 `/ui/action` 端点。
7. **持久化**：增量 `ui_surface` 事件流 + run 收口时的压缩快照 `ui_surface_snapshot`（对齐既有 plan snapshot 模式），支撑重连/重开/重启重建。
8. **上下文**：surface 只以有界语义摘要进入跨回合上下文，不回传原始 JSON。
9. **开关**：设置项「界面生成」默认关闭，会话级可覆盖；关闭时工具不暴露、fenced 块降级为普通代码块。

## 取舍与理由

- **工具 vs 让模型自由产出 JSON**：工具复用现有 `tool_start/tool_end` → 结构化块 → 渲染链路，且必须过 host 校验，模型无法把非法 JSON 推进 UI；自由产出则需要新通道且不可拦。
- **A2UI vs 继续扩 Markdown（EdAgentOS/AMNW 路线）**：Markdown 承载表单与状态需不断扩语法、错误恢复自定义；A2UI 扁平 JSON + 邻接表更适合 LLM 增量生成，且有官方 schema 与多端 renderer 生态。AMNW 的边界判断（不发 HTML/JS、只发语义节点、surfaceId 稳定、revision 单调、action 带幂等键）被继承。
- **自建组件 vs `@material/web`**：M3 保真度靠令牌与规格对齐；引入 Lit 包带来运行时、样式体系冲突与体积成本，收益仅外观。
- **快照 vs 纯增量回放**：增量事件可能数十条，长期回放会撑大账本；收口一条压缩快照与现有 plan 快照同构。
- **复用 `/chat` vs 新端点**：新端点会重复准入、幂等与授权逻辑，违背 KISS。

## 未决/待用户确认

生成方式（工具优先）、L2 默认是否允许触发新 run、是否强制附文字摘要、首批组件范围、是否引入 `@material/web`、surface 内表单能否提交高风险操作、总开关默认值——7 项见设计文档 §9。

## 边界

- 不改监督器、凭据、generation 指针、评测基线、回退实现与不可逆授权边界；UI 不是新的授权旁路。
- 校验依赖（`jsonschema` / pydantic v2）实现前需核实，本文不假设已存在。
- 当前 Sprint（伙伴三方对话与三列工作台）与 `features.json` 不变；本能力待 PLAN 后拆增量。

详见 [设计文档](../../../docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md)。
