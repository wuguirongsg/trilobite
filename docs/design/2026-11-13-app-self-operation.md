# Trilobite 应用内自操作实现设计

- 日期：2026-11-13
- 阶段：DESIGN
- 状态：**proposed**。本文是实现方案，尚未实施；不代表新工具已经可用或通过验收。
- 范围：工作区文档展示、主 Agent 会话编辑与提交、设置栏目与字段操作。
- 前置讨论：[能力缺口评估](../../.harness/registry/decisions/2026-11-10-app-control-coverage.md)。
- 既有设计：[自操作控制平面](2026-09-07-agent-self-operation-control-plane-design.md)。本文细化当前增量；旧文档中的自主消息 Outbox、后台抢占策略不作为本次实现依赖，也不在本次重建。
- 功能验收状态仍只以 `.harness/state/features.json` 为准；本次不新增功能承诺、不调整 Sprint、不修改 `passes`。
- 源码复审：[逐项审查结果](../testing/2026-11-13-app-self-operation-design-review.md)。S1 放映与 S2 工作表控制现标为 **planned/依赖接口扩展阻塞**，不能仅凭当前公开 API 开始承诺实现。

## 1. 目标与实施原则

让用户通过智能体完成以下可见操作：

1. 在工作区打开 PPT，进入应用内放映、跳到指定页、上一页/下一页，并可配合现有语音逐页讲解。
2. 打开 Excel，查询并切换不同工作表。
3. 进入 Agent 页面，选择会话，填写提示词，添加或移除附件，选择模型与思考档位，然后提交消息。
4. 打开设置栏目，查询可操作字段，填写设置，按该设置原有语义保存或立即生效，并回报真实结果。

这组能力提高智能体对自身工作环境的感知和执行反馈，使“打开文件—展示—解释—继续工作”形成闭环。首期围绕用户委托，不新增自主任务来源或自动给自己派任务的机制。

实现采用**少量按领域组织的工具 + 明确登记的内部动作 + 状态回读**。按钮与工具不需要一一对应；但每个动作仍须接入业务校验、权限、回执与验收。工具数量减少不等于业务适配可以省略。

优先复用现有 Host 动作账本、React bridge、Zustand store、Chat Run 和设置领域接口。内部功能调用稳定接口，不用坐标点击、OCR 或模拟键盘实现；不开放任意 JavaScript、任意 Tauri command 或任意配置 key。

## 2. 范围边界

### 2.1 本方案包含

| 领域 | 本期目标 | 完成的含义 |
|---|---|---|
| 导航 | 打开页面、工作区文件、设置栏目 | 对应界面已进入；文件展示就绪另行确认 |
| PPT | 查询页数、指定页展示、进入/退出应用内放映 | 当前页已可见，放映模式有实际状态 |
| Excel | 查询工作表、选择工作表 | 目标工作表已激活并完成展示 |
| Agent | 选择已有主会话、修改草稿和附件、调整会话模型/档位、提交 | 草稿可见，或消息已可靠入队/启动；不等同于 Agent 完成任务 |
| 设置 | 已登记字段的描述、暂存、保存、回读 | 按字段实际持久化与生效语义报告 |

### 2.2 单独评估或后置

- 完整复现 PowerPoint/WPS 的动画、转场、嵌入音视频、演讲者视图。
- 外部 WPS、PowerPoint、Excel 自动化；继续使用各自 MCP/桌面能力，不混入应用内动作处理器。
- 编辑 PPT 内容、修改单元格和公式。文件内容工具与展示控制分开演进。
- 新建/删除会话、操作 B/A 目标与任务、改变会话审批模式。
- 设置中心所有栏目一次性迁移、凭据录入自动化、任意服务安装或数据迁移。
- 长演示脚本引擎、自动翻页定时器、后台主动抢占界面、新的自主 Turn 队列。

“播放 PPT”首期明确表示应用内逐页放映。能力查询必须说明动画、媒体、原生全屏是否支持，不能以逐页展示冒充完整 Office 播放。

## 3. 当前实现基线（2026-11-13 源码核查）

以下“已有”仅表示代码存在，不替代原生验收或 `features.json` 状态。

| 模块 | 已有实现 | 本次缺口 |
|---|---|---|
| `sidecar/tlb_agent/tools/app_control.py` | `get_app_state`、`get_app_config`、`open_view`、`open_workspace_file`、`open_settings_tab` | 常驻应用工具需迁至按需包；新增领域接口、统一机器可读回执 |
| `src-tauri/src/app_control.rs` | AppAction、幂等键、TTL、动作账本、ack 和脱敏快照 | 当前动作描述均为 L0；新增动作策略、目标/版本条件、执行领取与恢复 |
| `ui/src/lib/appActions.ts` | 导航、打开文件、设置栏目、语音动作及当前 UI 状态上报 | 文档/编辑器/设置处理器；异步事件之间的资源顺序；细粒度状态 |
| `DocumentPreview.tsx` | `@file-viewer/react` 内嵌预览、加载失败回退、复制选区 | 没有绑定控制 ref；没有发布当前页、工作表和放映状态 |
| 本地预览器 3.1.2 声明 | React forwardRef 返回 `FileViewerHandle extends ViewerControllerHandle`；handle 声明 `getController/getViewState/applyViewState/subscribe`，`ViewerState` 有 `ready/viewState` | 通用 handle 订阅不代表 renderer 提供 sheet/放映控制；未见具名公开 sheet/放映命令 |
| `agentStore.ts` / `AgentPanel.tsx` | 按会话草稿、附件、待发队列、模型绑定与思考档位 UI | 发送/推理参数仍部分依赖 React 闭包；缺独立可调用的编辑器服务 |
| `components/agent/chatRunClient.ts` | `startChatRun` 生成 runId、提交 `/chat`、消费事件流 | 返回 Promise 要等事件流结束；不适合作为“发送动作”的完成边界 |
| `SettingsLlmTab.tsx` | 保存 profile、激活模型、重启 sidecar、连接检查 | 保存与激活需拆开；跨多个步骤可能部分成功，不能一概报告失败/成功 |
| `SettingsAppearanceTab.tsx` | 主题、语言等使用既有 store，有即时生效项 | 必须表达真实应用语义，不能给即时项虚构“尚未保存”状态 |
| `voice/app_tools.py` | 导航适配、稳定动作身份、提交未知不盲重发 | 新动作需逐阶段适配，固定语音轮次和 UI 目标，不搬入全量工具 |

本轮依据当前源码和本地安装包声明核查，未运行真实文档、模型或设置写入试验。

## 4. 架构与职责

