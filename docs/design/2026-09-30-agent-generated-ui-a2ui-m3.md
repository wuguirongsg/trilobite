# Agent 实时生成界面：A2UI 协议 + Material 3 设计语言

日期：2026-09-30。状态：**Proposed / 设计完成，未实现**。本文只做协议选型与交互/后端设计，不改变当前 Sprint、`features.json` 或任何运行代码。

需求来源：用户要求「在判断适合用界面表达时，Agent 自动生成 UI」，用成熟 A2UI 协议的 JSON 直接构建界面，设计语言基于 [m3.material.io](https://m3.material.io/)，并明确说「交互逻辑和后端程序怎么设计还没想好，请一起考虑」。参考实现：用户另一个项目 `/Users/wuguirong/sourceCode/EdAgentOS`（AMNW：Markdown → 编译渲染）。

## 0. 结论速览

| 议题 | 决定（推荐） |
|---|---|
| 协议 | **A2UI v0.9.1**（current production），不采用仍在 RC 的 v1.0 |
| 生成方式 | 主 ReAct 循环内的**工具 `render_ui`** 为主，正文 fenced 代码块兜底 |
| 校验 | sidecar 侧按 envelope + catalog 两道 schema 校验；失败按 A2UI 标准 `VALIDATION_FAILED` 回给模型自纠一次，再失败降级文本 |
| 渲染 | 前端自有 React 渲染器 + 自有 catalog `https://trilobite.app/catalogs/m3/v1`，**不引入 `@material/web`** |
| 设计语言 | 复用现有 `--ink-*` M3 色角色令牌，补齐 typography / shape / elevation / motion / state-layer 令牌 |
| 交互 | 分 L0 纯展示 / L1 本地交互 / L2 提交型 action；L2 生成可见操作回执并触发新 run |
| 一致性 | action 绑定 `surfaceId + revision`，过期拒绝；幂等键去重；数据模型不跨会话回传 |
| 上下文 | surface 只以**有界语义摘要**进入跨回合上下文，不塞原始 JSON |
| 回放 | 增量事件流 + run 收口时一条压缩快照（对齐现有 plan snapshot 模式） |
| 降级 | 任何时刻关闭能力或校验失败，回复本身仍完整可读（文本摘要强制存在） |

## 1. 现状证据（为什么现在做、能复用什么）

1. **已有"结构化块"先例**：`ui/src/components/agent/streamBlocks.ts` 的 `StreamBlock` 已是联合类型，`plan` / `analysis_outline` / `analysis` 三种块均由 `tool_end` 结果解析后追加（`chatRunClient.ts:386/404`），并有 `shouldRenderToolBlock` 抑制重复渲染。UI 生成块可直接成为第四种块类型，不需要新架构。
2. **已有事件账本与重连重放**：run 事件进 `runs.db`，前端按 `lastSeq` 增量续传、按快照恢复，使得 surface 可跨重连/重启重建。
3. **已有 M3 语义色令牌**：`ui/src/App.css:554-700` 的 `--ink-primary / --ink-on-primary / --ink-primary-container / --ink-surface-container-* / --ink-on-surface-variant / --ink-outline-variant / --ink-error` 命名与 M3 color roles 一一对应，且已有 4 套主题（默认、dark、vivid、glass）。**M3 的色角色层事实上已经存在**，缺的是 typography / shape / elevation / motion 与组件级映射。
4. **已有渲染原子**：`MarkdownContent`（含 KaTeX、highlight.js）、`ChatMermaid`、`react-markdown`，以及 `@tanstack/react-table`（表格）、`lucide-react`（图标）已在依赖里。
5. **A2UI 已成熟可用**：Google 主导、Apache 2.0，v0.9.1 为当前生产版本，v1.0 为 release candidate；官方已有 Lit / Angular / Flutter / React 等 renderer 与 A2A / AG-UI / SSE / WebSocket transport 绑定参考。
6. **EdAgentOS 的经验与不足**：AMNW 走「Markdown 语法 → 编译渲染」，其契约明确要求 *Agent 不发送 HTML/JS/Vue 代码、只发语义节点 + 公共 props、surfaceId 稳定、revision 单调递增、agent 类 action 必须带 idempotencyKey*。这些边界判断是对的，**可以直接继承**；换成 A2UI 后，收益是词法收敛、schema 化校验、外部生态（多端渲染器）与更强的 LLM 友好性（扁平 JSON + 邻接表，天然支持渐进渲染）。

## 2. 协议选型

采用 **A2UI v0.9.1**：

- server → client 四个消息：`createSurface` / `updateComponents` / `updateDataModel` / `deleteSurface`。
- `createSurface` 必带 `surfaceId`（会话内唯一）+ `catalogId`；`theme` 可选；`sendDataModel` 默认 false。
- `updateComponents` 为**扁平邻接表**，必须有一个 `id: "root"` 作为树根；同 id 重发即 upsert，可增量流式下发。
- 数据绑定用 **JSON Pointer**（`{"path": "/user/name"}`），集合模板支持相对路径（非 `/` 开头）。
- client → server：`action { name, surfaceId, sourceComponentId, timestamp, context }`；`error`（校验失败用标准格式 `code=VALIDATION_FAILED, surfaceId, path, message`）。

不选 v1.0（RC）的原因：`actionResponse` 客户端 RPC、`theme → surfaceProperties` 改名等仍在候选期，且我们的认证/授权链路已有自己的通道，不需要协议层 RPC。等 v1.0 GA 且官方 renderer 稳定后再评估迁移，**渲染器实现时把版本号集中在单一 adapter 层**，便于后续升级。

不继续用 Markdown/AMNW 路线的原因：Markdown 承载交互（表单、选择、状态）需要不断扩语法，词法与错误恢复都是自定义负担；A2UI 的扁平 JSON 更适合 LLM 增量生成，并有官方 schema 可做机器校验。

## 3. 生成侧设计（后端）

### 3.1 由谁生成：工具 `render_ui`（主路径）

在 sidecar ReAct 工具集中新增 always-on（可被能力开关关闭）工具：

```text
render_ui(surface_id: str, messages: list[dict], summary: str) -> {...}
```

- `messages`：有序的 A2UI envelope 数组，一次调用通常为 `[createSurface, updateComponents, updateDataModel]`；同一 `surface_id` 再次调用即增量更新（渐进渲染）。
- `summary`：**强制**的一句话语义摘要（用于跨回合上下文、通知栏、无障碍与降级）。
- 返回结构化结果：`{ok, surface_id, revision, errors[]}`；`errors` 用 A2UI 标准校验错误格式，直接可被模型读懂并自纠。

为什么用工具而不是让模型自由产出 JSON：

1. 复用现有 `tool_start/tool_end` → 块追加 → 渲染的既有链路，零新架构。
2. 参数经 host 侧校验后才落事件，模型不能把非法 JSON 直接推进 UI。
3. 可审计、可计量（工具调用次数）、可被现有审批队列覆盖。
4. 与「工具优先、正文兜底」的渐进策略兼容。

**兜底路径**：若模型把 ```a2ui fenced JSON 写进正文，前端解析器同样接受（与 A2UI 官方 Markdown renderer 行为一致），按同一校验与渲染路径处理。这保证鲁棒性，但提示词中要求优先用工具。

### 3.2 校验（两道闸门）

1. **envelope 校验**：`server_to_client.json`（键集合、必填、`version`）。
2. **catalog 校验**：`catalogs/m3/v1/catalog.json`（组件类型存在、属性合法、ID 引用可解析、无环、深度与数量上限）。

放在 **sidecar（Python，智能层）**，与「智能层 = Python sidecar」的既有分工一致；Host 只沿用现有事件持久化与传输，不新增 Rust 端点。

失败处理：把标准错误回灌给模型 → 允许 1 次自纠；仍失败则记 `ui_surface_error` 事件（**不是**用户可见错误），本次不渲染，回复继续以文本完成。

依赖说明：实现前需核实 sidecar 环境可用的校验库（`jsonschema` 与 pydantic v2）；若不可用则按 schema 手写校验函数。**本文不假设依赖已存在**。

### 3.3 事件与快照

- **增量事件**：`ui_surface { surface_id, revision, messages[], summary }`，随流下发（复用现有 SSE 事件通道，形状对齐 `project_binding_suggestion` 这类结构化事件）。
- **快照事件**：run 收口时发一条 `ui_surface_snapshot { surface_id, revision, components_map, data_model, summary }`（压缩后的最终态）。理由：增量事件可能几十条，长期回放会把账本撑大；压缩快照让「重连/重开对话/重启」只读一条即可重建。这与现有 `appendPlanSnapshot` 从 host 拉全量的模式同构。
- 账本容量：单 surface 组件数上限（建议 200）、JSON 字节上限（建议 256KB），超限拒绝并在 `errors` 中说明。

### 3.4 跨回合上下文投影（有界）

下一轮对话**不**回传原始 JSON，只回传一行投影，例如：

```text
[surface weather_form rev3] 显示：3 张方案卡片 + 出行日期表单；用户已选择「方案 B」并提交。
```

理由：与既有「工具轨迹有界化」纪律一致（见 `feat-opt-tool-history-context`），避免 UI JSON 膨胀上下文、挤出真实证据。需要精确重放时由前端从账本取，不靠模型记忆。

### 3.5 何时该生成 UI（提示词 + 技能）

新增可进化技能 `agent-generated-ui` 与系统提示词小节，给出判断准则：

- **适合 UI**：多方案/多字段的结构化对比、需要用户选择或填写表单、数值/表格/进度结果、需要多步操作或状态回显、卡片化信息（实体摘要 + 操作按钮）。
- **不适合 UI**（继续用文本）：解释性回答、短结论、代码、需要推理链的论证、答案本身就是一段散文。判据是「界面是否降低用户操作成本」，不是「UI 是否好看」。
- **强制规则**：每次生成 surface 时必须同时给出一段可独立读懂的文字摘要；UI 是增强，不是唯一载体。

### 3.6 开关与生效范围

- 设置 → 新增「界面生成」区：总开关 + 默认粒度（关闭 / 仅提问表单 / 允许自动生成）。
- 会话级可临时关闭（复用现有会话级覆盖模式，如审批方式与模型绑定）。
- 关闭时 `render_ui` 不作为可用工具暴露，fenced 块解析器降级为普通代码块，**不破坏既有对话**。

## 4. 渲染侧设计（前端）

### 4.1 渲染器结构

```mermaid
flowchart LR
  A["run 事件流<br/>ui_surface / snapshot"] --> B["surfaceStore<br/>components Map + dataModel + revision"]
  B --> C["A2uiSurface 组件"]
  C --> D["组件目录 catalog<br/>React 注册表"]
  D --> E["M3 令牌层 --ink-* / --md-sys-*"]
  C --> F["action 派发器"]
  F --> G["对话输入通道（回执卡片 + 新 run）"]
```

- **surfaceStore**：按 `surfaceId` 保存 `{components: Map<id, ComponentDef>, dataModel, revision, summary}`；纯数据 + 少量选择器，可单测。
- **A2uiSurface**：从 `root` 递归解析邻接表；遇缺失引用渲染占位（符合 A2UI 渐进渲染要求）；环/超深截断。
- **组件目录**：`ui/src/components/a2ui/catalog/*`，一张 `Record<componentType, ReactComponent>` 注册表；未知类型渲染 **降级卡片**（"此界面包含当前版本不支持的元素"），绝不白屏。
- **渲染位置**：作为 `StreamBlock` 新成员 `{ type: "ui_surface"; surfaceId: string; summary: string }` 内联在对话流中，与 `plan` / `analysis` 块并列（`shouldRenderToolBlock` 同步抑制 `render_ui` 的原始工具块）。

### 4.2 首批组件目录（建议 10+4）

| 组件 | 说明 | 复用 |
|---|---|---|
| `Text` | 支持简单 Markdown（含 KaTeX、代码高亮） | `MarkdownContent` |
| `Icon` | 白名单图标名 → lucide | `lucide-react` |
| `Image` | 受控 URL / vault 相对路径 | 现有资源解析 |
| `Divider` / `Row` / `Column` / `List` / `Card` | 布局容器（`ChildList` 支持静态数组与模板） | 新建，M3 令牌 |
| `Button` | `primary` / `tonal` / `outline` / `borderless` 变体 | 新建 |
| `Tabs` | 标题 + 子组件 | 新建 |
| `TextField` / `CheckBox` / `ChoicePicker` / `Slider` / `DateTimeInput` | 双向绑定到 dataModel | 新建 |
| `DataTable` | 第二期：表格 | `@tanstack/react-table` |
| `ProgressIndicator` | 第二期：进度/加载 | 新建 |
| `Chart`（可选） | 第二期**先不做原生图表**，用 `Image` + 已有 `plot_chart` 生成的 PNG 资产替代；原生图表组件后置 | 现有图表管线 |

**图标白名单**：catalog 里 `Icon.name` 限定约 40 个语义名（`check/close/search/settings/file/folder/terminal/chart/warning/...`），映射到 lucide 的固定表，避免模型编造不存在的图标。

### 4.3 Material 3 令牌层

- **已有**：色角色（primary / secondary / tertiary / surface / surface-container-* / on-* / outline* / error）已存在，直接复用；surface 组件读同一套变量，因此**四套主题自动跟随**（含暗色）。
- **补齐**：typography（display/headline/title/body/label 五级 × 三档）、shape（none/xs/s/m/l/xl/full 圆角刻度）、elevation（level 0–5 阴影）、motion（duration/easing 令牌）、state layer（hover 8% / focus 10% / pressed 10%）。
- **命名**：以 `--md-sys-*` 引入 M3 系统令牌，值映射到现有 `--ink-*`，保持既有主题文件为唯一调色板来源。
- **`createSurface.theme`**：catalog 只暴露少量可覆盖项（如 `accentColor`、`density`），默认全部走应用令牌；host 侧钳制取值，**不允许 surface 自带任意样式推翻应用主题**。
- **不引入 `@material/web`**：会带入 Lit 运行时与第二套样式体系，与现有 Tailwind（已禁用 preflight）+ `--ink-*` 令牌冲突，且收益只是组件外观。自建 React 组件读同一套令牌更可控、更省体积。M3 保真度靠令牌与规格对齐，而非依赖某个包。

### 4.4 数据绑定实现范围

第一期实现：JSON Pointer 解析、集合模板相对路径、`{"path": ...}` 单向绑定、输入组件双向绑定到本地 dataModel。
第二期实现：`formatString` 的 `${/path}` 插值与少量纯函数（`formatNumber/formatDate`）。
明确不做：任意表达式求值、客户端任意 JS。所有"函数"必须来自 catalog 注册表。

## 5. 交互逻辑设计（用户没想好的部分）

把交互分三层，**默认最省**：

| 层 | 触发 | 行为 | 是否触发 Agent |
|---|---|---|---|
| L0 纯展示 | Text/Card/Table/Chart/Image | 只读呈现 | 否 |
| L1 本地交互 | Tabs 切换、折叠、本地筛选、`functionCall` 本地动作（如 `openUrl`） | 改本地 dataModel / 打开链接 | 否 |
| L2 提交型 | `Button` 的 `event` action（提交表单、选择方案、确认操作） | 生成回执 + 触发新 run | 是 |

### 5.1 不变量（关键）

1. **可见回执**：L2 必须在对话中留下一条用户可见的「操作回执」卡片（"你点击了「提交」：出行日期 10-05，方案 B"），再触发新一轮。**不允许**静默改模型状态——否则用户无法审计，历史回放也会失真。
2. **revision 门控**：action 携带 `surfaceId + revision`；若当前 surface 已推进到更高 revision（模型已改过界面），过期 action 被拒绝并向用户说明"界面已更新，请重新确认"。
3. **幂等**：action 带 `idempotencyKey`（`surfaceId:componentId:revision:nonce`），Host/sidecar 去重，防双击重复执行副作用。
4. **权限与用户消息同级**：action 内容由客户端构造，视为**用户输入**级别授权，不因按钮文案而提权；写文件、外部副作用、删除等仍走现有工具审批/授权队列。UI 不是新的授权旁路。
5. **不跨边界**：dataModel 回传只到该 surface 的 owner 会话；项目/会话隔离像其他上下文一样强制。
6. **运行中操作**：若该会话已有活动 run，action 按现有 `conversation_busy`/插话机制排队或提示，不并发写入同一会话。
7. **上下文不膨胀**：action 进入模型上下文时，用 3.4 的投影格式（一段摘要 + 选中值），而不是整份 dataModel（除非 `sendDataModel=true` 且体积在上限内）。

### 5.2 传输与后端接线（KISS，倾向复用）

- 前端把 L2 事件作为**结构化字段**随下一次 `/chat` 请求发送（扩展 `ChatRequest`，如 `ui_action`），而不是伪造成自然语言 user 消息。
- 这样可**直接继承**现有准入（per-conversation 单活动回合）、幂等、授权队列与账本，不需要新端点、新服务。
- 独立端点 `POST /ui/action` 作为备选不予采用：会重复一遍准入与幂等逻辑。

```mermaid
sequenceDiagram
  participant U as 用户
  participant R as 前端渲染器
  participant S as sidecar（研究智能体）
  participant L as run 事件账本
  U->>R: 在 surface 上点「提交」
  R->>R: 本地校验 + dataModel 快照 + revision/idempotencyKey
  R->>L: 追加可见操作回执
  R->>S: /chat（ui_action 字段）
  S->>S: 校验 action（revision / 幂等 / 权限）
  S->>S: 把有界摘要注入模型上下文
  S-->>R: 新 run 事件流
  S-->>R: render_ui（updateComponents / updateDataModel）
  R->>U: surface 原地更新（同 surfaceId，revision+1）
```

## 6. 安全与降级

- **无代码执行**：只接受目录内声明式组件与属性白名单，无 HTML 注入（`Text` 复用现有 Markdown 渲染，禁用 raw HTML）。
- **链接与资源**：`openUrl` 与 `Image.src` 走现有受控解析，拒绝非白名单 scheme 与路径逃逸。
- **资源上限**：组件数、树深、JSON 字节、surface 数（建议单会话同时活跃 ≤ 8）均设上限，防止 UI 层面的 DoS。
- **失败不阻塞对话**：校验失败、组件未知、surface 缺失引用 → 降级/占位/纯文本，回复照常完成。
- **审计**：surface 事件、action、校验失败都进 run 账本；高权限动作沿用现有审计。

## 7. 持久化与回放

- 增量事件 + 收口快照（见 3.3）→ 重连按 `lastSeq` 续传、重开对话读快照、sidecar 重启后仍可重建。
- surface 归属会话（`conversationId`），随会话历史一起被归档/回收，不进入项目其余数据。
- 快照压缩后大小可控；若未来 surface 数量增长，再考虑与事件账本相同的保留策略。

## 8. 分期增量（供 PLAN 拆分）

| 增量 | 内容 | 可独立验收 |
|---|---|---|
| I1 契约基座 | catalog `m3/v1` JSON Schema、envelope 校验器、`render_ui` 工具、`ui_surface`/`snapshot` 事件、提示词 + `agent-generated-ui` 技能、开关 | 非法 JSON 被拒并回灌标准错误；合法调用产生事件；关闭开关后工具不可用 |
| I2 渲染器最小闭环 | surfaceStore + 10 个核心组件 + 内联 `ui_surface` 块 + 未知组件降级 + 单测 | 一条 `render_ui` 能在对话里渲染出卡片/表单；组件缺失不白屏 |
| I3 交互闭环 | L1/L2、回执卡片、`ui_action` 字段、revision/幂等/权限门控、上下文投影 | 点击提交产生可见回执并触发新 run；过期 revision 被拒；双击只执行一次 |
| I4 M3 令牌与富组件 | typography/shape/elevation/motion/state-layer、DataTable、ProgressIndicator、图标白名单、四主题一致性 | 四套主题（含暗色）下组件视觉一致；令牌切换不破坏既有 UI |
| I5 持久化与验收 | 快照回放、设置项、真实窗口九项验收脚本 | 重连/重启后 surface 一致；设置开关真实生效 |

## 9. 待用户确认的决策点

1. **生成方式**：工具 `render_ui` 为主 + fenced 兜底，是否认可？（备选：仅 fenced，实现更轻但无 host 校验）
2. **L2 是否默认允许触发新 run**：建议默认允许，但提供会话级开关（避免用户在长任务中被界面点击意外打断）。
3. **是否强制"每次生成 UI 必须附文字摘要"**：建议强制（无障碍 + 降级 + 历史可读）。
4. **首批组件范围**：建议 10 个核心（Text/Icon/Image/Divider/Row/Column/List/Card/Button/TextField + 4 个输入组件），图表与表格放第二期。
5. **是否引入 `@material/web`**：建议不引入（理由见 4.3）。
6. **surface 内表单能否提交高风险操作**（写文件、外部副作用）：建议一律回到现有工具审批门控，UI 不自带授权。
7. **是否需要"界面生成"总开关默认开启**：建议默认关闭，用户显式开启后生效。

## 10. 验收方向（草案）

- 功能：一句合适的问题能触发 surface 渲染；关闭开关后回到纯文本且无副作用；四套主题视觉一致。
- 正确性：非法 JSON 不进入 UI；过期 revision 的 action 不执行；双击 action 幂等；surface 缺失引用渲染占位而不崩溃。
- 一致性：重连、切换会话、重启 sidecar 后 surface 与事件账本一致（含快照回放）。
- 安全性：无 HTML/JS 注入路径；`openUrl`/`Image` 非法 URL 被拒；高风险动作仍出现在授权队列中。
- 体验：生成 UI 时不阻塞文本流；UI 失败时回答仍完整；上下文用量不因 surface 显著上升。

## 参考

- A2UI 规范与参考实现：https://a2ui.org/ （v0.9.1 为 current，v1.0 为 candidate）
- Material 3 组件与设计语言：https://m3.material.io/
- EdAgentOS AMNW 契约（迁移期参考）：`/Users/wuguirong/sourceCode/EdAgentOS/docs/contracts/amnw-surface-v2-draft.md`
