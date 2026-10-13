# 在 Trilobite 内构建「可即时运行的应用」——能力缺口评估

- **状态**：Proposed（第 2 版：纳入 DeepSeek Harness 参考基准、权限决策与边界表述纠正）。本轮仍未改运行代码、未改 `features.json`、未切 Sprint、未安装任何依赖。
- **日期**：2026-10-13
- **触发**：用户提问——能否在当前项目下构建"有前端界面 + 后端逻辑、构建完即可运行、不需要重启当前软件"的应用（例：用户与 Agent 对弈的围棋、财务记账），以**独立界面/独立窗口**呈现而非对话内 A2UI；并问是否需要引入 PocketBase。第 2 版追加：用户点名参考 **DeepSeek Harness** 的插件管理与热插拔机制，并明确**允许**应用申请展示与数据读写之外的能力。
- **关联**：`docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md`（A2UI 定位）、`docs/design/2026-10-12-chromium-browser-migration.md`（独立窗口先例）、`skills/self-evolution`（可自改边界）、`.harness/state/features.json`（`feat-a2ui-l3-continuous` = deferred）、外部参考：`deepseek-ai/deepseek-harness`。

## 0. 结论摘要

1. **A2UI 不是"能力不足的应用运行时"，它是对话内的受控展示层协议。** 它刻意不让模型写 HTML/CSS/JS、不留驻、不带自己的状态与服务端；用它做围棋或记账是"走错轴"，缺的不是再加几个组件。
2. **现有代码已具备 4 件半构件**：多窗口、单根前端协议托管、Vite 构建链、项目级 SQLite 数据层。**缺 3 件**：应用作为一等实体、通用应用窗口 + 权限绑定、应用↔Agent 双向通道与后端进程模型。
3. **缺口大部分落在 Rust Host 层。** 它**不属于"本地代际自进化"的范围**（那种热切换的 `self/` 副本），所以不能靠热插拔自改；但在**本项目源码里作为正式功能开发是可以的**——前提是用户批准，并走需求 → 任务 → 验证 → 提交的正式路径。上一版把这点写成"Agent 不得修改"是**表述过头**，此处纠正。**监督层本身（凭据、代际指针、评测基线、回退实现、授权边界）仍不可由应用或插件替换。**
4. **不建议现在引入 PocketBase**：数据层已有等价物（含 `user`/`agent` 表级所有权），PocketBase 会带来第二套数据权威、第二套权限模型与第二个本地 HTTP 服务。
5. **"无需重启"可以达成，但分叉在后端形态**：纯静态前端 + 既有数据命令 → 免重启（协议层每请求读盘）；在 sidecar 里新增后端路由 → 必须重启 sidecar（不重启 Trilobite 壳，但会中断当前 run）。
6. **参考基准（第 2 版新增）**：DSH 在"清单驱动装配、生命周期状态机、effect 式资源回收、权限分档、客户端 rev 热替换、UI slot"上已有成熟机制，**机制层面值得借鉴**；但它是单进程、且内核本身可被 patch 覆盖的形态——Trilobite 必须反过来：**应用层可插件化，监督层不可插件化**（见 §5、§7）。
7. **权限决策（用户已确认）**：应用**允许**申请展示与数据读写之外的能力（网络、shell、外部副作用）。设计后果是必须补齐"能力声明 → 授予 → 运行时审批 → 审计 → 撤销"整套，**而不是把开关一开**；采纳方向是**档位化 + fail-closed + 凭据不经应用**（见 §5、§7）。

## 1. 现状核查（仅源码与文档，未实机验证）