```text
用户委托 → Agent / 语音工具适配器
                ↓ 类型化请求 + 可信调用上下文
          Host App Control
          校验、授权、幂等、目标、执行领取、审计
                ↓ 已接受动作
          React Action Bridge（应用级）
                ├─ Document Controller → 预览器
                ├─ Agent Editor Service → 草稿 / 会话绑定 / Chat Run
                └─ Settings Adapters → 既有 store / Host 领域保存接口
                ↓ 执行后状态 + receipt
          Host 账本 → 工具结果 / 用户可见结果
```

- **Sidecar**：提供窄工具与动态能力说明；绑定真实来源运行/语音轮次；不把模型自报的 `origin` 当作授权。
- **Host**：动作允许表、参数校验、授权和受保护字段规则为强制边界；持久化动作及业务提交引用。
- **Bridge**：领取动作，分派到明确 handler；在真正修改前重新检查目标与版本；回报结果。
- **领域服务**：与界面按钮共用相同校验、保存和提交逻辑；不从 DOM 反推业务状态。
- **组件**：展示领域状态，挂载时注册预览器句柄，卸载时撤销；不持有唯一的待发队列消费者。

不新建第二套 Chat Run 账本，也不把模型回复写入 AppAction 账本。AppAction 只记录“请求已提交至哪个运行/待发项”等操作事实。

## 5. 工具与能力发现

### 5.1 暴露策略：应用控制默认按需，不新增常驻工具

2026-11-13 根据用户对常驻工具过多的反馈修订：原稿约 13 个新增工具的拆法不再作为模型暴露方案。模型侧收敛为 4 个领域接口，**这 4 个也不常驻**；内部业务动作继续分别校验和实现。

主 Agent 复用现有常驻 `search_tools` / `load_tool_pack`，不再为应用控制增加专用常驻发现入口。系统工具包目录只提供短摘要；用户提出应用操作时，模型搜索并加载相关包，下一次模型调用才绑定该包 schema。

本轮源码确认的基础：

- `tools/registry.py` 当前把 `get_app_state/get_app_config/open_view/open_workspace_file/open_settings_tab` 五个工具放在 `ALWAYS_ON_EXTRA`，`tools/catalog.py` 的应用控制组也是 `kind=always_on`。实施时要同时改变实际注册与目录展示，不能只改徽标。
- `tools/tool_search.py` 已支持工具级检索，`research_agent.load_tool_pack` 已支持加载后重建工具集合及 `bind_tools`。
- `_set_request_tool_state` 的包集合以单次请求为作用域初始化；UI 的“已加载”历史展示不是跨请求授权或自动挂载依据。
- 语音走独立 `voice/read_tools.py` / `voice/react.py`，不能假设它已具备主 Agent 的动态加载机制。

现有五个工具的函数与 v1 Host API 保留兼容，**从主 Agent 的常驻注册中迁出**，按下表放进包。`get_app_state/get_app_config` 的旧工具别名仅在显式兼容路径中按需提供，正常新工具集合用 `app_inspect`，不重复绑定两套读取 schema。其他独立工具（如既有语音讲解）的常驻策略不在本次一并调整。

### 5.2 模型侧 4 个领域接口

| 新接口 | 主要操作 | 暴露时机 |
|---|---|---|
| `app_inspect(domain, query, target?)` | 当前状态、可用能力、设置字段描述、动作回执；按目标分页/限量读取 | 加载任一应用包时共享，按名称去重 |
| `document_control(action, page, include_text?)` | 指定页（带回该页文本）、进入/退出放映、上一页/下一页 | `app_control` |
| `agent_control(operation, target, params, preconditions)` | 选择会话、更新草稿/附件、配置模型/档位、提交 | 未实现；实施时再定是否单独成包 |
| `settings_control(operation, target, params, preconditions)` | 暂存、保存/应用、丢弃设置草稿 | 未实现；实施时再定是否单独成包 |

`operation` 使用严格枚举与分操作参数校验。例如 `select_sheet` 必须提供 `sheetId`，不能接受任意 renderer 方法名；`settings_control` 不接受任意配置 key。`app_inspect` 只允许当前已加载领域和调用方已提交动作的读取，不借共享工具读取未加载/未授权领域。

设置字段列表、可选模型、详细说明等由按需查询返回，不把全部设置字段和所有动作教程塞进常驻 prompt。分领域工具只发布已实施的操作；加载设置包不顺便带文档和会话操作 schema。

后文的 `stage_settings`、`select_agent_conversation` 等名字表示对应领域服务/操作，**不再是独立模型工具**；统一通过上述接口分派，回执与授权要求保持不变。

### 5.3 工具包划分

| 包 ID | 绑定的工具 | 用途 |
|---|---|---|
| `app_control` | `app_inspect`、原 `open_view/open_workspace_file/open_settings_tab`、`document_control` | 查看应用状态、打开页面 / 文件 / 设置栏目，以及文档翻页与放映 |

**2026-11-14 修订**：原拟议的 `app_navigation / app_document / app_agent / app_settings` 四包已合并为单一 `app_control`。四个包各自的 `app_inspect` 本是同一实例，目录里却会把这个工具列四遍，模型还要先判断该加载哪个；合并后一次加载拿到全部前台能力，包内工具不重复。旧 id 保留重定向（`resolve_pack_id`），加载时返回「已并入 `app_control`」的提示，避免历史对话或技能说明里的旧引用直接失效。`agent_control` / `settings_control` 尚未实现，实施时再决定是否单独成包——写操作的授权语义与只读查询不同，那时拆开有理由；仅仅"读状态"与"开页面"的差异不构成拆包理由。

`app_inspect` 在包注册层使用同一单例 BaseTool，不在多个包里分别构造不同说明/不同参数的同名实例；请求身份通过调用上下文获取，不写入共享可变闭包。装配时校验同名工具的 schema 与描述指纹，冲突即报错，不能依赖 `tools_for_packs` 当前“按名取首个”的行为掩盖差异。重复工具按名称与一致 schema 合并。未加载时，主 Agent 的应用控制 schema 数为 **0**；加载 `app_control` 一次增加 5 个（app_inspect / open_view / open_workspace_file / open_settings_tab / document_control），包内不重复。包 ID 以实际登记目录为准，模型不得凭猜测调用。

例如用户说“打开工作区的演示文稿并讲解前三页”：

```text
search_tools("Trilobite 工作区 PPT 放映 翻页")
  → 命中 app_control 的工具摘要
load_tool_pack("app_control")
  → 下一次模型请求绑定 app_inspect / open_workspace_file / document_control 等
打开文件 → 查询就绪与页数 → 指定页展示（回执带回该页文本）→ 语音讲解 → 下一页
```

