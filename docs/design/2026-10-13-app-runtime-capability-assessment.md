# 在 Trilobite 内构建「可即时运行的应用」——能力缺口评估

- **状态**：Proposed / 仅评估。本轮未改运行代码、未改 `features.json`、未切 Sprint、未安装任何依赖。
- **日期**：2026-10-13
- **触发**：用户提问——能否在当前项目下构建"有前端界面 + 后端逻辑、构建完即可运行、不需要重启当前软件"的应用（例：用户与 Agent 对弈的围棋、财务记账），以**独立界面/独立窗口**呈现而非对话内 A2UI；并问是否需要引入 PocketBase。
- **关联**：`docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md`（A2UI 定位）、`docs/design/2026-10-12-chromium-browser-migration.md`（独立窗口先例）、`skills/self-evolution`（可自改边界）、`.harness/state/features.json`（`feat-a2ui-l3-continuous` = deferred）。

## 0. 结论摘要

1. **A2UI 不是"能力不足的应用运行时"，它是对话内的受控展示层协议。** 它刻意不让模型写 HTML/CSS/JS、不留驻、不带自己的状态与服务端；用它做围棋或记账是"走错轴"，缺的不是再加几个组件。
2. **现有代码已具备 4 件半构件**：多窗口、单根前端协议托管、Vite 构建链、项目级 SQLite 数据层。**缺 3 件**：应用作为一等实体、通用应用窗口 + 权限绑定、应用↔Agent 双向通道与后端进程模型。
3. **缺口大部分落在 Rust Host 层**，属于项目定义的"官方基础版升级"，被进化的 Agent 不得在自己代际内修改（`self-evolution` §3）。因此"达到目标"需要用户明确批准一次 Host 增量，而不是让 Agent 自改。
4. **不建议现在引入 PocketBase**：数据层已有等价物（含 `user`/`agent` 表级所有权），PocketBase 会带来第二套数据权威、第二套权限模型与第二个本地 HTTP 服务。
5. **"无需重启"可以达成，但分叉在后端形态**：纯静态前端 + 既有数据命令 → 免重启（协议层每请求读盘）；在 sidecar 里新增后端路由 → 必须重启 sidecar（不重启 Trilobite 壳，但会中断当前 run）。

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
| 与 Agent 双向通道 | **半有** | L2 提交可复用为"应用 → Agent"；缺"Agent → 应用"的通用通道 | sidecar + UI（可自改） |
| 授权与审计 | **有原则、缺接线** | 审批链/账本已存在（工具审批、`runs.db`、审计日志）；缺"应用权限"到既有链路的映射 | Host + sidecar |
| 无重启热更 | **半有** | 前端协议每请求读盘 → 改文件即生效；但**构建产物托管路径**与"多应用"未打通 | Host |

**关键判断**：8 项里 5 项的主要落点在 Rust Host。这不意味着目标不可达，而意味着**这是"平台能力"增量，不是 Agent 自改写代码就能变出来的东西**。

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

## 5. 路线与最小增量

### 路线 A：不改 Host（能力最弱，立刻可做但不满足"独立窗口"）
- 形态：应用 = 受信 React 视图（主窗口内的页面/视图）+ 既有 Tauri IPC 调 `database` 命令。
- 满足：前端 + 后端逻辑（用既有命令）+ 持久化；**不满足独立窗口/独立界面**。
- 另需注意：目前打开"工作区里的本地 HTML"**没有合法入口**——浏览器窗口只放行公共 http/https 顶层导航，`file://` 被禁，自定义协议只服务 UI dist。所以"单文件 HTML 应用 + 独立窗口"这条路仍需一次很小的 Host 放行。
- 重启需求：无。

### 路线 B（推荐的最小可用平台，需一次 Host 增量）
1. 新增应用协议或扩展现有协议为**多根解析**：`trilobite-app://<appId>/` → `<数据根>/projects/<pid>/apps/<appId>/dist`（沿用 `ui_serving` 的路径逃逸拒绝与 SPA 回退）。
2. 新增 `open_app_window(appId)` + 应用窗口 label，并把 capability 收窄（导航/拖拽/剪贴板写，**不给任意命令**，与现有浏览器窗口保持同一收紧风格）。
3. 应用数据：复用既有 SQLite 数据库子系统（或每应用一个 sqlite 文件 + 已授权命令集），补齐"应用 ↔ 数据"归属与卸载语义。
4. 应用 ↔ Agent：应用事件复用既有 **L2 结构化提交**（revision + 幂等键 + 账本）→ 触发一次 run；Agent → 应用用事件推送或增量更新。
5. 前端产物：优先支持**无构建的纯静态**（写文件即刷新，天然免重启）；确有构建需求再复用 `generation.rs` 的 Vite 链路。
- 重启需求：新增/修改 Host 命令需重新构建并安装 Host 一次；**之后**新增应用不需要重启 Trilobite。

### 路线 C：长驻后端进程（仅在有真实需求时做）
- 形态：`AppProcessManager`，参照 sidecar / CEF helper 的监督方式（pid 跟踪、健康检查、退出清理、日志、资源上限）。
- 触发条件：需要服务端计时/多轮对局状态、后台任务、需要跨窗口共享服务端状态的场景。**记账类不需要**；围棋也不需要（规则引擎可放前端或一次性 worker）。
- 重启需求：应用进程起停由管理器负责，不需要重启 Trilobite。

## 6. 不可自改边界（必须先讲清）

- Rust Host、能力清单、代际指针、评测基线、监督器本身：**Agent 不得在自己代际内修改**（`self-evolution` §3、`AGENTS.md`）。
- 因此路线 B/C 的落地前提是**用户批准一次 Host 版本增量**；Agent 侧可自改的是：sidecar 工具/路由、A2UI 契约与渲染、应用生成技能、记忆与提示词策略。
- 应用的任何写盘/外部副作用仍走既有审批与审计；**应用不是授权旁路**（与 A2UI 同一条红线）。

## 7. 待用户决策

1. 走 A / B / C 哪条，还是先只做"B 的第 1+2 步"（多根托管 + 通用应用窗口）作为最小验证？
2. 应用数据的权威是**既有 SQLite 子系统**，还是允许应用自带数据文件？
3. 应用是否允许申请超出"展示 + 数据读写"的能力（网络、shell、外部副作用）？若允许，如何映射到既有审批链？
4. 是否接受 PocketBase 作为**可选应用依赖**（而非基座）？

## 8. 未核实 / 未验证

- 本轮只做源码与文档核查：**未运行构建、未实机开窗、未做任何性能或安全实测**。
- 用户提到的「DeepSeek-Carnis 插件」未获可靠来源核实；本评估按其表述理解为"可安装的扩展能力 + 独立界面"，若所指不同需修正。
- Windows 侧（WebView2 / CEF helper）承载应用窗口的可行性本轮未评估。