| 构件 | 现状 | 证据 |
|---|---|---|
| 多窗口 | 已有：`main` / `quick-capture` / `companion-control` 由配置建窗；浏览器工作区可**运行期动态建窗**，URL 支持打包内资源 / 外部 http(s) / 自定义协议三种 | `src-tauri/src/lib.rs`（`WebviewWindowBuilder::from_config`）、`src-tauri/src/browser_workspace.rs:194-199` |
| 前端托管 | 已有：`trilobite-ui://localhost/<nonce>/` 服务**单一** dist 根；路径逃逸/绝对路径/错误 nonce 一律拒绝；无扩展名回退 `index.html`；**每次请求读盘**（改文件即生效） | `src-tauri/src/ui_serving.rs` |
| 外部 origin 承载前端 | 已有先例：dev 模式主窗口可指向 loopback http + 显式端口 | `src-tauri/src/runtime_mode.rs`（`ENV_UI_URL` 校验） |
| 构建链 | 已有：拷贝源码到 scratch → 软链受管 `node_modules` → Vite UI-only build → 校验 `index.html` → 原子 rename → generation 指针切换与回退 | `crates/trilobite-runtime/src/generation.rs`（`build_ui_dist` / `verify_dist`） |
| 数据层 | 已有：项目级 SQLite 数据库子系统——库/表/列/行 CRUD、过滤分页排序、`_columns`/`_table_meta` 元数据、**表级 owner = `user` \| `agent`** | `src-tauri/src/commands/database.rs` |
| Agent 侧数据能力 | 已有：`database` 工具包 | `sidecar/tlb_agent/tools/database.py`、`tools/tool_packs.py` |
| 后端逻辑执行位置 | **只有固定路由的 sidecar**（57 个端点，全是产品功能）；另有一次性受限 worker（sandbox/shell/solver），**每次调用起停、不是长驻服务**；Host 只监督 sidecar 与 CEF helper 两个子进程 | `sidecar/tlb_agent/server.py`、`tools/sandbox_worker.py`、`tools/solver_worker_client.py`、`src-tauri/src/runtime.rs`、`src-tauri/src/cef_helper.rs` |
| Agent↔界面通道 | 已有两种：A2UI **L2 结构化提交**（revision + 幂等键 + 账本回传）；Host **L0 导航动作**（开视图/开文件/开设置栏目/读状态） | `sidecar/tlb_agent/a2ui/submission.py`、`sidecar/tlb_agent/tools/app_control.py` |
| IPC / 权限边界 | 已有且刻意收紧：能力清单是**静态 webviews 白名单**；非可信 webview 调用任何自定义命令直接拒绝 | `src-tauri/capabilities/default.json`、`src-tauri/src/lib.rs:37`（`guard_browser_ipc`） |
| 旧插件形态 | 已退场：chart / map / excalidraw 三个旧 BlockNote 插件包已删除，仅剩 `plugins/*/node_modules` 残留 | `docs/design/2026-09-08-legacy-note-dead-code-cleanup.md` |

## 2. 基线：一个"能跑起来、能重复用"的应用最少需要什么

1. **应用实体与清单**：id、名称、入口、窗口参数（尺寸/最小尺寸/单实例）、可用权限、项目归属。
2. **前端产物与托管**：独立 origin 或独立路径空间；产出方式（无构建的纯静态 / 需打包）；更新后立即生效。
3. **独立窗口**：打开 / 复用 / 关闭；窗口与应用的绑定；关闭是隐藏还是销毁。
4. **后端逻辑执行位置**：跑在哪（sidecar / 独立子进程 / 一次性受限 worker）；生命周期、健康检查、退出清理、日志、资源上限。
5. **持久化**：数据文件或表放在哪；按项目归属；可备份；卸载应用不毁用户数据。
6. **与 Agent 的双向通道 + 授权审计**：应用事件 → Agent（触发一次 run）；Agent → 应用（增量更新或工具调用）；并且**不得成为授权旁路**（越权写盘、外部不可逆副作用仍走既有审批与账本）。

## 3. 逐项缺口判定

| 要件 | 判定 | 缺口内容 | 落点 |
|---|---|---|---|
| 应用实体与清单 | **缺** | 无应用注册表/清单/安装卸载；`plugins/` 只剩残留 | Host + UI（+ sidecar 工具入口） |
| 前端托管（多应用） | **半有** | 协议只解析单根 + 单 nonce；多应用需要多根或应用专有 scheme | **Host**（Rust） |
| 独立窗口（通用） | **半有** | 窗口 label 与 URL 硬编码，无"按应用开窗"命令；窗口与应用无绑定关系 | **Host** |
| 窗口权限绑定 | **半有** | 能力清单是静态 webviews 列表；新窗口要 IPC 必须改配置并重建 | **Host** |
| 后端逻辑位置 | **缺** | 无"应用后端"概念；sidecar 路由固定；worker 是一次性且未对应用开放 | **Host**（进程管理）+ sidecar（可选复用） |
| 持久化 | **基本有** | 项目级 SQLite 已可用；缺"应用 ↔ 数据"的归属与卸载语义 | Host 数据层（小改） |
| 与 Agent 双向通道 | **半有** | L2 提交可复用为"应用 → Agent"；缺"Agent → 应用"的通用通道 | sidecar + UI（可自行开发） |
| 授权与审计 | **有原则、缺接线** | 审批链/账本已存在（工具审批、`runs.db`、审计日志）；缺"应用权限"到既有链路的映射 | Host + sidecar |
| 无重启热更 | **半有** | 前端协议每请求读盘 → 改文件即生效；但**构建产物托管路径**与"多应用"未打通 | Host |
| **卸载无残留（第 2 版新增）** | **缺** | 没有"注册即拥有、卸载即逆序回收"的资源所有权模型（窗口、协议根、监听、worker 进程、定时器） | Host + UI |