“帮我生成 PPT”或讨论如何做演示不等于要求操作当前应用。应用包首期不参加关键词自动预加载。具体在包元数据登记 `auto_preload=false`，在 `_preloaded_pack_ids_for_tier` 选取前两个/前三个包之前统一过滤，所有自动挂载入口都复用该条件；只将包加入 `PACK_CATALOG` 并不足以实现这个承诺。关键词仍用于 `search_tools` 发现，不能因出现“Agent”“设置”“PPT”自动挂载。发现摘要需区分内容生成、外部软件控制与本应用操作。

### 5.4 加载生命周期与上下文预算

1. 首期复用当前请求内加载集合：同一用户请求的多步 ReAct 中保留所需包，避免每翻一页都重新加载；多领域任务可显式加载多个包。
2. 请求结束后按原请求作用域释放。下一次用户请求重新从默认集合开始；历史 `tool_pack_loaded`、结果卡片或压缩摘要不自动恢复应用包，也不恢复旧动作。
3. 首期不新增 `unload_tool_pack` 工具、不按“用户说完了”等启发式在执行中卸载。若未来长请求实测仍积累过多包，再独立设计卸载策略；不能卸载在途动作所需的回执处理器。
4. 工具 schema/说明按“本次请求已加载”集合生成和重绑；未加载工具不出现在传给模型的 tools 中，也不能靠伪造工具名直接执行。Host handler 与回执查询服务不因模型 schema 释放而停止。
5. 新请求要查旧动作时可重新加载对应包或导航包，通过稳定 actionId 查询；不因等待结果而永久钉住整套工具。
6. 详细能力说明在包内按需提供；不每轮重复追加全文，也不重写原始历史工具调用/结果配对。记录实际工具 schema token 估算量和说明增量，而非仅以工具数宣称节省。

这项按需加载是上下文组织方式，不是新的权限来源。包存在、加载成功、当前可用与获准执行分别检查；`registered/available/authorized` 的区分继续有效。

**首批应用包仅支持 full 档。** 以包元数据 `supported_tiers` 表达，并在 `load_tool_pack` 改变 loaded_ids 之前校验 tier、可装配工具及绑定能力；light/tiny 请求应用包要明确返回 unsupported，不能先说“已加载”再被 `_build_light_tools` 的 logic 白名单或 `_build_tiny_tools` 的固定集合过滤掉。未来开放低档位须同时改 loader/装配器/工具名白名单并验收。

“默认 schema 为 0”只指应用工具的 schema，不是目录/历史/状态文本为 0。当前 `build_pack_catalog` 会注入每包描述和工具摘要；应用包新增 `catalog_detail=summary`（或等价投影），默认每包仅一行 ID+用途，不展开工具名清单。完整工具说明通过 search/load 按需返回。分别记录默认目录增量、已加载 schema、包说明与历史开销的实际估算，不承诺未实测 token 数。

### 5.5 语音通道的分阶段接入

语音现有少量查询与导航先保持兼容，**不直接移除以致现有语音失效，也不把上述 4 个接口全部新增常驻**。主 Agent 的动态包与业务接口先验收，语音新增动作在有等价按需装配后再开放。

语音接入时为其提供仅限应用包的发现/加载适配，复用相同包元数据和 action handler；支持下一次模型请求重新绑定，加载集合绑定 voice session + turn，插话/新轮次释放，已提交动作仍可按原身份查回执。只加载必要领域，不扩为完整主工具目录。

如果语音该阶段尚不能重绑工具，就明确返回新应用操作未接入，不能为图省事把全量 schema 永久加进精简语音目录。旧五个语音应用工具的迁移另经原有导航/项目感知回归后进行，主 Agent 与语音分别统计常驻数量和 schema 开销。

### 5.6 内部动作名称

沿用现有 `navigation.open_view`、`workspace.open_file`、`settings.open_tab`、`voice.speak_text`，增量登记：

```text
document.go_to_page           document.start_presentation
document.stop_presentation   document.select_sheet
agent.select_conversation    agent.update_draft
agent.configure_conversation agent.submit_draft
settings.stage               settings.commit
settings.discard_draft
```

查询走只读接口，不为每次读取创建前台动作。设置写入只有已登记的 section/field 可以执行。

## 6. 协议、状态与执行语义

### 6.1 兼容演进

保留 v1 导航接口；新目标/并发校验使用 AppAction v2。不能只更新版本常量或放宽为一个全字段并集：三端使用按 `schemaVersion` 判别的 v1/v2 严格结构，各自校验必填字段、允许键和值；v1 不接受 v2 专属 target/preconditions，不丢弃未知字段。

Host 提供独立的协议能力查询入口，避免向旧版严格解析的 v1 状态快照强塞字段；新版 UI 启动时登记支持版本、动作集合和 UI epoch。登记缺失/旧 UI 一律按 v1 处理；旧 Host 无能力入口则只启用 v1，UI 未就绪不向其分发 v2。新 Host 对三端无共同版本的请求在入可执行队列前返回明确拒绝，不能让模型猜客户端版本。

新 Host+旧 UI、新 UI+旧 Host、旧 Sidecar+新 Host 及全部新版构成必测矩阵；未知版本、未知动作、畸形请求单条隔离，不让一个坏 pending 行阻止后续动作。UI parse/execute/ack 分别捕获并记录错误；可识别 actionId 的解析失败走兼容的 rejected/invalid_args 回执，无法识别的上报协议诊断，不吞异常。真正的旧 UI 无法被事后补 parser，防线是 Host 协商和分发前阻断。

v2 保留现有身份、TTL、幂等键与 receipt 结构，增加明确目标及前置条件：

```typescript
// 示例结构；各 action 的 target/args/preconditions 都须独立严格校验。
interface AppActionV2 {
  schemaVersion: 2;
  id: string;
  actionType: string;
  args: Record<string, unknown>;
  target: {
    uiInstanceId: string;
    projectId?: string;
    documentId?: string;
    conversationId?: string;
    settingsSection?: string;
  };
  preconditions: {
    revision?: number;
    draftRevision?: number;
    selectionRevision?: number;
    configRevision?: string;
  };
  // 沿用 sessionId/runId/origin/reason/visibility/幂等键/创建与过期时间。
}
```

