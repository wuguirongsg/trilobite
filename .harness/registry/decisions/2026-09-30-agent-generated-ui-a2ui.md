# ADR：Agent 实时生成界面采用 A2UI v0.9.1 + 自有 Material 3 目录

日期：2026-09-30。状态：**Accepted / 已规划，未实现**（2026-09-30 用户确认三处关键决策，见文末「用户确认」）。用户要求实现"判断适合用界面表达时自动生成 UI"，使用成熟 A2UI 协议的 JSON 构建界面、基于 Material 3 设计语言，并请 Agent 一并设计交互逻辑与后端。本次只出设计与决策，未改运行代码、Sprint、`features.json`。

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

## 补充（2026-09-30 22:05）：视觉丰富度与交互四层

用户提出两点：① 不引入 `@material/web` 是否会导致样式单调，希望观感匹配内容主题；② L2/L3 交互到底怎么跑。

1. **丰富度不来自 UI 包，来自参数空间**：核查确认 M3 Expressive（I/O 2025）的表达力由 14 个新/更新组件 + 弹簧动效 + 强调排版 + 35 形状库 + 丰富配色 + 7 条表达性战术构成，是同一系统的参数扩展而非新版本；而 web 组件生态滞后（`material-components-web` 已于 2025-01-13 归档、MDC-Android 维护模式且 Compose-first）。故**维持不引入 `@material/web`**，代价（自建组件规格工作量）已写入设计文档 §4.3.4。
2. **新增 surface 级主题包机制**：`createSurface.theme` 只接受白名单枚举 `themeId` + 受限数值参数；10 个语义主题包（neutral / editorial / celebratory / serious / nature / technical / urgent / playful / calm / premium）由内容语义选择，用 `@material/material-color-utilities`（HCT）在**构建期**预生成整套色角色，对比度（正文 ≥4.5:1）不达标则构建失败；作用域仅限 surface 包裹节点，不污染全应用；用户可锁定"统一主题"关闭自适应。表达力合成公式：**主题包（色/形/字/动）× 组件形制 × 布局密度**。
3. **交互明确为四层**：L0 纯展示（零成本）/ L1 本地交互（不联网不进上下文）/ L2 提交型（一次 action → 一次新 run，留可见记录）/ **L3 持续协作型**（同一 surface 跨 run 存活、`sendDataModel`、原地演进、节流合并 + 成本提示 + 调整记录可折叠）。新增 L3 附加不变量：节流 ≥800ms、单会话活跃 L3 surface ≤2、需可见的"已结束/继续调整"状态。
4. **增量由 5 个调整为 7 个**（I4 主题包、I6 L3 独立可验收），决策点 9 项（新增主题自适应默认值与 L3 是否首版实现）。
5. 核查未决项已列入设计文档末尾：`@material/web` 维护状态的官方核实、color-utilities 版本/形态、A2UI `theme` 字段在 v0.9.1 的确切 schema。

## 用户确认（2026-09-30 22:40）

用户就三处关键决策给出结论：

1. **自建组件 + 令牌 + 主题包**，不引入 `@material/web`（决策点 5）。
2. **内容自适应主题默认开启**（决策点 8）：Agent 可在白名单内为该 surface 选 1 个主题包，每 surface 最多 1 个 hero moment；仍保留"锁定统一主题"开关。
3. **L3 持续协作型先不做**（决策点 9）。

已按此登记 `features.json`：6 项 `feat-a2ui-*`（`contract` / `renderer-core` / `action-l2` / `theme-packs` / `expressive-tokens` / `verify`，均 `passes=false`）+ 1 项 `feat-a2ui-l3-continuous`（`status: deferred`）。状态由 Proposed 转为 **Accepted**。

**Sprint 未切换**：当前 Sprint 仍为「伙伴三方对话与三列工作台」且含未完成 P0 项；按「同一时刻只允许一个 Sprint，新建前先归档当前 Sprint」约束，本能力暂不占用 Sprint，待用户选择「立即归档当前 Sprint」或「伙伴收口后排行」。

其余决策点（1 生成方式、2 L2 默认、3 文字摘要、4 组件范围、6 高风险操作、7 总开关默认值）暂按设计文档推荐值执行，I1 开工前可低成本调整。

详见 [设计文档](../../../docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md)。