**关键判断**：9 项里 5~6 项的主要落点在 Rust Host。这不意味着目标不可达，而意味着**这是"平台能力"增量，属于正式功能开发（需批准 + 走流程），不是"随手热插拔"**。

## 4. PocketBase 评估

PocketBase 能提供的能力：SQLite + REST/Realtime API + 内置 auth + 管理 UI + 规则引擎 + 文件存储 + 单二进制分发。

**对"记账类"应用贴合度高（CRUD + 规则 + 存储），对"围棋对弈"贴合度低**（要的是回合制对局逻辑与 AI 对手，不是 CRUD/auth）。

**净收益判定：不建议现在引入，作为应用后端基座。** 理由按重要性排序：

1. **数据权威重复**：Host 已有项目级 SQLite 子系统（含 `user`/`agent` 表级所有权）。引入 PocketBase = 两套数据权威、两套备份/迁移、两套权限语义；而"Agent 能改哪些表"这件事现有模型已经建模过。
2. **权限模型绕开**：PocketBase 的 auth/规则是它自己的一套，与 Trilobite 既有的工具审批 + 账本 + 表 owner 不是同一条链；让应用数据绕开既有授权链，与"单一授权链、最小不可变监督层"的既有取舍冲突。
3. **新的本地网络面**：它默认监听端口。项目一贯刻意不给任意 loopback 页面开放 IPC（`guard_browser_ipc`、静态 capabilities），sidecar 自身已是 loopback + CORS `*`（`server.py`）。再加一个本地 HTTP 服务等于再扩大一次暴露面，必须配套 token/绑定策略，不能默认接受。
4. **分发与依赖成本**：新增一个外部二进制（Go）的下载/验签/多平台打包路径，与既有"受管 Node/工具链"是同类工作但不是同一套流程。
5. **能力冗余**：admin UI、auth 对 Trilobite 是重复（壳层已由 Tauri + 现有会话体系承担）。

**若要吸收它的部分价值，最小形态**：把它当作**用户应用的可选依赖**（像现在 `science`/`solvers` 组件那样按需下载到 `components/`，不成为 Trilobite 基座）；或更轻的替代——应用后端走既有一次性受限 worker 形态（带资源上限、默认无网络），数据落既有 SQLite 子系统。

## 5. 参考基准：DeepSeek Harness（DSH）插件机制

DSH 是一个 Agent 运行时，核心主张是"一切皆插件"，构建在 vendored Cordis 4.0 之上：模型路由、文件系统、沙箱、工具、Skill、命令、会话持久化、Web 界面**全部**是可独立加载、可组合、可热更新的插件。与本议题相关的机制：