`sessionId/runId` 表示来源，`target.conversationId` 表示被操作会话，不能混用。v1 顶层 `projectId` 保持；v2 项目真源只用 `target.projectId`，不再接受重复的顶层 projectId（两处同时出现也拒绝）。解码后规范化成同一个内部 projectId，既有打开文件的 stale 校验改为读取该规范值，不以覆盖优先级解决冲突。应用内文件始终绑定 **UI 工作区项目**；语音独立选择的代码项目不自动替换它。二者不一致时说明目标，要求通过已有明确工作区切换流程处理，不静默换根。

### 6.2 状态所有权

| 状态 | 所有者 | 版本/失效条件 |
|---|---|---|
| UI 实例 | 应用级 bridge | 每次加载新 `uiInstanceId`；旧动作不转交新实例执行 |
| 文档 | 挂载中的文档控制器 | `documentId` 每次加载生成；换文件、重载、内容变化使旧实例失效 |
| 草稿 | 现有会话 store | 文本/附件每次人工或工具变更递增 `draftRevision` |
| 模型选择 | 会话绑定服务 | `selectionRevision`；提交时冻结模型/推理参数 |
| 设置草稿 | 设置适配器/store | `draftId + revision`；绑定 section 与基线配置版本 |
| 有效配置 | 原领域存储 | 保存时比较 `configRevision`，成功后生成新版本 |
| 业务运行 | 既有 Chat Run | `runId` 和事件序列；继续原恢复语义 |

目标状态带 `observedAt`、实例 ID 与 revision。全局快照只给有界摘要；长草稿、完整字段描述通过明确领域读取获取，不自动读取其他项目/会话正文。上报是缓存，执行时的领域校验才是最终事实。

新增统一上报合并器：store 订阅只标记脏域，按有界间隔合并相同摘要，每次最多一个请求在途；后续状态覆盖待发摘要，携带 uiInstanceId+单调序号防旧响应覆盖新状态。切项目/文件/bridge epoch 等结构变化优先 flush，明确状态读取可等待最新采样。键入只在本地立即递增 draftRevision，不逐字发送全文或无界 HTTP；动作回执直接携带执行后 revision，不依赖延迟上报完成确认。

### 6.3 回执与业务状态分开

沿用 `accepted/completed/rejected/needs_user/expired/failed`：

- `accepted`：Host 已收件，UI 尚未确认。
- `completed`：**该动作**已达成。例如消息可靠进入待发队列，并非模型已经回答。
- 提交超时或网络断开：返回 `actionId`、最后已知 receipt、`executionKnown=false`，查同一 ID；超时不自动证明失败。

业务状态放在 `result`：

```json
{
  "status": "completed",
  "code": "ok",
  "result": {
    "effect": "message_queued",
    "conversationId": "conv-1",
    "submissionId": "submission-1",
    "queueItemId": "pending-1",
    "runId": null
  }
}
```

补充统一错误码：`unsupported`、`not_ready`、`revision_conflict`、`busy`、`user_interrupted`、`partial_failure`；Rust/Python/TypeScript 按版本同步更新。`executionKnown` 位于新工具的 JSON 返回 envelope，**不是**往 v1 AppActionReceipt 顶层加字段；v1 receipt 序列化保留原键和错误码，不能让新错误枚举破坏旧客户端。未知业务执行结果用显式字段表达，不把它伪装为可重试失败。

### 6.4 执行领取、顺序与重复请求

1. 主 Agent 以**运行循环注入的** runId+toolCallId（加动作参数指纹）生成确定 actionId/幂等键，不再在每次调用里重新 uuid4。注意工具签名里既没有 runId 也没有 toolCallId，必须由执行器在调用前把它们写入请求级上下文，工具再从中读取；没有注入时（语音通道、直接调用）退化为随机 ID 并显式标注来源，不假装具备幂等性。在**原 Chat Run 事件账本**追加并确认持久化 `app_action_intent`（来源、原请求版本/时间、actionId、幂等键、目标、payload 指纹及参数事件引用），之后才 POST Host；写意图失败不提交、也不假装已经记账。**实测普通 `/chat` 没有可追加的运行账本**（`RunTraceRecorder` 只在结束时写一份摘要），只有 companion 通道有 sqlite 事件账本，因此落点按通道分派：companion 追加 `ChatRunStore` 事件，普通对话写 scratch 下按 `run_id` 分文件的 append-only JSONL 并 fsync，两条通道都不新建数据库或表。重启后的恢复仅按原记录查询同一 ID，不从摘要重造动作、自动恢复或换 ID 发送；内容相同但独立的两次用户调用有不同 toolCallId，不能误去重。
   主 Agent 工具返回 JSON envelope，无论 accepted/终态/POST 异常都包含 actionId、receipt 或其缺失原因、executionKnown 和禁止盲重发提示。POST/轮询异常先查同 ID；Host 查无记录也不据此证明网络请求从未到达，不自动重发。旧纯文本 `_format_receipt` 仅保留兼容展示，不再作为新工具唯一结果。语音沿用其原身份/回执范式并分别验收。
2. Host 在既有动作表中增加领取 owner、UI epoch 与执行阶段字段，以原子领取防止事件重复、轮询与重载消费者竞态。公开 receipt 在执行期间仍为 `accepted`。
3. Bridge 在副作用前检查 TTL、目标实例、revision 和取消标记。当前恢复 pending 循环逐项 await，而实时事件以 void handleAction 并发启动：既没有统一全局串行，也没有可靠资源锁。统一两种入口进入同一资源调度器：页面切换/文档展示按前台展示资源排序，草稿按 conversationId，设置按 section，语音按播放通道；多资源按固定顺序领取。加载、重启等可冲突动作声明占用范围；明确依赖额外绑定来源运行的前一步 actionId，不把来源运行全部工具一概串行。独立只读查询可并行，长语音不占用无关草稿/设置资源；用户导航/接管可取消相关语音和旧后续动作。
4. 同一运行有依赖的动作按序等待，例如翻页完成→播报完成→下一页。旧流程中异步事件监听不能单凭“收到事件的顺序”保证执行顺序。
5. 文档操作优先使用“去第 N 页”“选 sheet X”等绝对目标。用户说“下一页”时根据已读页码计算目标，并附 revision；冲突后重新读取，不盲目再加一页。
6. 发送使用确定的 `submissionId/messageId/turnId/runId`；保存使用确定的提交 ID/配置版本。重复 ack 丢失时从业务系统核对，不能新建第二个运行或重复保存。

新增领取/恢复列的数据库迁移见第 12 节，不能仅改 CREATE TABLE IF NOT EXISTS；旧 accepted 行不能因加列而被默认为可重放。

**不承诺跨进程通用 exactly-once。** UI 执行后未 ack 的窗口必须按业务恢复：可读状态可核对，发送查固定 run/提交引用，设置查提交版本；无法确认则保留 unknown 并停止依赖动作。执行租约超时本身不是重新执行的许可。

