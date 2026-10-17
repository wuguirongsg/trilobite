# Agent 实时生成界面：A2UI 协议 + Material 3 设计语言

日期：2026-09-30（22:40 PLAN 定稿）。状态：**Confirmed / 已规划，未实现**。协议选型与交互、后端设计已获用户确认——三处关键决策：**自建 React 组件 + 令牌 + 主题包**（不引入 `@material/web`）、**内容自适应主题默认开**、**L3 先不做**。已在 `features.json` 登记 6 项 `feat-a2ui-*` + 1 项 `feat-a2ui-l3-continuous`（deferred）；**尚未排入 Sprint**（当前 Sprint 仍为伙伴三方对话，按单 Sprint 约束待定），未写任何运行代码。

> **22:05 修订**：回答用户两点疑问。① 澄清"不引入 `@material/web` 是否导致样式单调"，并新增 **surface 级主题包（theme pack）机制**实现"内容主题 ↔ 视觉风格"自适应（§4.3）。② 把交互从三层细化为 **L0 / L1 / L2 / L3**，并给出通俗解释（§5）。增量由 5 个调整为 7 个（§8），决策点 9 项（§9）。

需求来源：用户要求「在判断适合用界面表达时，Agent 自动生成 UI」，用成熟 A2UI 协议的 JSON 直接构建界面，设计语言基于 [m3.material.io](https://m3.material.io/)，并明确说「交互逻辑和后端程序怎么设计还没想好，请一起考虑」。补充诉求（22:05）：**界面效果要丰富、且能匹配输入内容的主题**，不要所有场景一套统一样式。参考实现：用户另一个项目 `/Users/wuguirong/sourceCode/EdAgentOS`（AMNW：Markdown → 编译渲染）。

## 0. 结论速览

| 议题 | 决定（推荐） |
|---|---|
| 协议 | **A2UI v0.9.1**（current production），不采用仍在 RC 的 v1.0 |
| 生成方式 | 主 ReAct 循环内的**工具 `render_ui`** 为主，正文 fenced 代码块兜底 |
| 校验 | sidecar 侧按 envelope + catalog 两道 schema 校验；失败按 A2UI 标准 `VALIDATION_FAILED` 回给模型自纠一次，再失败降级文本 |
| 渲染 | 前端自有 React 渲染器 + 自有 catalog `https://trilobite.app/catalogs/m3/v1`，**不引入 `@material/web`** |
| 设计语言 | 复用现有 `--ink-*` M3 色角色令牌，补齐 typography / shape / elevation / motion / state-layer，并按 **M3 Expressive** 的参数化维度（形状库 / 动效弹簧 / 强调字体 / 丰富配色 / 密度）扩展表达力 |
| 视觉丰富度 | **刻意不做"一套统一样式"**：新增 surface 级**主题包**机制——由内容语义从白名单选 1 个主题包，以 HCT 动态取色派生整套色角色，叠加形状/字体强调/动效/密度参数，可组合出数百种风格，且对比度自动可校验 |
| 交互 | 分 **L0 纯展示 / L1 本地交互 / L2 提交型 / L3 持续协作型**；L2、L3 都先留可见操作记录再驱动 Agent |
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
7. **"丰富度"在 M3 里本来就是参数化能力**（22:05 核查）：M3 Expressive（I/O 2025 发布）官方定位是"更富表达力的组件 + 战术"，其内容为 *14 个新增/更新的组件、motion-physics 弹簧动效系统、视觉强调排版、35 种形状库与形状变形、更丰富的配色方案*，并给出 7 条表达性战术（形状多样 / 富有层次的色彩 / 排版引导注意力 / 容器分组 / 流畅动效 / 组件灵活性 / hero moment）。官方明确 **M3 Expressive 不是 M4、也不废弃 M3**，而是同一系统的表达力扩展。→ **视觉丰富度来自"参数空间 × 组件形制"，不来自某个 UI 包**。
8. **Web 侧组件库生态反而滞后**（22:05 核查）：`material-components/material-components-web` 仓库已于 2025-01-13 被归档；MDC-Android 处于维护模式、官方 Compose-first；M3 Expressive 的最新形制主要在 Compose/Flutter 侧。同时 M3 动态取色有官方独立算法库 `@material/material-color-utilities`（HCT 色彩空间、色调板、scheme 变体，Apache 2.0）与可视化工具 Material Theme Builder。**结论：拿到"真实 M3 观感"的关键在令牌与规格对齐 + 动态取色，而不是引入 web 组件包。**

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
2. **catalog 校验**：`catalogs/m3/v1/catalog.json`（组件类型存在、属性合法、ID 引用可解析、无环、深度与数量上限、**themeId 在主题包白名单内**）。

放在 **sidecar（Python，智能层）**，与「智能层 = Python sidecar」的既有分工一致；Host 只沿用现有事件持久化与传输，不新增 Rust 端点。

失败处理：把标准错误回灌给模型 → 允许 1 次自纠；仍失败则记 `ui_surface_error` 事件（**不是**用户可见错误），本次不渲染，回复继续以文本完成。

依赖说明：实现前需核实 sidecar 环境可用的校验库（`jsonschema` 与 pydantic v2）；若不可用则按 schema 手写校验函数。**本文不假设依赖已存在**。

### 3.3 事件与快照

- **增量事件**：`ui_surface { surface_id, revision, messages[], summary }`，随流下发（复用现有 SSE 事件通道，形状对齐 `project_binding_suggestion` 这类结构化事件）。
- **快照事件**：run 收口时发一条 `ui_surface_snapshot { surface_id, revision, components_map, data_model, theme, summary }`（压缩后的最终态）。理由：增量事件可能几十条，长期回放会把账本撑大；压缩快照让「重连/重开对话/重启」只读一条即可重建。这与现有 `appendPlanSnapshot` 从 host 拉全量的模式同构。
- 账本容量：单 surface 组件数上限（建议 200）、JSON 字节上限（建议 256KB），超限拒绝并在 `errors` 中说明。

> **实现偏差（I1，2026-09-30）**：`render_ui` 的 tool 结果直接携带校验后的 surface 快照
> （`{"ok":true,"ui_surface":{...}}`），经现有 `tool_end` 通道落进 run 账本并随重连/重放恢复，
> 因此**不新增 SSE 事件类型**，也暂不单独发 `ui_surface_snapshot`：单次 payload 由 200 组件 / 256KB
> 上限约束，I7 复核账本体积；若真的膨胀，再退回"只带 messages + 收口一条压缩快照"。
> 这与既有 plan / analysis 块从 `tool_end` 结果解析的做法一致——更少的机制，同样的可重放性。

### 3.4 跨回合上下文投影（有界）

下一轮对话**不**回传原始 JSON，只回传一行投影，例如：

```text
[surface weather_form rev3 | theme=calm] 显示：3 张方案卡片 + 出行日期表单；用户已选择「方案 B」并提交。
```

理由：与既有「工具轨迹有界化」纪律一致（见 `feat-opt-tool-history-context`），避免 UI JSON 膨胀上下文、挤出真实证据。需要精确重放时由前端从账本取，不靠模型记忆。

### 3.5 何时该生成 UI（提示词 + 技能）

新增可进化技能 `agent-generated-ui` 与系统提示词小节，给出判断准则：

- **适合 UI**：多方案/多字段的结构化对比、需要用户选择或填写表单、数值/表格/进度结果、需要多步操作或状态回显、卡片化信息（实体摘要 + 操作按钮）。
- **不适合 UI**（继续用文本）：解释性回答、短结论、代码、需要推理链的论证、答案本身就是一段散文。判据是「界面是否降低用户操作成本」，不是「UI 是否好看」。
- **强制规则**：每次生成 surface 时必须同时给出一段可独立读懂的文字摘要；UI 是增强，不是唯一载体。

### 3.6 主题包选择规则（写入提示词）

Agent 在 `render_ui` 的 `createSurface` 里传 `theme.themeId`，取自 §4.3.3 的白名单：

- 判断依据是**内容的语义与情绪**（庆祝 / 严肃 / 技术 / 自然 / 紧急 / 平静 / 精致…），不是"随机换风格"。
- **没把握就用 `neutral`**；一次只在白名单里选 1 个，不允许混搭多个主题。
- 同一会话内，同一主题包可复用；用户可在设置里锁定"统一主题"，锁定时 host 忽略 `themeId`。
- 每个 surface **最多 1 个 hero moment**（一处视觉强调），避免全篇都在喊。

### 3.7 开关与生效范围

- 设置 → 新增「界面生成」区：总开关 + 默认粒度（关闭 / 仅提问表单 / 允许自动生成）+ **内容自适应主题**（跟随内容 / 锁定应用统一主题）。
- 会话级可临时关闭（复用现有会话级覆盖模式，如审批方式与模型绑定）。
- 关闭时 `render_ui` 不作为可用工具暴露，fenced 块解析器降级为普通代码块，**不破坏既有对话**。

## 4. 渲染侧设计（前端）

### 4.1 渲染器结构

```mermaid
flowchart LR
  A["run 事件流<br/>ui_surface / snapshot"] --> B["surfaceStore<br/>components Map + dataModel + revision + theme"]
  B --> C["A2uiSurface 组件"]
  B --> T["主题包解析器<br/>themeId → token 覆盖"]
  T --> E["M3 令牌层<br/>--ink-* / --md-sys-*"]
  C --> D["组件目录 catalog<br/>React 注册表"]
  D --> E
  C --> F["action 派发器"]
  F --> G["对话输入通道（可见操作记录 + 新 run）"]
```

- **surfaceStore**：按 `surfaceId` 保存 `{components: Map<id, ComponentDef>, dataModel, revision, theme, summary}`；纯数据 + 少量选择器，可单测。
- **A2uiSurface**：从 `root` 递归解析邻接表；遇缺失引用渲染占位（符合 A2UI 渐进渲染要求）；环/超深截断。
- **主题包解析器**：把 `themeId` 解析为一组 token 覆盖值，**作用域仅限该 surface 的包裹节点**（CSS 变量局部覆盖，不污染全应用）。
- **组件目录**：`ui/src/components/a2ui/catalog/*`，一张 `Record<componentType, ReactComponent>` 注册表；未知类型渲染 **降级卡片**（"此界面包含当前版本不支持的元素"），绝不白屏。
- **渲染位置**：作为 `StreamBlock` 新成员 `{ type: "ui_surface"; surfaceId: string; summary: string }` 内联在对话流中，与 `plan` / `analysis` 块并列（`shouldRenderToolBlock` 同步抑制 `render_ui` 的原始工具块）。

> **实现说明（I2，2026-09-30）**：
> ① 块形状实际为 `{ type: "ui_surface"; snapshot: A2uiSurfaceSnapshot }`——直接带渲染快照，不在前端重放消息序列；
> ② **同一 `surfaceId` 原地更新**：模型分多次调用把界面渐进补齐时只更新同一张卡片，不同 `surfaceId` 才新增；
> ③ 带 `action` 的 Button 在 I3 之前**渲染为可见但禁用**并写明原因，避免"点了没反应"；
> ④ `themeId` 仅透传到 `data-a2ui-theme`，**视觉派生留给 I4 主题包**；
> ⑤ 渲染侧降级（未知组件 / 悬空引用 / 环 / 超深）统一汇总到卡片底部的可折叠说明；
> ⑥ 组件目录实际 11 项（10 个核心 + `Tabs`，L1 切换验收需要），并有架构守卫测试确保渲染层不引用 run/侧车通道；面向用户文案暂为中文硬编码，i18n 键待补。

### 4.2 首批组件目录（建议 10+4）

| 组件 | 说明 | 复用 |
|---|---|---|
| `Text` | 支持简单 Markdown（含 KaTeX、代码高亮） | `MarkdownContent` |
| `Icon` | 白名单图标名 → lucide | `lucide-react` |
| `Image` | 受控 URL / vault 相对路径 | 现有资源解析 |
| `Divider` / `Row` / `Column` / `List` / `Card` | 布局容器（`ChildList` 支持静态数组与模板） | 新建，M3 令牌 |
| `Button` | `primary` / `tonal` / `outline` / `borderless` / `split`（第二期）变体 | 新建 |
| `Tabs` | 标题 + 子组件 | 新建 |
| `TextField` / `CheckBox` / `ChoicePicker` / `Slider` / `DateTimeInput` | 双向绑定到 dataModel | 新建 |
| `DataTable` | 第二期：表格 | `@tanstack/react-table` |
| `ProgressIndicator` | 第二期：线性/环形进度 | 新建 |
| `Chip` / `Badge` / `Avatar` | 第二期：表达性小元素（提升形制丰富度） | 新建 |
| `Chart`（可选） | 第二期**先不做原生图表**，用 `Image` + 已有 `plot_chart` 生成的 PNG 资产替代；原生图表组件后置 | 现有图表管线 |

**实施增量（以 `catalog.py` 为当前契约）**：已实现的目录为 21 种组件。除 10 个核心 + `Tabs` 外，还包括 `Chip` / `Stat` / `Section`（表达力包）、`Progress` / `DataTable`（数据展示）、新闻语义组件 `NewsItem`、外链 `Link`、实体条目 `EntityItem`、选择组 `ChoiceGroup` 与表单容器 `Form`（§11.6）。

- `NewsItem`：要求逐条 `headline`、`summary`、`source`、公开 HTTP(S) 原文 `url`，可选原文页可核实的 `time`、`imageUrl`、`imageAlt`、`category`，通过 `prominence=lead|standard` 区分头条与普通条目。`Section.variant=editorial` 提供栏目边界；`fetch_article_previews` 只读取原文页公开元信息，图片缺失时不伪造。
- `EntityItem` / `Link`（2026-10-02）：实体条目把"缩略图 + 属性行 + 来源 + 链接位"收敛成受控形态（商品 / 房源 / 职位 / 课程共用同一形态），外链一律走 `Link`，不把 URL 直接写成 `Text`。
- `ChoiceGroup`（2026-10-03）：选择组把"需要用户确认或选择"做成可点选的界面——`mode=single` 默认"选中 + 点确认"才提交（`submit="instant"` 才回到点某项即提交），`mode=multi` 勾选若干项后点 `confirmLabel` 提交。**复用 `Button` 的 L2 `action` 通路，不新增协议字段**：选中项由前端渲染器注入 `action.context.selected`。详见 §11.5。
- `Form`（2026-10-17）：表单容器把一屏多个问题收口成**一次**提交（`context` 扁平合并 `{字段 name: 答案}`），用户点一次、只起一轮 run。详见 §11.6。

它们属于 **implemented（代码与自动化契约）**；真实模型是否稳定使用及应用窗口观感仍为 **experimental / 待验收**。上表中 `CheckBox` / `Slider` / `DateTimeInput` / `Badge` / `Avatar` / 原生 `Chart` 仍是 **planned**；`ChoicePicker` 的单选 / 多选定位已由上面的 `ChoiceGroup` 落地，不再单独实现。

**图标白名单**：catalog 里 `Icon.name` 限定约 40 个语义名（`check/close/search/settings/file/folder/terminal/chart/warning/...`），映射到 lucide 的固定表，避免模型编造不存在的图标。

### 4.3 Material 3 令牌层与"内容自适应主题"

#### 4.3.1 令牌（已有 + 补齐）

- **已有**：色角色（primary / secondary / tertiary / surface / surface-container-* / on-* / outline* / error）已存在，直接复用；surface 组件读同一套变量，因此**四套主题自动跟随**（含暗色）。
- **补齐**：typography（display/headline/title/body/label 五级 × 三档 + **emphasized 强调档**）、shape（none/xs/s/m/l/xl/full 圆角刻度 + **形状库**）、elevation（level 0–5 阴影）、motion（duration + easing，**弹簧参数**）、state layer（hover 8% / focus 10% / pressed 10%）、spacing（8dp 基准刻度）。
- **命名**：以 `--md-sys-*` 引入 M3 系统令牌，值映射到现有 `--ink-*`，保持既有主题文件为唯一调色板来源。

#### 4.3.2 丰富度从哪里来（回答"会不会太单一"）

"单一化"的成因是**所有卡片共用同一色 + 同一形制 + 同一密度 + 同一动效**。M3 Expressive 的官方结论是：表达力是一组**可调轴**。所以丰富度由四条杠杆同时提供：

| 杠杆 | 可调维度 | 效果 |
|---|---|---|
| 色 | 主题包 seedColor + scheme 变体（tonal / expressive / vibrant / neutral / monochrome） | 同一套组件，观感可以从"冷静专业"切到"活泼欢快" |
| 形 | 圆角刻度 + 形状库 + 混搭（圆 vs 方制造张力） | 卡片轮廓从"同一批圆角矩形"变成有性格的形制 |
| 字 | 普通/强调排版档、层级跳跃、editorial 布局 | 层次与"杂志感"，引导注意力 |
| 动 | calm / standard / expressive 弹簧档 | 从"没有动效"到"有呼吸感" |

**再加两个不靠主题包的多样性来源**：组件形制（Card 的 filled/elevated/outlined × 尺寸、Button 的多种变体、Chip/Badge/Avatar/Progress）、布局与密度（Column/Row/List/Tabs/Dialog 组合 + compact/standard/comfortable）。

结论：**丰富度 = 主题包（色/形/字/动）× 组件形制 × 布局密度**，三者组合可达数百种可辨识风格，同时每一格都可自动校验对比度、都由白名单约束，不会失控。

#### 4.3.3 主题包（theme pack）机制

`createSurface.theme` 只接受**枚举主题 id + 少量数值参数**，不接受自由样式：

| themeId | 语义触发（内容特征） | 性格 | 关键 token 倾向 |
|---|---|---|---|
| `neutral` | 默认、说明性、技术方案、代码 | 克制专业 | tonal scheme、标准圆角、standard 密度、calm 动效 |
| `editorial` | 长文书稿、报告、阅读型内容 | 杂志感、强调层级 | emphasized 排版、大标题、宽松留白 |
| `celebratory` | 生日、节日、里程碑、祝福 | 欢快社交 | vibrant scheme、大圆角/抽象形状、expressive 动效 |
| `serious` | 财务、法务、审计、风险 | 严谨低饱和 | neutral scheme、flat elevation、compact 密度 |
| `nature` | 环保、健康、户外、养生 | 自然柔和 | 绿系 seed、圆润形状、comfortable 密度 |
| `technical` | 终端、日志、调试、架构 | 工程感高密度 | compact 密度、等宽数字、低动效 |
| `urgent` | 告警、故障、截止压力 | 高对比指向行动 | error 角色前置、高强调、短动效 |
| `playful` | 游戏、学习、儿童、趣味数据 | 活泼轻量 | tertiary 丰富、形状变形、弹性动效 |
| `calm` | 冥想、日程、健康、例行 | 平静低刺激 | 低饱和、圆形、缓慢动效 |
| `premium` | 推荐、选购、方案对比、付费 | 精致聚焦 | 深色 surface、elevation、强调 CTA |

实现方式（**推荐构建期预生成**）：

1. 用官方算法库 `@material/material-color-utilities`（HCT 色彩空间、色调板、scheme 变体，Apache 2.0）从每个主题包的 seed 色派生**整套 M3 色角色**；官方可视化对照工具是 Material Theme Builder，说明这条路径是成熟做法。
2. **构建期**预生成 10 套色板为静态 CSS（`--md-sys-color-*`），运行时零成本、不把色彩算法打进 bundle；新增主题包需重新构建（可接受）。
3. 对比度用 HCT tone 差自动校验（正文 ≥ 4.5:1、大字 ≥ 3:1），不通过则构建失败——**这是"丰富但不失控"的硬保障**。
4. 作用域：主题包覆盖值挂在 surface 包裹节点的 CSS 变量上，**不污染全应用**；暗色由令牌派生自动处理。
5. 用户可在设置里关闭"内容自适应主题"，此时忽略 `themeId`、全部走应用基线（默认主题或用户所选主题）。

#### 4.3.4 关于 `@material/web`（不引入，并说明代价）

**不引入**，理由：

1. **它给的是"更多组件"，不是"更多风格"**。M3 的表达力（形状/动效/强调排版/配色）是用参数系统实现的；`@material/web` 提供的是 Lit 版本的基础组件实现，并不替我们做主题化与表达性设计——甚至其组件更新滞后于 M3 Expressive。
2. **生态信号**：`material-components-web` 仓库已于 2025-01-13 归档；MDC-Android 处于维护模式、官方 Compose-first；M3 Expressive 的新形制主要在 Compose/Flutter 侧。Web 组件包不是拿到"最新 M3 观感"的路径。（另有二手资料称 `@material/web` 在 v1.0 后进入维护模式、无新功能开发，**实现前需再核实其当前版本与状态**。）
3. **技术冲突**：会带入 Lit 运行时与第二套样式体系，与现有 Tailwind（已禁 preflight）+ `--ink-*` 令牌并存，产生双主题来源与体积成本。

**诚实代价**：自建意味着基础组件的规格细节（状态层、动效曲线、无障碍属性、键盘交互）要自己对齐 M3，工作量比"装包即用"大。对策：只做 10–14 个核心组件；状态层/焦点环/键盘行为做成共享 hook 一次实现；用 Storybook 或截图比对保证形制一致。

M3 保真度靠**令牌 + 规格对齐 + 动态取色**，不靠某个包。

### 4.4 数据绑定实现范围

第一期实现：JSON Pointer 解析、集合模板相对路径、`{"path": ...}` 单向绑定、输入组件双向绑定到本地 dataModel。
第二期实现：`formatString` 的 `${/path}` 插值与少量纯函数（`formatNumber/formatDate`）。
明确不做：任意表达式求值、客户端任意 JS。所有"函数"必须来自 catalog 注册表。

## 5. 交互逻辑（通俗解释）

> 上一版只有 L0 / L1 / L2 三层。本版把"同一界面被反复来回改"的形态显式列为 **L3 持续协作型**，因为它和前两层的成本、风险、实现方式都不同。

用点餐打个比方：

- **L0 像菜单**：印好的，你只能看。
- **L1 像自己动手**：翻页、展开、切标签，服务员（Agent）根本不知道。
- **L2 像叫服务员下单**：你明确说了一次要求，厨房开工一次。
- **L3 像和厨师来回商量套餐**：你改一项 → 他重算 → 菜单跟着变 → 你再改。

| 层 | 界面上发生什么 | 系统做什么 | 消耗模型？ | 典型组件 |
|---|---|---|---|---|
| **L0 纯展示** | 阅读、滚动 | 只渲染 | 否 | Text / Card / Table / Image / Chart / Progress |
| **L1 本地交互** | 切 Tab、展开折叠、本地筛选、点击打开链接 | 只改浏览器里的本地 dataModel | 否 | Tabs / List 展开 / 本地筛选项 / `functionCall`（如 `openUrl`） |
| **L2 提交型** | 填完表单点「提交」、选中方案点「确认」 | 留一条可见记录 → 触发**一次**新 run | 是（一次） | Button / ChoicePicker / TextField + 提交按钮 |
| **L3 持续协作型** | 反复调参数、多步向导、长任务看板原地刷新 | **同一个 surface 跨 run 存活**，Agent 多次原地更新 | 是（持续，需节流） | Slider / 多步表单 / 进度面板 / 参数面板 |

### 5.1 逐层说明

**L0 纯展示**：零成本零风险。给主体内容配一段文字摘要，界面只是更好看地呈现结构。用户点不到任何"会改变状态"的东西。

**L1 本地交互**：所有变化都发生在浏览器里，**不联网、不进上下文、不花 token**。适合"同一份数据的几种看法"（切换视图、展开细节）。注意：刷新或重连后按默认态显示（除非刻意做本地持久化），这是预期行为，不是 bug。

**L2 提交型**：这是"界面 → Agent"的第一个真实入口。关键设计是**可见记录**：对话里会出现一条你和我都看得见的卡片，例如

> 你在「出行方案」卡片上点了「提交」：日期 2026-10-05、人数 2、方案 B。

然后它等价于你亲手打了这句话，触发新一轮。好处：可审计、可回放、可撤销讨论——**绝不做"静默改状态"**。

**L3 持续协作型**：界面不再是一次性卡片，而是"一个活的调节台"。特征四条：① 同一 `surfaceId` 跨多个 run 存活；② Agent 用 `updateDataModel / updateComponents` 原地更新，而不是新开卡片；③ 开启 `sendDataModel`，每次交互回传完整数据模型（不再只回传单次 action）；④ **必须节流 + 成本提示**（持续交互＝持续消耗 token），并把每次变更折叠成一条"调整记录"，可展开但不刷屏。

### 5.2 不变量（关键）

1. **可见记录**：L2 必须留一条用户可见的「操作记录」卡片；L3 每次原地更新追加一条可折叠的调整记录。**不允许**静默改模型状态。
2. **revision 门控**：action 携带 `surfaceId + revision`；若 surface 已推进到更高 revision（模型已改过界面），过期 action 被拒绝并提示"界面已更新，请重新确认"。
3. **幂等**：action 带 `idempotencyKey`（`surfaceId:componentId:revision:nonce`），Host/sidecar 去重，防双击重复执行副作用。
4. **权限与用户消息同级**：action 内容由客户端构造，视为**用户输入**级别授权，不因按钮文案而提权；写文件、外部副作用、删除等仍走现有工具审批/授权队列。UI 不是新的授权旁路。
5. **不跨边界**：dataModel 回传只到该 surface 的 owner 会话；项目/会话隔离像其他上下文一样强制。
6. **运行中操作**：若该会话已有活动 run，action 按现有 `conversation_busy`/插话机制排队或提示，不并发写入同一会话。
7. **上下文不膨胀**：进入模型上下文用 §3.4 的投影格式；仅 L3 且体积在上限内时回传 dataModel。
8. **L3 附加约束**：更新节流（建议同一 surface ≥ 800ms 合并）、单会话活跃 L3 surface ≤ 2、跨 run 存活需用户可见的"已结束/继续调整"状态，避免界面"活着但已被遗忘"。

### 5.3 传输与后端接线（KISS，倾向复用）

- 前端把 L2/L3 事件作为**结构化字段**随下一次 `/chat` 请求发送（扩展 `ChatRequest`，如 `ui_action`），而不是伪造成自然语言 user 消息。
- 这样可**直接继承**现有准入（per-conversation 单活动回合）、幂等、授权队列与账本，不需要新端点、新服务。
- 独立端点 `POST /ui/action` 作为备选不予采用：会重复一遍准入与幂等逻辑。

```mermaid
sequenceDiagram
  participant U as 用户
  participant R as 前端渲染器
  participant S as sidecar（研究智能体）
  participant L as run 事件账本
  U->>R: 在 surface 上点「提交」(L2) / 拖动参数 (L3)
  R->>R: 本地校验 + dataModel 快照 + revision/idempotencyKey
  R->>L: 追加可见操作记录
  R->>S: /chat（ui_action 字段）
  S->>S: 校验 action（revision / 幂等 / 权限）
  S->>S: 把有界摘要注入模型上下文
  S-->>R: 新 run 事件流
  S-->>R: render_ui（updateComponents / updateDataModel）
  R->>U: 同 surfaceId 原地更新（revision+1）
  Note over U,R: L3 下这一循环重复发生，节流合并
```

## 6. 安全与降级

- **无代码执行**：只接受目录内声明式组件与属性白名单，无 HTML 注入（`Text` 复用现有 Markdown 渲染，禁用 raw HTML）。
- **主题不可任意化**：`theme.themeId` 必须在白名单内，数值参数有区间钳制；**不接受** CSS 字符串、任意色值或自定义字体。
- **链接与资源**：`openUrl` 与 `Image.src` 走现有受控解析，拒绝非白名单 scheme 与路径逃逸。
- **资源上限**：组件数、树深、JSON 字节、surface 数（建议单会话同时活跃 ≤ 8，其中 L3 ≤ 2）均设上限，防止 UI 层面的 DoS。
- **失败不阻塞对话**：校验失败、组件未知、surface 缺失引用 → 降级/占位/纯文本，回复照常完成。
- **审计**：surface 事件、action、校验失败都进 run 账本；高权限动作沿用现有审计。

## 7. 持久化与回放

- 增量事件 + 收口快照（见 3.3）→ 重连按 `lastSeq` 续传、重开对话读快照、sidecar 重启后仍可重建；`theme` 随快照保存，回放时视觉一致。
- surface 归属会话（`conversationId`），随会话历史一起被归档/回收，不进入项目其余数据。
- 快照压缩后大小可控；若未来 surface 数量增长，再考虑与事件账本相同的保留策略。

## 8. 分期增量（供 PLAN 拆分）

| 增量 | 内容 | 可独立验收 |
|---|---|---|
| I1 契约基座 | catalog `m3/v1` JSON Schema（含主题包枚举）、envelope 校验器、`render_ui` 工具、`ui_surface`/`snapshot` 事件、提示词 + `agent-generated-ui` 技能、开关 | 非法 JSON 被拒并回灌标准错误；合法调用产生事件；关闭开关后工具不可用 |
| I2 渲染器最小闭环 | surfaceStore + 10 个核心组件（L0/L1 可用）+ 内联 `ui_surface` 块 + 未知组件降级 + 单测 | 一条 `render_ui` 能在对话里渲染出卡片/表单；组件缺失不白屏；切 Tab 不触发 run |
| I3 提交型交互闭环（L2） | 操作记录卡片、`ui_action` 字段、revision/幂等/权限门控、上下文投影 | 点击提交产生可见记录并触发新 run；过期 revision 被拒；双击只执行一次 |
| I4 主题包与内容自适应 | 10 套主题包色板（构建期预生成 + 对比度校验）、主题包解析器、`themeId` 白名单校验、语义选择提示词、设置开关 | 同一内容换主题包观感明显不同；锁定统一主题后忽略 themeId；对比度不达标构建失败 |
| I5 表达性令牌与富组件 | 形状库/强调排版/弹簧动效/状态层令牌、DataTable、ProgressIndicator、Chip/Badge/Avatar、四主题一致性 | 四套应用主题 + 十个主题包组合下视觉与对比度均通过；令牌切换不破坏既有 UI |
| ~~I6 持续协作型交互（L3）~~ **本轮不做（deferred）** | 长驻 surface、`sendDataModel`、原地演进、节流合并、调整记录折叠、成本提示 | 用户 2026-09-30 决定 L3 先不做，登记为 `feat-a2ui-l3-continuous`（`status: deferred`） |
| I7 持久化、设置与真机验收 | 快照回放、设置项、真实窗口九项验收脚本 | 重连/重启后 surface 与主题一致；设置开关真实生效 |

**PLAN 映射（2026-09-30）**：I1→`feat-a2ui-contract`，I2→`feat-a2ui-renderer-core`，I3→`feat-a2ui-action-l2`，I4→`feat-a2ui-theme-packs`，I5→`feat-a2ui-expressive-tokens`，I6→deferred，I7→`feat-a2ui-verify`。

## 9. 待用户确认的决策点

1. **生成方式**：工具 `render_ui` 为主 + fenced 兜底，是否认可？（备选：仅 fenced，实现更轻但无 host 校验）
2. **L2 是否默认允许触发新 run**：建议默认允许，但提供会话级开关（避免用户在长任务中被界面点击意外打断）。
3. **是否强制"每次生成 UI 必须附文字摘要"**：建议强制（无障碍 + 降级 + 历史可读）。
4. **首批组件范围**：建议 10 个核心 + 4 个输入组件，表格/图表/Chip 等放第二期。
5. ✅ **已确认（2026-09-30）**：不引入 `@material/web`，改为自建组件 + 令牌 + 主题包。
6. **surface 内表单能否提交高风险操作**（写文件、外部副作用）：建议一律回到现有工具审批门控，UI 不自带授权。
7. **「界面生成」总开关默认值**：建议默认关闭，用户显式开启后生效。
8. ✅ **已确认（2026-09-30）**：内容自适应主题默认开启（白名单内选 1 个，每 surface 最多 1 个 hero moment），保留「锁定统一主题」开关。
9. ✅ **已确认（2026-09-30）**：L3 先不做，登记为 `feat-a2ui-l3-continuous`（`status: deferred`）。

> **暂定项**：未标 ✅ 的 1、2、3、4、6、7 按上述推荐值执行；如不同意，可在 I1 开工前调整（改动成本低）。

## 10. 验收方向（草案）

- 功能：一句合适的问题能触发 surface 渲染；换主题包观感明显不同且仍可读；关闭开关后回到纯文本且无副作用；四套应用主题视觉一致。
- 正确性：非法 JSON 不进入 UI；非法 themeId 被拒；过期 revision 的 action 不执行；双击 action 幂等；surface 缺失引用渲染占位而不崩溃。
- 一致性：重连、切换会话、重启 sidecar 后 surface、主题与事件账本一致（含快照回放）。
- 安全性：无 HTML/JS 注入路径；不接受自定义 CSS/色值；`openUrl`/`Image` 非法 URL 被拒；高风险动作仍出现在授权队列中。
- 体验：生成 UI 不阻塞文本流；UI 失败时回答仍完整；上下文用量不因 surface 显著上升；L3 有节流与成本提示。

## 11. L2 提交型交互：冻结的边界与实现口径（2026-10-02）

用户 2026-10-02 批准 `feat-a2ui-action-l2` 的 6 步实施计划。本节冻结边界，**后续实现以本节为准**；与本节冲突的旧文字（尤其 §5.2 第 3 条）按本节执行。

### 11.1 四条已冻结的边界

**① 默认允许触发新 run，并提供开关**
设置项 `allow_ui_action` 默认开（A2UI 总开关关闭时本项不适用）。
**与 §9 建议的差异（显式标注，待用户确认）**：§9 建议"会话级开关"，本轮采用**全局设置项**。理由：① 运行中被误点打断的风险已由 §5.2 不变量 6（`conversation_busy` / 插话机制）兜住；② 会话级要新增按会话持久化的状态与一个界面入口，属"多一处能坏的零件"。若用户要会话级，改为按会话存 flag 即可，不影响其余实现。

**② 上下文投影有界，不灌 dataModel**
进入模型上下文的内容**由 sidecar 从结构化字段派生**：surface 标题 + action 名 + context 摘要（受 §11.2 同一上限约束）+ revision。
前端可另发一行**仅供展示**的中性标签；**该文本不进模型上下文**——客户端文本不得成为提示注入通道。本轮 L2 不回传 dataModel（那是 L3 的 `sendDataModel`）。

**③ revision 门控 + 幂等：修掉 §5.2 第 3 条的自相矛盾**
原文 `idempotencyKey = surfaceId:componentId:revision:nonce` **与"双击只执行一次"冲突**：随机 nonce 让两次点击得到两个不同键，**去重必然失效**。
冻结为：**幂等键确定性构造** `surfaceId:componentId:revision:actionName`（不含随机量），同一键在 sidecar 侧只执行一次。
双击的**第一道防线在前端**：提交在飞行中时按钮禁用（`pending` 态）；确定性幂等键是服务端兜底。随机 nonce 只适用于"同一意图的网络重试"，那类场景由 `turn_id`（`ChatRequest` 已有该字段）承担，重试复用同一 `turn_id`。
过期 revision（surface 已推进）→ 前端**拒发**并提示"界面已更新，请重新确认"；**sidecar 侧同样拒绝**，不信任客户端校验。

**④ 可见记录 = 会话里的一条操作记录卡片**
承载方式：**复用会话消息**（`role=user` + 结构化 `ui_action` 字段），正文留空或一行中性标签，**不为它新增消息类型**。
用户与模型看到的是**同一份结构化内容**的两个视图；**不允许静默改模型状态**（§5.2 不变量 1 不变）。卡片可持久化，重连 / 重启 sidecar 后按同一形制回放。

### 11.2 `action.context` 的上限（本轮补齐的缺口）

现状：校验器只检查 `context` 是对象，**没有任何上限** → 模型可借它把任意大内容带进模型上下文（成本 + 安全缺口）。冻结上限：

| 项 | 上限 | 超出行为 |
|---|---|---|
| 键数 | 20 | 校验失败（`VALIDATION_FAILED` 回灌模型自纠一次） |
| 键名长度 | 40 字符 | 同上 |
| 值类型 | string / number / bool / string[] | 其他类型拒绝 |
| 单值长度 | 200 字符（数组 ≤ 20 项） | 同上 |
| 序列化总字节 | 2048 | 同上 |

理由：L2 的 context 是"用户提交了什么"的摘要，不是数据搬运通道；上限取够用且远小于一次工具输出。

### 11.3 授权边界（不可协商；§5.2 不变量 4 的重申）

- L2 提交视为**用户输入级别**的授权，**不因按钮文案提权**。
- 提交**只触发一次 run**；该 run 内的写文件 / 外部副作用 / 删除**仍走现有工具审批队列**。
- 界面**不是**授权旁路：不新增任何"界面点过就免审批"的路径。

### 11.4 本轮明确不做

- L3 的 `sendDataModel` 与持续原地更新（`feat-a2ui-l3-continuous` 已 deferred）。
- 独立端点 `POST /ui/action`（§5.3 已否：会重复一遍准入与幂等逻辑）。

### 11.5 选择型交互 `ChoiceGroup`（2026-10-03）

**动机**：只有 `Button` 时，模型遇到"需要用户确认 / 选择"只能把选项写进正文、让用户手打回复（实机再现：模型列出 (a)/(b)/(c) 后问"你选哪个"）。`ChoiceGroup` 把这类交互变成可点选的界面。

**契约**（`catalog.py`）：

| 属性 | 必填 | 约束 |
|---|---|---|
| `label` | 否 | 问题 / 标题，≤200 |
| `options` | 是 | `str[]`，≤6 项，每项 ≤60 |
| `mode` | 否 | `single`（默认）/ `multi` |
| `submit` | 否 | `confirm`（默认，2026-10-17 起）/ `instant`（旧行为，仅 `single` 可用） |
| `name` | 否 | 表单字段名（1~40）；放进 `Form` 时它是提交 `context` 的键名 |
| `action` | 独立使用时是 | 复用 `Button.action` 的 `{name, context}`，走同一套 `action.py` 校验；放进 `Form` 时不要给 |
| `confirmLabel` | 否 | 确认按钮文案（单选与多选共用），≤40 |
| `tone` | 否 | 语义强调色，闭集同 `_TONES` |

**与 §11.1 四条边界的关系（逐条对齐，均未突破）**：

1. **不新增协议字段**：`ChoiceGroup` 只是 `action.context` 的又一个生产者。用户选中的内容由**前端渲染器**在提交时注入 `selected`（单选为字符串、多选为字符串数组），与模型给的基线 `context` 合并后走同一条 `submit` 通路。校验器与提交期 `check_context`（§11.2 上限）**零改动**。
2. **幂等 / revision 门控不变**：键仍是 `surfaceId:componentId:revision:actionName`。因此**同一修订、同一选择组只执行一次**——用户想改选，需等服务端推进 revision（模型重绘或新 surface）。这是设计选择而非缺陷：与 `Button` 行为一致，也避免了"同版面上反复提交"的状态歧义。
3. **授权边界不变**：`ChoiceGroup` 提交同样视为用户输入级别的授权，只触发一次 run，不成为任何审批旁路。
4. **可见记录不变**：提交后仍落一条 `role=user` + `ui_action` 的结构化记录卡片（`A2uiActionRecord`），用户与模型看到同一份内容。

**渲染侧**：`ui/src/components/a2ui/components/choice.tsx`。单选渲染为 `role="radiogroup"` + `role="radio"`：默认点某一项**只选中**，点确认按钮才提交（`submit="instant"` 才回到点某项即提交）；多选渲染为 `role="group"` + `role="checkbox"`，勾选后点 `confirmLabel` 提交（未选任何项时确认按钮禁用）。禁用 / 已提交 / 过期三态与 `Button` 完全一致（复用 `ctx.canSubmit` / `ctx.submitHint` / `ctx.isSubmitted`）。

**2026-10-17 修订（REQ-104）**：单选原为"点某一项即提交"，与多选"勾选 + 确认"不一致；实机一屏三个问题 = 三次提交、三轮不完整答案，误点与改主意都来不及。默认改为显式确认，旧行为保留为 `submit="instant"`（校验器拒绝 `instant` + `multi`）。

**仍属 experimental**：契约与自动化测试为 implemented；真实模型是否会在"该问"的时候用 `ChoiceGroup`、以及真机观感，待用户验收。

### 11.6 表单容器 `Form`（2026-10-17）

**动机**：一屏多个问题时，每个 `ChoiceGroup` 都是独立提交点——用户点 N 次、模型收到 N 轮不完整答案（实机再现：一屏三个决定各点一次）。`Form` 把子树里的字段收口成一次提交。

**契约**：

| 属性 | 必填 | 约束 |
|---|---|---|
| `children` | 是 | 字段（`ChoiceGroup` / `TextField`）或排版容器（`Column` / `Card` / …） |
| `action` | 是 | 复用 `Button.action`；提交时 `componentId` 是 **`Form` 自身**的 id |
| `confirmLabel` | 否 | 提交按钮文案，≤40（默认「提交」） |

字段侧：`ChoiceGroup.name` / `TextField.name`（1~40 字符）就是答案的字段名。

**提交语义**：`context = { ...Form.action.context, ...{字段 name: 答案} }`（字段答案覆盖同名基线键）。单选答案是字符串、多选是字符串数组、填空是字符串——**扁平键名，不嵌套**：`check_context` 只放行标量与字符串数组（§11.2），嵌套对象会被提交期拒绝。未作答的字段不进 `context`（模型看得到缺了哪些键）。

**与 §11.1 四条边界的关系**：

1. **不新增协议字段**：`Form` 只是 `action.context` 的又一个生产者；`ui_action` 载荷、幂等键、`turnId` 派生、revision 门控全部复用。
2. **幂等 / revision 门控不变**：键仍是 `surfaceId:componentId:revision:actionName`，`componentId` = `Form` 的 id ⇒ 同一修订、同一表单只执行一次。
3. **授权边界不变**：一次提交 = 一次 run，不因为"一次带上多个答案"而放大权限。
4. **可见记录不变**：仍落一条 `role=user` + `ui_action` 的结构化记录卡片（`A2uiActionRecord`）。

**渲染侧**：`ui/src/components/a2ui/components/form.tsx`。字段通过 React Context（`useA2uiFormField`）把 `name` 与当前答案注册给所在表单，因此字段可以放在 `Column` / `Card` 等排版容器里；字段在表单内不再渲染自己的确认按钮，也不走自己的 `action`。至少 1 个答案才可提交（与多选"空选择不给提交"一致），多字段时按钮旁显示「已答 n/m」；表单内 `TextField` 的 `maxLength` 钉在 200（= 提交期 `MAX_CONTEXT_VALUE_LEN`），避免用户打出提交期必然被拒的长度。

**门禁**：`ChoiceGroup.action` 因此从必填改为可选，"独立选择组必须有 action"改由 design-lint **L7** 守（见 `docs/design/2026-10-07-a2ui-design-lint-rules.md`）。

**仍属 experimental**：契约、前端单测与 lint 规则为 implemented；真实模型在一屏多问时是否改用 `Form`、以及真机点击观感，待用户验收。

## 参考

- A2UI 规范与参考实现：https://a2ui.org/ （v0.9.1 为 current，v1.0 为 candidate）
- Material 3 设计语言：https://m3.material.io/
- Material 3 Expressive 官方介绍：https://m3.material.io/blog/building-with-m3-expressive （14 个新/更新组件、弹簧动效、强调排版、35 形状库、丰富配色、7 条表达性战术；明确"不是 M4、不废弃 M3"）
- M3 动态取色算法库：https://www.npmjs.com/package/@material/material-color-utilities （HCT、色调板、scheme 变体，Apache 2.0）；可视化对照：https://material-foundation.github.io/material-theme-builder/
- Web 组件库生态现状（核查）：`material-components/material-components-web` 于 2025-01-13 归档；MDC-Android 维护模式、官方 Compose-first（https://m3.material.io/develop/android/mdc-android ）
- EdAgentOS AMNW 契约（迁移期参考）：`/Users/wuguirong/sourceCode/EdAgentOS/docs/contracts/amnw-surface-v2-draft.md`

### 核查说明（未决，实现前需再确认）

1. `@material/web` 的当前版本与维护状态，二手资料称其在 v1.0 后处于维护模式，**未从官方仓库直接核实**。
2. `@material/material-color-utilities` 在 npm 上的当前版本、体积与 ESM/CJS 形态；若构建期使用则只在 Node 侧依赖，不进前端 bundle。
3. A2UI catalog 的 `theme` 字段在 v0.9.1 中的确切 schema（属性名与约束），实现时以官方 schema 为准。