| 机制 | DSH 做法 | 对 Trilobite 的意义 |
|---|---|---|
| 装配与清单 | profile = 有序 bundle 列表 + 用户 patch 层；bundle 是 npm 包，`package.json` 声明 `dsh.bundle.patch`，其 `cordis.patch.yml` 用 `- insert:` 声明插件行 `{id, name, config, disabled}`；叠加顺序 bundles → profile → home → `--patch`，后贴赢 | 对应缺口"应用实体与清单"：把"装了哪些应用"变成一份可读、可 diff、可逐层覆盖的清单 |
| 自动对账 | 安装/卸载包后自动维护 bundles 列表（声明了 patch 就加入，不再声明就移除） | 应用安装/卸载不需要手工登记，也不会遗留幽灵条目 |
| 生命周期 | Fiber 状态机 `inactive / loading / active / error / disposed / unloading`；`fiber.update(config)` 走 `internal/update` waterfall（HMR 可 veto）后 restart | 应用更新/重启语义可照搬，且**"激活失败"是显式可查状态**，而不是静默不生效 |
| 资源所有权 | 所有副作用（定时器、事件监听、watcher、服务注册、子进程）必须经 `ctx.effect()` 登记，卸载时**逆序**回滚 | **这是"应用卸载无残留"的可验证判据**，补上第 1 版漏掉的缺口 |
| 依赖驱动激活 | `inject` 硬依赖（缺了不启动）；`ctx.get` 软依赖（缺了降级，且降级方向是 fail-closed） | 应用声明"需要哪套能力"，缺能力时不静默降级；同时避免把可选依赖写成硬依赖 |
| 权限三机制 | 沙箱（`read-only` / `workspace-write` / `danger-full-access`）+ 审批（`ask`/`never`，作为**可选 seam**，缺失时把 ask 退化为 deny）+ 凭据（`resolve` 每次重解析、不写进进程环境、空值即不存在） | **直接可用于回答"允许更强能力"**：档位化 + 每操作审批 + 凭据不经应用 |
| UI 扩展 | 客户端插件是"双面包"：Node 半可为空 + `exports["./client"]` 构建产物；`dsh.client` manifest 声明 `platform`/`inject`；宿主扫描 → 注入 `window.__DSH_BOOT__` → 经 `/plugins/<id>/client.js?rev=<hash>` 提供；bundle 变化 re-hash 更新 rev → 通知前端刷新 | 对应"应用前端独立托管 + 热更"：**rev 哈希 + 前端拉取**是可复用的热更形态，不需要重启宿主 |
| UI 插槽 | slot 系统（`register`/`inject`/`entries`，嵌套槽树），插件可往命名位置挂 React 组件 | 给出一条独立窗口之外的路：把应用做成 UI 内的扩展视图。Trilobite 目前**没有通用 slot 扩展点** |
| 两平面划分 | host-plane（进程级，bundle 拥有）vs agent-plane（每会话，preset 拥有）；需要跨会话隔离的服务必须放进带 `isolate` realm 的 group，否则挂载时被拒绝。判据："宿主行会 inject 一个服务" | **可操作化的边界判据**，可直接迁移为 Trilobite 的"监督层 / 应用层"划分 |
| 诊断 | `--dump-config` 离线打印组合后的插件树；"插件没生效"只有两类原因：未激活（依赖不满足）或启动失败（error 态） | 热插拔系统必需的可观测性；应用平台同样需要"装配树 + 每应用激活状态" |

**不可照搬的一条**：DSH 的内核本身是可被 patch 覆盖的（配置树后贴赢、HMR 能 veto 更新）。Trilobite 的监督边界（凭据/Keychain 读取、代际指针与回退实现、评测基线与晋升规则、监督器自身、外部不可逆副作用的授权边界）必须保持**不可插件化**——否则"插件"就能替换掉授权链与回退机制，既违反 `self-evolution` §3 与 `self-guidance.md`，也会让审计失去意义。

**可采纳的最小映射**：把 DSH 的 host-plane/agent-plane 判据迁移为 Trilobite 的 **监督层（不可变）/ 应用层（可热插拔）**；应用层的清单、生命周期、effect 式回收、档位权限、rev 热更照抄机制，内核与授权链不开放。

**来源与可信度**：`deepseek-ai/deepseek-harness`（TypeScript / MIT，仓库自述 "Everything is a Plugin"）；机制描述取自社区的源码级梳理文章与《DeepSeek Harness 插件开发指南》（针对 dsh 0.1.0-rc.6 / cordis 4.0.1）。**本轮未安装、未运行 DSH，也未做源码级交叉核对**，属二手资料阅读。

## 6. 路线与最小增量

### 路线 A：不改 Host（能力最弱，立刻可做但不满足"独立窗口"）
- 形态：应用 = 受信 React 视图（主窗口内的页面/视图）+ 既有 Tauri IPC 调 `database` 命令。
- 满足：前端 + 后端逻辑（用既有命令）+ 持久化；**不满足独立窗口/独立界面**。
- 另需注意：目前打开"工作区里的本地 HTML"**没有合法入口**——浏览器窗口只放行公共 http/https 顶层导航，`file://` 被禁，自定义协议只服务 UI dist。所以"单文件 HTML 应用 + 独立窗口"这条路仍需一次很小的 Host 放行。
- 重启需求：无。

### 路线 B（推荐的最小可用平台，需一次正式开发增量）
1. 应用协议（多根解析）：`trilobite-app://<appId>/` → `<数据根>/projects/<pid>/apps/<appId>/dist`（沿用 `ui_serving` 的路径逃逸拒绝与 SPA 回退）。
2. `open_app_window(appId)` + 应用窗口 label，并把 capability 收窄（导航/拖拽/剪贴板写，**不给任意命令**，与现有浏览器窗口保持同一收紧风格）。
3. 应用清单 + 生命周期：清单文件（id/名称/入口/窗口参数/声明能力/项目归属）+ 状态机（含 error 态）+ **effect 式卸载**（窗口、协议根、监听、worker、定时器逆序回收，见 §5）。
4. 应用数据：复用既有 SQLite 数据库子系统（或每应用一个 sqlite 文件 + 已授权命令集），补齐"应用 ↔ 数据"归属与卸载语义。
5. 应用 ↔ Agent：应用事件复用既有 **L2 结构化提交**（revision + 幂等键 + 账本）→ 触发一次 run；Agent → 应用走事件推送或增量更新。
6. 前端产物：优先支持**无构建的纯静态**（写文件即刷新，天然免重启）；确有构建需求再复用 `generation.rs` 的 Vite 链路；热更形态借鉴 DSH 的 rev 哈希 + 前端拉取。
7. 诊断：一个"装配树 + 每应用激活状态"的只读视图（对标 `--dump-config`）。
- 重启需求：新增/修改 Host 命令需要构建并重启一次；**之后**新增/修改应用不需要重启。