### 6.5 取消、人工接管与重启

- 复用原运行取消/语音插话信号。尚未开始的动作由 Host 标记不可执行，前端在执行前复查；已开始动作尽力取消，已产生效果如实回报。
- 文档中切页不撤销已播放语音；消息已提交不能因调用方停止等待而撤销；保存不能笼统用 Git 回退。
- 人工切页、编辑草稿/设置、换会话均更新版本；后续旧动作冲突后停止，不能继续覆盖。
- 新 v2 前台动作绑定 UI epoch，重载后不自动执行旧动作；保留查询/核对。恢复出的待发项沿用现有 `restored=true`、不自动发送规则。
- 前端未连接或目标未挂载返回不可用，不将可执行回调持久化，也不把旧页面指针复用到新页面。

## 7. 文档控制设计

### 7.1 控制器与状态

在 `DocumentPreview` 给 `FileViewer` 绑定 typed ref，通过应用级文档控制器注册当前实例，并发布：

```typescript
interface DocumentState {
  documentId: string;
  projectId: string;
  relativePath: string;
  revision: number;
  status: "loading" | "ready" | "failed" | "unsupported";
  page: number | null;       // 对外统一从 1 开始
  pageCount: number | null;
  sheets: { id: string; name: string; selectable: boolean }[];
  activeSheetId: string | null;
  presentation: { active: boolean; fullscreen: boolean };
  capabilities: string[];
}
```

这是一份**目标领域状态**，并非当前预览库已经能提供的字段。sheets/activeSheetId/presentation 在已安装 3.1.2 的公开控制声明中没有相应具名命令/字段；接口扩展前为 unknown/unsupported，不能构造假值或仅凭 DOM 显示推定可控。

外部工具不接触底层 `extra` 字段。首期也不把未声明语义的 extra 当稳定私有控制协议；适配器只归一化已明确验证的字段。sheet ID 仅在当前 documentId 有效。

S0 要补的生命周期不止 ref：以 projectId+relativePath+加载代数标识实例，从读字节开始区分 generation；迟到的整文件 buffer、挂载、加载失败和卸载都校验所属 generation。现有 key={relativePath} 改为能隔离跨项目同路径/重载的实例键；整个 buffer 读取方式暂不改为流式，但必须清理旧资源并拒绝旧回调。接入 ViewerState.ready/loading/error 与 viewState；ready 仅是查看器级信号，指定页/虚拟化工作表是否可见仍需 renderer 的就绪/确认契约。卸载撤销控制器。

### 7.2 依赖接口决策与进入条件

源码与导出声明已经表明：当前没有具名公开的开始/退出放映、枚举/激活工作表控制面。不能把这仅写成“运行时再看看”的普通风险，也不能从存在任意 extra 推出上述操作可用。

**当前决策：S1 放映与 S2 工作表为 planned/依赖接口扩展阻塞。** S0 先独立验证公开 page 控制和 ready/lifecycle，再形成依赖扩展方案，优先上游公开 API 补丁或可维护的受控依赖补丁，明确读状态/发命令/确认完成/卸载的类型契约。补丁、依赖版本及契约验证通过后才能解除对应切片阻塞；不默认升级、不自动引入 fork。

允许现有公开页码 API 已验证的部分单独推进，但不能将“翻页可用”当“放映/选 sheet 可用”。当前不采纳未声明 extra 私有语义，也不采用私有 DOM/CSS 点击。若未来决定接受私有契约，须另记明确决策、锁定实现路径/版本并加契约验证，不在这里默认批准。

React handle 的准确入口是 FileViewerHandle，其继承的 ViewerControllerHandle 声明 getController/getViewState/applyViewState/subscribe。subscribe 回调接收 ViewerState（含可选 viewState），不是 FileViewerViewStateProvider.subscribe 的独立 viewState change 事件签名。两层订阅不可混用，也不能以 handle.subscribe 存在证明 renderer 的命令已支持。

**S0-3 实测结论（核对本地安装的 3.1.2 包声明，非推测）**：上面的判断成立——`FileViewerViewState` 只有 page/pageCount/scale/zoom/rotation/scroll/navigation/extra，没有 sheet 字段；`@file-viewer/renderer-spreadsheet` 只导出渲染函数与表格辅助函数，没有选表命令；`@file-viewer/renderer-pptx` 只导出渲染函数与 `presentationRendererDefinition`，`presentation.slideshow.start/exit` 仅是渲染器内置按钮的文案 key，模型无法触达。控制面因此固化为 `ui/src/lib/documentControl.ts` 的 `DOCUMENT_CAPABILITIES = { page: true, sheet: false, presentation: false }`；上游补齐接口后只改这一处常量并补测试即可解除阻塞，不在别处散落判断。已落地的能力：handle 绑定与就绪/页号发布、`subscribe` 驱动的 revision（人工翻页也递增）、`applyViewState` 返回值到页确认、未挂载/越界/版本冲突的明确错误码。

### 7.3 放映与就绪

- 先提供应用窗口内单页放映，退出后恢复原预览入口。放映层仍归当前文档实例，不复制一套文档状态。
- 原生全屏作为独立能力：若 WebView 需要用户手势或平台不允许，返回 `fullscreen=false` 及原因；不能把铺满容器当作原生全屏。
- `workspace.open_file` 原有完成语义保持。要讲解须再取得该文档 `ready`，到页确认以 `applyViewState` 的返回值为准（它返回应用后的状态）；定时等待两帧不作为可靠加载证明，也不必额外等一个未必存在的「渲染器就绪事件」。
- 上下边界、无效页码、隐藏/不可选工作表明确返回结果；不循环到第一页，不默认换到相似名称。
- 文档控制只改变展示；分析正文继续复用 `read_pptx/read_excel` 等内容工具，并绑定相同项目/文件版本。读到正文不等于屏幕已显示。

### 7.4 与语音配合

复用已有 `speak_text` 和实际播放回执：打开→等就绪→去指定页并确认→讲解并确认播完→下一页。首期不增加演讲脚本执行器。

页面切换、插话、语音失败或播放结果未知后停止后续翻页。语音适配器使用原 voice session/turn 身份和既有播放器；本方案不把主 Agent 语音动作强行替换进机器人通道。

## 8. Agent 会话控制设计

### 8.1 抽取共享编辑器服务

新增小型 `agentEditor` 服务，供 `AgentPanel` 按钮和动作处理器共同调用：草稿变更、附件处理、会话模型配置、提交校验与待发队列消费。既有草稿/队列仍存在 `agentStore`，不建第二份输入框状态。

只支持已有主 Agent 会话。Host 核验会话存在、owner、项目范围；不能把 B/A 记录当普通会话发送。`select_agent_conversation` 只改变当前选中项，不迁移会话数据或修改其绑定。

已有草稿保持在各自会话 bucket；工具变更当前非空草稿必须携带用户授权的修改意图和精确 revision。默认追加附件；替换文本要明确指定 `replace`，不因打开 Agent 页面而清空草稿。

### 8.2 附件

- 工具接受当前授权工作区相对路径或已上传资源 ID，不接受任意绝对路径或 URL 当本地附件。
- Host 解析真实路径并复用路径、符号链接、大小/数量、格式检查；返回 opaque 附件引用。跨项目附件只有在明确授权并由原资源边界解析后才能扩展。
- 添加时验证，提交时再次确认可读性与文件版本；必要时复用导入资源快照固定内容。附件变动导致草稿 revision 改变，不能悄悄替换待发送内容。
- 重复同一动作不重复附加；用户明确添加两次时按现有附件去重规则反馈。
- 状态仅返回名称、类型、大小、引用和错误，不自动读取附件正文或扩大模型上下文。

### 8.3 模型与思考档位

会话配置复用 `ConversationLlmOverride` / `api.setConvLlm`。读取实际 provider、model 能力和凭据可用状态，返回该模型允许的 efforts；不能只以 TypeScript 枚举判断档位可用。

选择快照包含模型、base URL 的既有配置引用、推理参数和 `selectionRevision`。切换不修改已开始运行；后续提交按快照执行。模型不支持档位时拒绝并列出合法选项，不静默降档。

`provider_default` 表示使用该 provider 默认。解除会话绑定须显式 `inherit_global`；不用 `null` 同时表示“不修改”和“恢复全局”。该功能不重启 sidecar，也不借机更改全局模型配置。

### 8.4 提交与队列

抽取 `startChatRun` 的“准备并获得服务端受理”和“后台消费事件流”两个阶段。新增调用返回提交句柄，原 UI 可继续等待整段流以保持交互行为；动作 handler 只等待受理阶段。

提交步骤：

1. 验证会话、草稿/选择版本、在线和凭据状态、附件以及既有发送规则。离线时仍允许编辑草稿，提交返回 `not_ready`。
2. 原子冻结文本、附件和推理选择，分配确定提交 ID 与运行身份；不先清空草稿再尝试网络提交。
3. 空闲时提交既有 `/chat`；服务端确认后返回 `effect=message_started, runId=...`，事件流由原客户端持续消费。
4. 忙时默认进入原待发队列，返回 `effect=message_queued, queueItemId=...`；可选 `busy_policy=reject`。本期不提供隐式中断当前运行。
5. 草稿清理必须比较原 revision；提交期间用户新增内容保留。入队失败/队列满不清草稿、不静默挤掉旧待发项。

现有 PendingSend 只有文本、附件等字段，需增量补齐提交 ID、冻结的模型/推理选择、来源与业务关联。旧项兼容读取；恢复项不自动发送。队列消费者提升到应用级并保持每会话单消费者，切出 Agent 页不会卡住已受理项。

若提交来源就是当前活跃会话的运行，返回排队结果后让本轮结束；**禁止等待新一轮回复形成自等待**。当前动作只提交一次，不轮询新运行直至终态。运行间主动任务循环、自动链式发送和自主续跑沿既有系统处理，不因本工具存在而自动启用。

服务端是否已接受的网络窗口通过固定 `runId` 查询原 Chat Run；服务端发现同 runId 不同 payload 必须拒绝。此关联需在实施阶段验证现有准入行为，缺失则在原运行账本增量补齐，不仅靠前端 `seen` 集合去重。

## 9. 设置控制设计

### 9.1 字段描述与适配器

只登记接入完成的字段；每个字段有 `section/key/type/options/range/scope/sensitivity/applyMode`，section 有读取、校验、暂存、保存、丢弃和结果回读接口。Host 的字段与权限允许表独立校验，不能依赖前端隐藏表单。

`applyMode` 区分：

- `immediate`：原界面修改即生效，如主题/语言。Agent 的 stage 只是工具草稿；commit 时一次调用原 store 并立即生效。原人工控件行为保持。
- `save`：先编辑草稿，commit 持久化；未 commit 前不能声称已更改配置。
- `activate`：保存 profile 不等于激活；激活另带显式意图。
- `restart_required`：报告已保存、尚待重启的状态；不擅自重启。

### 9.2 草稿、并发与用户可见性

设置页与动作共享同一 section 草稿及版本，不创建工具私有表单与 UI 表单双真源。首批只迁移接入组，其他组件局部状态保持原状。

`stage_settings` 返回 `draftId/revision/baseConfigRevision/changes/validation`，并让对应字段显示暂存值。即时项的暂存值放在明确的待应用区，不将旧控件即时生效语义改成隐形延迟。未打开设置页时状态仍存在，导航不自动保存。

人工修改使草稿版本变化；保存时同时核对草稿版本和配置基线。同 section 有冲突则停止，不覆盖；跨 section 不提供虚假的全局原子事务。每次 commit 只处理一个领域可保证的一致保存单元，返回各步骤结果。

### 9.3 首批字段与后续覆盖

| 批次 | 字段范围 | 约束 |
|---|---|---|
| 首批 A | `appearance.theme`、`appearance.locale` | 使用现有主题/语言选项；不顺带下载字体或调整其他开关 |
| 首批 B | 既有 LLM profile 的 model、reasoning effort、max output tokens、temperature、context window | 复用原校验；限定已登记 provider 与既有端点；不自动补 Key |
| 首批 C | 已配置模型 profile 的全局激活 | 单独处理重启和运行中行为，通过验证后再开放 |
| 后续 | 搜索、语音、工具等各组非敏感字段 | 按组接入并验收；未登记字段保持只读/不可用 |

API Key、Host Token、Keychain 边界、审批策略、监督/评测/晋升与回退规则不作为普通 settings 字段开放。端点变更会改变数据发送目的地，首批不通过普通 model 字段隐式写入；需要时另设有影响说明的动作。

### 9.4 保存、激活与 sidecar 重启

当前 `saveProfile(activate)` **已经用参数区分保存和激活**，不是缺少这个分支。实际缺口是返回 void、捕获错误后只更新界面反馈，激活分支仍串行保存→激活→重启→ping，领域调用方拿不到哪一步已成功。S5 先抽取可调用的返回契约：包含提交/配置版本、saved、activated、restartRequired、runtimeReady、failedStep 和可回查引用；错误也返回已提交事实。UI 继续把该结果翻译为原反馈，工具使用结构化结果。S6 再接安全激活/重启，不在 S5 偷提前开放。持久化成功但后续失败是部分成功，不能重新跑整串流程。