### 路线 C：长驻后端进程（仅在有真实需求时做）
- 形态：`AppProcessManager`，参照 sidecar / CEF helper 的监督方式（pid 跟踪、健康检查、退出清理、日志、资源上限）。
- 触发条件：需要服务端计时/多轮对局状态、后台任务、需要跨窗口共享服务端状态的场景。**记账类不需要**；围棋也不需要（规则引擎可放前端或一次性 worker）。
- 重启需求：应用进程起停由管理器负责，不需要重启 Trilobite。

## 7. 边界：监督层不可插件化，应用层可热插拔（第 2 版重写）

- **监督层（不可由应用/插件替换，也不属于本地代际自进化范围）**：凭据与 Keychain 读取边界、代际指针与回退实现、评测基线与晋升规则、监督器自身、外部不可逆副作用的授权边界（`self-evolution` §3、`self-guidance.md`）。
- **上一版表述纠正**：上一版写"Rust Host / 能力清单 → Agent 不得修改"。准确说法是：这些**不属于"本地代际自进化"的范围**（那种热切换的 `self/` 副本），所以不能靠热插拔自改；但**在本项目源码里作为正式功能开发是可以的**，前提是用户批准并走需求 → 任务 → 验证 → 提交。
- **应用层（可热插拔）**：应用清单与产物、应用窗口、应用↔Agent 通道、应用数据的写入路径；其副作用一律经既有审批 + 账本。
- **判据**（借自 DSH 的两平面划分）：**凡是"会消费/注入监督层服务"的行，属于监督层，不开放给应用**；应用只能"注册进"应用层注册表。**应用永远不是授权旁路**（与 A2UI 同一条红线）。

## 8. 权限模型（用户已确认"允许"，故从待决策转为设计输入）

用户已确认：应用**允许**申请展示与数据读写之外的能力（网络、shell、外部副作用）。因此设计上必须补齐以下四段，而不是打开开关：

1. **声明**：应用清单里显式声明所需能力（install 时校验并展示给用户，对标 DSH 安装步骤的"校验版本、依赖、权限"）。
2. **授予**：采纳三档预设（借自 DSH）——
   - `read-only`：只能读应用自己的数据；
   - `workspace-write`（默认）：可写本应用 / 本项目数据空间；
   - `danger-full-access`：显式选择、可随时撤回，并在 UI 上持续可见。
3. **运行时**：每次触达敏感动作（联网、shell、写项目外路径）走**既有工具审批 + 账本**；审批缺失时 fail-closed（把 ask 退化为 deny，与 DSH 的 seam 语义一致）。
4. **撤销与回收**：卸载或降档时按 §5 的 effect 逆序回收已授予的长期句柄（进程、监听、网络连接、定时器）；凭据不交给应用，只能经既有凭据引用解析。

**未决**：网络能力的粒度（全出网 / 域名白名单）、shell 能力是否只允许"受限 worker 形态"、以及这些档位与既有工具审批档的映射关系。

## 9. 待用户决策

1. 走 A / B / C 哪条，还是先只做"B 的第 1+2 步"（多根托管 + 通用应用窗口）作为最小验证？
2. 应用数据的权威是**既有 SQLite 子系统**，还是允许应用自带数据文件？
3. 权限档位的默认值取 `workspace-write` 是否可接受？网络粒度与 shell 形态怎么定（见 §8 未决）？
4. 是否接受 PocketBase 作为**可选应用依赖**（而非基座）？
5. 是否现在就登记需求（REQ）并进入正式开发路径？

## 10. 未核实 / 未验证

- 本轮只做源码与文档核查：**未运行构建、未实机开窗、未做任何性能或安全实测**。
- **DSH 部分为二手资料阅读**，未安装 / 未运行 DSH，未做源码级交叉核对；机制细节以实际安装版本为准。
- Windows 侧（WebView2 / CEF helper）承载应用窗口的可行性本轮未评估。