首批只支持 profile 保存；全局激活在后续切片接入：

1. 先展示修改范围和可能中断运行的影响，使用现有用户授权/审批；已有明确授权无需逐字段再次确认。
2. 有活动运行时返回 `busy` 和可执行建议，不从当前 sidecar 工具调用中重启自身，也不先写有效配置再拒绝重启。
3. UI 中具备授权的用户在空闲时可激活并重启。若要由 Agent 发起，则在 Host 持久化一次明确的激活请求，仅在来源运行终态、运行集空闲且配置版本仍匹配后执行；重启结果由 Host 可查询，不依赖旧 sidecar 存活。
4. 该延后激活是一次性操作，不是自动恢复任务。过期、取消、应用重启或版本冲突后不自动执行。

若延后激活切片尚未完成，工具明确返回 `unsupported/busy`，保存后由用户从原界面激活，不能宣称已完成全局切换。

## 10. 授权、审计与来源

首期只执行用户委托的前台操作，维持后台不抢界面原则。调用上下文由运行框架绑定；模型参数不能伪造用户批准、目标 owner 或风险等级。

| 操作 | 执行规则 |
|---|---|
| 导航、翻页、选工作表、非敏感查询 | 在当前用户委托范围内执行，保护未保存状态 |
| 草稿、附件、会话模型修改 | 明确目标与版本；沿用用户任务授权，不逐按钮重复询问 |
| 发送消息 | 必须有提交意图；“帮我填一下，先别发”只 stage，不能推定发送权限 |
| 普通设置保存 | 明确授权的字段范围及保存意图，复用原校验和审批语义 |
| 全局激活/重启 | 说明影响、确认已有授权、空闲执行；不杀死当前来源运行 |
| 凭据与不可变边界 | 普通动作拒绝，保留原受保护入口 |

不把新动作全标成现有 L0；Host 描述增加 effect 类别与授权策略，风险由 Host 计算。普通内部配置修改不据此新建“每字段人工审批”流程。

复用现有审计记录 actionId、来源运行、目标引用、revision、授权决策、业务提交引用与结果。动作账本的待执行请求可能含必要的草稿文本，按既有本地数据边界保存；动作状态查询与审计展示只回必要摘要或业务引用，不反射完整请求。终态后按保留策略去除不再需要的正文，但保留 payload 指纹与提交引用用于去重。密钥、认证头、原始隐私附件不进入工具日志，设置变更 diff 仅含允许展示字段。

## 11. 实施切片与退出条件

以下为建议实施顺序，**未转入 PLAN/BUILD，也未写入新的 feature 条目**。每片交付后再进入下一片，不以全套接口先铺空壳。

| 切片 | 内容 | 退出条件 |
|---|---|---|
| S0 | 动作句柄持久化/JSON回执、v1/v2协商与迁移、按需包硬排除/full档准入、预览器生命周期与接口缺口决策 | 主Agent可在失败/重启后查同ID；新旧三端无静默accepted；默认不预加载且低档不假报加载；旧目录测试迁移通过；文档缺失控制面有明确补丁方案 |
| S1（planned/blocked） | PPT 指定页、应用内放映、真实状态、语音接续；先通过对应依赖公开控制契约 | 真文件三页连续讲解；实际ready/播完才翻页，人工切页/插话后旧流程停止；缺接口不得以模拟成功退出 |
| S2（planned/blocked） | Excel 工作表列表与选择；先通过对应依赖公开控制契约 | 多 sheet 真文件可切换；重复/隐藏标签、切文件竞态与复制回归通过；缺接口不能转DOM点击验收 |
| S3 | 主 Agent 会话选择、草稿与附件、会话模型/档位 | 所填即所见，用户草稿不丢，模型合法档位/会话隔离通过 |
| S4 | 提交受理与事件流分离、忙时队列、幂等与恢复 | 一次消息一次受理；切页后可推进，重载恢复不自动发送，无自等待 |
| S5 | 设置首批 A/B，领域草稿和版本保存 | 主题/语言与 profile 保存可见可核对；即时/保存语义、并发冲突明确 |
| S6 | 全局激活与安全重启，再逐组扩设置 | 在途运行不被误杀；Host 可回查保存/激活/健康结果，失败不重放 |

各切片通过后，再按第 5.5 节为语音接入已验收的领域包；共用业务服务，保持 voice 身份、插话与审批。没有动态装配验收前不增加全量常驻工具，不恢复已撤回的全量语音工具方案。

复杂度判断：文档基本控制、编辑器抽取和发送受理各为中等增量；设置全面覆盖、全局激活恢复复杂度较高。S0 验证前不承诺精确工期；若预览器缺关键 API，应先调整 S1/S2 的实现方案，不把完整 Office 兼容塞入原切片。

## 12. 预计改动文件

| 文件/模块 | 改动目的 |
|---|---|
| `src-tauri/src/app_control.rs` | 按版本严格结构、协商/登记、v2目标、领取/恢复；descriptor作为动作描述单一真源，supportedActions由其投影，不再手写第二份动作表 |
| 原 app_actions 数据库初始化/迁移入口 | 事务内检查 schema 元数据/PRAGMA，拟增 claim_owner TEXT NULL、ui_epoch TEXT NULL、execution_phase TEXT NOT NULL DEFAULT 'legacy'、business_ref_json TEXT NULL；幂等升级，旧行按legacy处理，未知状态不重放/单独隔离，失败回滚，不重建/清空账本 |
| `src-tauri/src/host_api.rs` 及现有领域命令 | 接查询路由、会话/附件/设置权限检查；全局激活的 Host 协调后置 |
| `sidecar/tlb_agent/core/app_control.py`、`ui/src/lib/appControl.ts` | 三端协议与错误码对齐、兼容测试 |
| `sidecar/tlb_agent/core/host_client.py` | 结构化动作查询、状态和能力读取 |
| `sidecar/tlb_agent/tools/app_control.py`、`tools/tool_packs.py`、`tools/tool_search.py`、`tools/catalog.py`、`tools/registry.py` | 4 个领域接口与应用包元数据；迁出五个常驻工具；保留兼容导出与搜索可发现性 |
| `sidecar/tlb_agent/agents/research_agent.py` | 复用请求级加载和重绑；应用包不宽泛自动预加载，不从历史标记恢复 |
| `ui/src/lib/appActions.ts` | 调用领域处理器、应用级生命周期、资源内顺序与取消 |
| `ui/src/lib/appControl/`（按切片新增小模块） | `documentController`、`agentEditor`、设置描述与组适配器；避免一个巨大 switch |
| `ui/src/components/workspace/DocumentPreview.tsx` | ref、就绪事件、实例注册、页码/sheet/放映回读 |
| `ui/src/stores/agentStore.ts`、`AgentPanel.tsx` | 草稿版本、模型选择同步；按钮复用服务 |
| `ui/src/components/agent/chatRunClient.ts`、`pendingSends.ts` | 受理与消费分离、稳定业务 ID、推理快照、单消费者与恢复 |
| 原 Chat Run 准入/账本模块 | 工具POST前持久化app_action_intent及参数引用；按固定runId/payload核对受理，不新建账本 |
| `SettingsLlmTab.tsx`、`SettingsAppearanceTab.tsx` 及原 store | 只抽取当前接入组的共享草稿/保存逻辑；其余栏目保持原实现 |
| `sidecar/tlb_agent/voice/app_tools.py`、`voice/read_tools.py`、`voice/react.py` | 后续按 turn 接应用领域包并重绑；现有导航兼容，不复制领域逻辑 |

具体新文件名在对应切片开始时按现有结构确定；不为本设计提前创建空目录或未用抽象。

## 13. 验证矩阵

协议与正确性验证应覆盖真实风险，不以 schema 镜像测试替代端到端：

| 场景 | 必须验证的结果 |
|---|---|
| 新旧协议混用 | 新Host+旧UI、新UI+旧Host、旧Sidecar+新Host、全新版均验；不兼容分发前拒绝，解析错不留静默accepted，坏行不阻塞后续 |
| 迁移与身份恢复 | 旧库/重复迁移/旧accepted/执行中崩溃不丢历史不重放；POST前意图持久化，断线/重启能取原actionId |
| 串行/并发与上报 | 恢复与实时同一领取/资源调度；长语音不阻塞无关查询和草稿；高频输入合并上报，执行仍立即校验最新版本 |
| 默认请求无应用任务 | 实际 bind_tools 无五个旧应用工具和四个新接口；仅发现目录短摘要 |
| 搜索与加载文档包 | 能通过任务用语发现；下一次请求只新增该包 3 个工具，重复加载幂等；设置/Agent 写工具不混入 |
| 多领域/新请求/历史恢复 | 共享 schema 去重；同请求可接续，后续无关请求不继承应用包；历史加载标记不触发挂载 |
| 按需后权限与开销 | 未加载的伪造工具调用被拒绝，已加载仍受 Host 校验；分别记录实际 schema/说明 token 估算 |
| 语音兼容与后续加载 | 原导航/项目感知不退化；新增领域仅在按需重绑通过后开放；插话清除加载状态不重发已提交动作 |
| 同一动作重复送达/轮询与事件竞态 | 只执行一次，回同一结果；相同 key 不同 payload 被拒绝 |
| 动作执行后 ack 丢失 | 通过文档状态/固定 runId/设置提交版本核对，不盲目重发 |
| 换文件、项目、会话、UI 重载 | 旧目标失效；同路径重新打开也不会继承旧 documentId |
| 用户同时编辑草稿或设置 | revision 冲突；原用户内容和新增输入保留 |
| PPT 三页讲解、人工翻页与插话 | 页面就绪后开讲；实际播完后翻页；接管后不继续旧步骤 |
| 真实多工作表文件 | 页签顺序/重名/隐藏项处理明确；选择与实际展示一致 |
| 离线/无凭据 | 可以填写草稿；发送失败不清空、不假报运行已启动 |
| 忙会话提交、队列满、切出页面 | 正确入队或拒绝；不丢项、不静默挤出；应用级消费者继续 |
| 当前运行向自身会话提交 | 快速返回 queued，不等下一轮完成；不递归生成后续提交 |
| 队列后模型被人工修改 | 原待发项按冻结选择执行；不偷偷随新全局值漂移 |
| 发送受理后断线/重启 | 可查固定 runId；不产生第二次 `/chat` 副作用；恢复项不自动重发 |
| profile 保存成功、激活或 ping 失败 | 返回步骤结果；已保存不谎报未保存，不重试整串 |
| 活动运行中全局切换 | 不误杀调用方、不先改有效配置；按支持能力 busy/明确延后 |
| 路径逃逸/跨 owner/凭据字段/任意动作 | Host 拒绝，审计脱敏，拒绝也有可查询结果 |

必须迁移而非跳过 `test_tools_catalog.py` 对 app_control kind=always_on、五个旧工具及badge的旧断言；替换为按需目录、默认工具集合、显式加载和兼容导出断言。共享 app_inspect 同实例/同schema、应用包不预加载、full/light/tiny真实装配与返回一致、原应用导航/授权和其他包不退化均是S0验收。

测试层次：领域单元与跨端契约 → Sidecar/Host/Bridge 集成 → 真实 Tauri 文件/界面 → 真实模型和语音多步执行。涉及 Rust 路由或 sidecar 改动的验收必须完整加载新 Host/sidecar/UI，不能只刷新前端。

记录打开至 ready、动作执行、语音生成/播放、提交受理等阶段耗时与结果；验收中不得把“收件”“业务受理”“实际展示/播放完成”合并成一个成功指标。基础页面导航、草稿、原设置保存、附件与文件复制都需回归。

## 14. 实施前仍需验证的事项

1. 预览器具名控制面缺失已确认；S0 要验证可用的页码/就绪能力并产出接口扩展，S1/S2 解除阻塞前必须有依赖契约与实现证据。
2. 现有 Chat Run 对同 runId 重复提交及 payload 冲突的准入行为（S4）。
3. 设置有效配置的版本/提交引用能否复用，哪些保存单元具备原子性（S5）。
4. 全局模型激活能否由 Host 在来源运行结束后安全执行并查询健康状态（S6）。
5. **已实测（S0-1）**：事件账本同步落盘成立——`ChatRunSupervisor.append_event` 用 sqlite 上下文管理器写入并提交，返回即已落库，可用于"先写意图再 POST"。
6. **已实测（S0-1）**：工具直接取 runId/toolCallId 不成立——LangChain 工具签名里只有业务参数。已改为执行器在调用前注入请求级上下文，工具据此派生 uuid5 身份的 actionId；无注入时标 `idSource=random`。

这些是明确的技术验证项。当前设计可供排期和逐片实现；在验证前不把待定能力展示为已支持，也不把文档完成当成功能交付。
