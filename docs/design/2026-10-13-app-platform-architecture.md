# 独立应用平台：产品架构与技术架构（Proposed v1.4）

- **状态**：Proposed / 设计稿（v1.4：修正落点模型为「源 / 包 / 数据」三层，并修掉 v1.3 引入的转义缺陷）。本稿只描述架构，**未改运行代码、未登记 REQ、未切 Sprint**。
- **日期**：2026-10-13
- **前置**：`docs/design/2026-10-13-app-runtime-capability-assessment.md`（能力缺口评估第 2 版，含 DSH 参考基准与权限决策）。
- **一句话**：把「应用」变成一等实体——**清单 + 产物 + 窗口 + 数据 + 权限 + 生命周期**；Host 提供托管与监督，Agent 负责生成与协作。**应用层可热插拔，监督层不可插件化。**
- **v1.4 修正摘要**：v1.2/v1.3 把「已安装版本」误当作「项目目录里的文件」。实测证据表明应用不能绑在项目工作区上（见 §2.12），故改为源 / 包 / 数据三层。

## 0. 设计立场（三条不可退让）

1. **应用不是 A2UI 的替代品**，而是第三种呈现形态：有独立交互循环、需要长时间驻留、有自己的数据时才用应用。
2. **应用永远不是授权旁路**：写盘、联网、shell、外部副作用一律经既有审批 + 账本；凭据永不交给应用。
3. **监督层不可插件化**：凭据/Keychain 边界、代际指针与回退、评测基线、审计与授权边界，不开放给应用或插件替换。

---

## 1. 产品架构

### 1.1 三种呈现形态（按"重量"选择）

| 形态 | 适合场景 | 状态 |
|---|---|---|
| A2UI 卡片（对话内） | 一次性展示、选择、确认、轻量清单 | **已具备** |
| UI 内视图（slot 扩展点） | 要留在界面里、随时可瞥一眼的轻量工具（如余额看板） | 未具备（可选，借 DSH slot 机制） |
| **独立窗口应用** | 独立交互循环、长时间使用、自有数据与状态（围棋、记账） | **本稿范围** |

选择判据（给用户和 Agent 同一套）：**"要不要一直开着？要不要有自己的数据？要不要按自己的节奏交互？"** 三个都要 → 应用。

### 1.2 端到端用户流程

```mermaid
flowchart TD
    A[用户: 我想要一个下围棋的应用] --> B{判定形态}
    B -->|一次性展示| C[A2UI 卡片]
    B -->|独立长期使用| D[Agent 生成应用源]
    D --> E[源落到工作区 apps/ 或数据根 app-sources/]
    E --> F[用户在 应用 列表里看到它]
    F --> G[安装对话框: 能力清单 + 权限三档]
    G -->|授予| H[源打包为不可变版本 + 注册协议根 + 打开独立窗口]
    G -->|拒绝| F
    H --> I[使用: 读写自己的数据]
    I --> J[需要 Agent 时: 应用事件 -> 触发一次 run]
    J --> K[Agent 结果推回应用]
    I --> L[源变更: 重新打包新版本 -> 窗口热更]
    I --> M[管理: 降档 / 停用 / 回退版本 / 卸载]
    M -->|卸载| N[逆序回收资源 + 询问是否保留数据]
```

逐步说明：

1. **发现与生成**：应用可来自「Agent 按需求生成」（主路径）或「用户自己/第三方提供」（后续）。生成产出的是**源**（可编辑、可 diff）；**已安装版本另存**（见 §2.12）。
2. **安装**：不是"下载"，而是"确认 + 打包"——展示清单（名称、入口、声明能力、数据范围）与**权限档位**，用户授予后把源打包成不可变版本并激活。
3. **激活**：注册应用协议根 + 打开独立窗口；窗口由 Host 提供统一外壳（标题栏、权限指示、刷新、错误页）。
4. **运行**：应用前端读写的都是自己的数据空间；宿主只做门禁、落库与审计。
5. **协作**：应用可以"喊 Agent"（结构化事件 → 一次 run），Agent 也能在 run 中读写应用状态；两条方向都走有权限、可审计的通路。
6. **热更**：源变了（Agent 改文件 / 用户更新）→ 重新打包出新版本 → 通知已打开的应用窗口刷新。**不需要重启 Trilobite**。
7. **管理**：统一的"应用"入口显示每个应用的状态（激活 / 出错 / 停用）、权限档位、数据占用、版本历史；可降档、停用、回退、卸载。
8. **卸载**：按登记顺序**逆序回收**（窗口、协议根、监听、worker、定时器、临时文件）；数据是否保留由用户决定。

### 1.3 角色与责任

| 角色 | 负责 | 不负责 |
|---|---|---|
| 用户 | 安装、授权、使用、随时降档/撤销 | — |
| Agent | 按需求生成应用、作为对手/助手参与、在授权内读写应用数据 | 不能自授权、不能改监督层 |
| Host（平台层） | 窗口、协议、进程、IPC 门禁、数据落库、审计 | 不解释应用的业务逻辑 |
| 应用（前端 + 可选 worker） | 自己的界面、自己的规则与业务逻辑 | 不碰凭据、不绕过审批 |

### 1.4 产品原则

- **默认最小权限**：默认档位是 `workspace-write`，`danger-full-access` 必须显式选择且持续可见。
- **可见即可控**：应用列表同时显示"它是什么状态、它有什么权限、它占多少数据"。
- **失败显式**：激活失败是 error 态并可查原因（对标 DSH 的"未激活 / 启动失败"两类）。
- **能力可撤销**：降档不需要卸载，撤销后立即生效。

---

## 2. 技术架构

### 2.1 分层

```mermaid
graph TB
    subgraph U[用户可见的窗口]
      AW[应用窗口 app:appId]
      MW[主窗口 · Gallery 应用分区]
    end
    subgraph HP[Host 平台层 Rust]
      AP[app_protocol 多根协议<br/>trilobite-app://appId/]
      AR[AppRegistry<br/>源与包两级对账]
      AL[AppLifecycle<br/>状态机 + Effect 逆序回收]
      AWn[app_window<br/>开窗 / 复用 / 关闭]
      GT[IPC 门禁<br/>capability + 命令白名单]
      DBS[(应用数据空间<br/>scope: app / project)]
      SUP[AppProcessSupervisor<br/>可选 · 受限 worker]
    end
    subgraph SP[监督层 不可插件化]
      CR[凭据 / Keychain 边界]
      GEN[代际指针与回退]
      AUD[审批门禁 + 审计账本]
    end
    subgraph SC[Sidecar Python 可进化]
      APS[AppService<br/>事件订阅 + 推送]
      ASK[应用生成技能]
    end
    MW --> AR
    AW --> AP
    AW --> GT
    AR --> AL
    AL --> AWn
    AL --> SUP
    GT --> DBS
    GT --> AUD
    GT --> CR
    APS --> AUD
    ASK --> AR
    APS --> DBS
    GEN -.不开放给应用.-> AL
```

### 2.2 组件职责

| 组件 | 职责 | 落点 |
|---|---|---|
| `app_protocol` | 多根解析：`trilobite-app://<appId>/...` → `<数据根>/apps/<appId>/<current>/...`（**已安装包**，不是项目目录）；沿用路径逃逸拒绝 + SPA 回退 + 每请求读盘 | Host（Rust） |
| `AppRegistry` | **两级对账**：扫描「源」得到候选（工作区 `apps/` 与数据根 `app-sources/`）；扫描「包」得到已安装清单（数据根 `apps/`）。列出即有、移除即消失 | Host（Rust） |
| `AppLifecycle` | 状态机（discovered/verified/active/updating/error/disabled/uninstalling）+ **打包与切换 current 指针** + **Effect 逆序回收** | Host（Rust） |
| `app_window` | 按 appId 开窗/复用/聚焦/关闭；窗口外壳（标题栏、权限指示、错误页） | Host（Rust）+ UI |
| IPC 门禁 | 应用 webview 只能调用**应用命令白名单**（`app.data.*` / `app.agent.*` / `app.window.*`）；其余一律拒绝 | Host（Rust） |
| 数据空间 | 应用数据；`scope=project` 落既有项目级 SQLite 子系统（表名 `app_<appId>_*`，owner 记 `app:<appId>`）；`scope=app` 的跨项目落点见 §2.12 待定项 | Host（Rust，小改） |
| `AppProcessSupervisor` | 可选：应用自带后端时的受限 worker 管理（pid、健康、退出清理、日志、资源上限） | Host（Rust，M3） |
| `AppService` | 应用事件的接收与去重、触发一次 Agent run、把结果推回应用 | Sidecar（Python） |
| 应用生成技能 | 从自然语言需求生成清单 + 前端产物（+ 可选 worker），并做自检 | Sidecar 技能 |

### 2.3 四条运行时通道

1. **应用前端 → 宿主能力**：由宿主注入 `window.__TRILOBITE_APP__` 桥，仅暴露白名单命令；底层仍是 Tauri IPC，但受"应用 webview label"门禁约束（**不给任意命令**，与现有浏览器窗口同一收紧风格）。
2. **应用前端 → 应用自己的后端**（可选）：优先 **stdio JSON-RPC**（无需网络面）；确需 HTTP 时用 loopback + **每次启动生成的一次性 token**，不复用宿主的任何凭据。
3. **应用 ↔ Agent**：应用发**结构化事件**（含 appId、事件类型、数据引用、幂等键）→ Host 审计 → Sidecar 触发一次 run；Agent 侧通过对应工具读写应用状态，结果以事件推回应用（复用既有 L2 提交的 revision + 幂等键 + 账本机制，不新造一套）。
4. **宿主 ↔ 监督层**：审批门禁、凭据引用解析、审计落账。**应用只能"请求"，不能"调用"**。

### 2.4 数据模型

**应用清单**（`<源>/app.yml`，人可读、可 diff；源的位置见 §2.12）：

| 字段 | 说明 |
|---|---|
| `id` / `name` / `version` | 标识与版本 |
| `entry` | 入口文件（默认 `dist/index.html`） |
| `window` | 标题、宽高、最小尺寸、单实例、可缩放 |
| `capabilities` | 声明需要的能力：`data.read` / `data.write` / `net` / `shell` / `agent.notify` / `agent.call` |
| `data` | 数据范围：`app`（跟应用走，跨项目）/ `project`（跟项目走） |
| `worker` | 可选：后端命令、空闲超时、资源上限 |
| `owner` | `agent-generated` / `user` / `third-party` |

**注册表与状态**：`AppRegistry` 的对账结果落一份 `apps.lock`（对账产物，列出 id/version/rev/状态/来源），便于诊断与 diff。

**数据归属**：`scope=project` → 落既有项目级 SQLite 子系统（复用 `user`/`agent` 表所有权模型），应用表 owner 为 `app:<appId>`；`scope=app` 需要跨项目承载点，**既有 `database.rs` 是项目级的，尚无现成落点**，见 §2.12 待定项与 §5。**默认不使用应用自带数据文件**。

**权限授予记录**：档位 + 能力清单 + 授予时间 + 授予人，进审计账本；降档/撤销也落一条。

### 2.5 生命周期状态机

```mermaid
stateDiagram-v2
    [*] --> discovered: 源被发现
    discovered --> verified: 校验清单 / 入口 / 能力声明
    verified --> active: 用户授予权限 + 打包为版本
    verified --> [*]: 用户拒绝
    active --> updating: 源变化，打包出新版本
    updating --> active: 切换 current 完成
    active --> error: 激活失败或运行崩溃
    error --> active: 重试成功
    error --> [*]: 用户卸载
    active --> disabled: 用户停用
    disabled --> active: 启用
    active --> uninstalling: 卸载
    disabled --> uninstalling: 卸载
    uninstalling --> [*]: 逆序回收完成
```

**卸载必须回收的东西（Effect 清单，逆序执行）**：窗口句柄 → 事件订阅 → 协议根注册 → worker 进程 → 定时器 → 临时文件 → 数据保留询问。
这条清单本身就是**验收标准**："卸载后重装，不残留窗口、不残留监听、不占用端口、数据按用户选择保留或删除"。

### 2.6 热更与刷新

| 变更类型 | 是否需要重启 Trilobite | 做法 |
|---|---|---|
| 应用前端产物（纯静态） | 否 | 源变化 → 打包新版本 → 协议层每请求读盘；前端收 rev 变化后刷新 |
| 应用前端产物（需构建） | 否 | 复用既有 Vite 构建链产出 dist；rev 变化后同上 |
| 应用清单（能力声明） | 否 | 重新校验 → 若能力增加则**重新征求授权** |
| 应用 worker 代码 | 否 | 重启该 worker（由 Supervisor 管） |
| 平台层（Host/sidecar/UI）代码 | **是**（一次性） | 走既有构建与代际流程 |

**rev 计算**：对包内容取哈希 → 窗口 URL 与前端引导脚本携带 rev → 变更时通知。**rev 用哈希而非时间戳**，避免"看起来变了其实没变"的无效刷新。

### 2.7 安全与权限

- **声明**：清单里写清楚需要什么，安装时展示。
- **授予**：三档——`read-only` / `workspace-write`（默认）/ `danger-full-access`。
- **运行时**：敏感动作走既有审批门禁；**审批缺失即拒绝（fail-closed）**。
- **凭据**：应用拿不到明文，只能请求"用某个凭据做事"，由宿主解析使用。
- **worker**：默认无网络、有资源上限、随应用退出而终止。
- **网络粒度**：全出网 or 域名白名单 —— 待决策（见 §5）。

### 2.8 时序：人机围棋一回合

```mermaid
sequenceDiagram
    participant U as 用户
    participant A as 应用窗口 围棋前端
    participant H as Host 门禁 / 数据 / 审计
    participant S as Sidecar AppService
    participant G as Agent 循环

    U->>A: 落子 (3,3)
    A->>A: 本地规则引擎校验
    A->>H: app.data.write 棋谱状态
    H->>H: 审计 + 落库
    A->>H: app.agent.notify 该对手了
    H->>S: 转发事件 含 appId 与状态引用
    S->>G: 触发一次 run 带应用工具
    G->>H: 读棋谱 / 写落子
    H->>A: 事件 对手已落子 (5,4)
    A->>U: 更新棋盘
```

要点：**规则合法性在应用侧判定**（纯函数、快、离线可测），Agent 只负责"选点"；应用状态是唯一事实来源，Agent 通过被授权的工具读写它。

### 2.9 时序：记账应用（简化对照）

| 环节 | 做法 |
|---|---|
| 记账 | 应用前端直接 `app.data.write` 到自己的表（无需 Agent 在场） |
| 自动分类 | 应用发 `agent.call` 事件 → Agent 返回类别建议 → 应用展示待确认 → 用户确认后落库 |
| 月报 | 应用自己聚合；需要解读时才 `agent.notify` |

### 2.10 后端业务逻辑放在哪：三层放置法（默认不引入 Python 后端）

**结论先行**：财务记账这类应用的**默认形态是没有独立后端进程**。业务逻辑按"从轻到重"放三层，只有前两层表达不了时才升级到第三层。

| 层 | 放什么逻辑 | 运行位置 | 新进程 | 记账中的例子 |
|---|---|---|---|---|
| L1 前端逻辑 | 输入校验、业务规则、界面状态 | 应用自己的窗口 | 否 | 借贷平衡校验、科目树、录入联想、表单校验 |
| L2 数据层逻辑 | 表结构、约束、视图、聚合 | 项目 SQLite（由 Host 执行） | 否 | 余额视图、月度汇总、防重复入账的唯一约束 |
| L3 应用 worker | 批量、定时、保密算法、系统级访问 | 受限子进程 | 是（可选） | 导入 CSV 对账单去重、月末自动结转、银行接口取数 |

**数据写入只有一条通路**：无论逻辑跑在哪一层，写库都必须经 **Host 数据通道**（`app.data.*` → 既有 `database.rs` → SQLite）。理由不是洁癖，而是四件事只有 Host 知道：

1. **所有权**：表/记录归属 `user` / `agent` / `app:<appId>`，是权限模型的载体；
2. **审计**：账本要能回答"这条记录是谁写的、经没经审批"；
3. **回收**：降档与卸载要能精确撤销，而不是留下无法归属的写入；
4. **一致性**：事务、并发、schema 迁移由 Host 统一处理，应用各开一个连接会把这四项语义全部打散。

**L3 的语言不是"必须 Python"**：worker 在清单里只是一条声明式命令（`worker: {cmd, idle_timeout, limits}`），默认复用运行时已有的受管解释器（Python venv 或 Node）。选哪个取决于项目里已有什么，而不是架构规定；Agent 生成时按需选择。

**什么逻辑不该进 worker**：能用前端或 SQL 表达的都留在 L1/L2——它们天然免重启（改文件即刷新），而 worker 每次改动要重启进程，还增加资源占用与攻击面。

**什么逻辑不该进 sidecar**：只有"产品级共享能力"（模型调用、OCR、外部 API 集成）才值得进 sidecar，因为它属于平台代码、改动要重启一次。记账想要的"智能分类 / 报表解读"应走 `agent.call`（M3）或 Agent 循环，而不是往 sidecar 塞路由。

**诚实边界**：worker 若被授予文件能力，物理上可以直接打开 SQLite 文件绕过上述契约；因此**默认不给 worker 文件能力**，也不把它自己的数据文件路径作为启动参数暴露。跨平台沙箱强度（macOS / Windows）**未验证**。

### 2.11 数据访问形态：前端只发意图，SQL 写在 schema 里

一句话：**前端不写 SQL，也不连数据库**；它只发"声明式数据意图"（读 / 写 / 调用命名查询），而 SQL 只出现在两处——应用的 `schema.sql`（DDL + 视图 + 命名查询）和 Host 的数据库层。

**两类逻辑，两个归处**：

| 逻辑类型 | 放哪 | 语言 | 例子 |
|---|---|---|---|
| 规则、校验、流程、界面状态 | 应用前端 | JS | 金额必须 > 0；借贷必须平衡；先落"待确认"再入库 |
| 聚合、连接、约束、一致性 | `schema.sql` + Host 执行 | SQL | 按月汇总视图、防重复入账的唯一约束 |

**前端实际发出的调用形态**：

| 想做的事 | 前端写法 | SQL 由谁执行 |
|---|---|---|
| 插入一条 | `app.data.insert('entry', {...})` | Host（参数化绑定） |
| 条件查询 | `app.data.select('entry', {where, order, limit})` | Host |
| 调用命名查询 / 视图 | `app.data.view('monthly', {month: '2026-10'})` | Host |
| 更新 / 删除 | `app.data.update` / `app.data.remove`（带主键或条件） | Host |
| 多条一起（事务） | `app.data.tx([...])` | Host |
| 复杂报表 | **先写进 `schema.sql`** 的视图或命名查询，前端只传参数 | Host |

**为什么不让前端发 SQL 文本**（四条，按重要性）：

1. **越权**：自由 SQL 能 `select` 到别的应用、别的项目的表，`owner`（`user` / `agent` / `app:<appId>`）模型当场失效；
2. **审计说不清**：账本要回答"谁做了什么"；自由 SQL 只能记一串文本，判不出读写意图与影响面；
3. **档位判不了**：`read-only` 档靠操作类型拦截，而自由 SQL（例如带写操作的 CTE）无法可靠判定读写；
4. **锁死存储**：写成声明式操作后，未来换数据后端（远程库 / 同步）不需要改应用代码。

**改动落在哪**：

- 改规则 / 界面 → 改前端文件（`dist/`）；
- 改口径 / 聚合 → 改 `schema.sql` 里的视图或命名查询；
- 两者都是文件改动 → 重新打包 → 窗口热更，**不用重启**。

**待定（诚实标注）**：schema 的**演进**策略尚未设计——M1 只保证"新增表 / 视图"的幂等创建（`create if not exists`）；**列变更、索引调整、数据迁移**需要显式迁移脚本，其归属与回滚语义待 M2 定。`app.data.*` 的精确方法集与命名查询的声明语法同样待定，本稿只固定"前端发意图、Host 执行 SQL"这一条边界。

### 2.12 落点模型：源 / 包 / 数据三层（v1.4 修正）

**先纠正 v1.2/v1.3 的错误**：走查示例写"产物就是项目目录里的普通文件，天然进 Git、可 diff 可回退"——这把**源码**与**已安装版本**混为一谈了。把已安装应用绑在某个项目工作区上，三种情形立刻失效：

1. **用户根本没有添加任何项目**——最干净的用法是纯对话，此时没有工作区可落；
2. **用户切换项目**——实测：环境报的 `workspacePath` 是 `/Users/wuguirong/sourceCode/hermes-desktop`（projectId `700987a899ce7cd4`），而本对话绑定的项目是 `/Users/wuguirong/sourceCode/trilobite`（projectId `e751948de788ab6a`），两者并存；
3. **同一应用跨项目使用**——用户不该因为切了项目就看到不同的一批已安装应用。

**修正后的三层**：

| 层 | 是什么 | 落点 | 为什么在这 |
|---|---|---|---|
| **源** | 可编辑的源码：清单 + 前端 + schema | 有项目上下文 → `<工作区>/apps/<appId>/`；无项目 → `<数据根>/app-sources/<appId>/` | 源码要能 diff / 回退；有工作区时直接享受该工作区的 Git |
| **包** | 已安装的**不可变**版本 | `<数据根>/apps/<appId>/<version>/`，另有 `current` 指针 | **必须独立于项目**：用户可能没项目、可能切项目；同机所有项目共享同一份安装 |
| **数据** | 运行数据 | 按清单 `data.scope`：`project` → `<数据根>/projects/<pid>/apps/<appId>/`；`app` → 跨项目承载点**待定**（既有 `database.rs` 是项目级的） | 项目工具跟项目走；记账这类要跟应用走 |

**"安装"因此被定义为一次转化**：源 → 包。

1. 校验源（清单必填、入口存在、能力声明、schema 可建）；
2. 把源复制/构建进 `<数据根>/apps/<appId>/<version>/`，记录 `rev`（内容哈希）与来源（源路径 / 内置 / 第三方）；
3. 用户授予权限 → 登记 → 切换 `current` 指针。

由此得到三个直接好处：

- **没有工作区也能装也能用**：包在数据根，与项目无关；
- **切项目不影响已安装应用**：同机共享一份安装；
- **回退不需要 Git**：每个 version 目录本身就是一份不可变快照，`current` 指针指回旧 version 即可回退——这正好补上"无工作区时源码没有 Git"的缺口。

**与既有先例一致**：数据根已经集中了运行物（`components/` 受管依赖、`projects/<id>/` 项目数据、`browser-cef/`、`builds/`、`cache/`、`run/`），而 `data_dir.rs` 里还有把 vault 的 `.inknote/` **迁出工作区、集中到数据根**的机制（`VAULT_DIR_MAP` + 一次性迁移标记 `VAULT_MIGRATE_MARKER`）。也就是说，平台一贯的方向是"**运行物集中到数据根，工作区只放用户的源码与内容**"——应用落点遵循同一方向。

**信任边界（已核）**：`trusted-roots.json` 里数据根 `/Users/wuguirong/.trilobite-dev` 与各工作区根（含 trilobite、hermes-desktop）**都是 `rw`**。所以落点选择不是权限问题，而是**语义归属**问题。

**现状（已核）**：数据根顶层目前**没有 `apps/`**；已有的 `components/` 是受管 Python 依赖安装区（`TLB_COMPONENTS_ROOT`），语义不同，**不应复用**——应用包区应新建。

**更新语义**：改源 → 生成新 version（**不改动已装版本**）→ 用户确认 → 切 `current`。旧 version 保留为回退点。

**待定**：① `app-sources/` 是否需要平台自管 Git（或只依赖 version 快照）；② version 保留策略（保留最近 N 个 / 按时间）；③ `data.scope` 默认值（建议 `app`）；④ `scope=app` 的跨项目数据承载点（新增全局库 vs 强制 `scope=project`）。

---

## 3. 分期落地与验收标准（草案）

### M1 最小可运行（先验证"能跑、能持久、能热更"）
- 应用源发现 + 打包为不可变版本 + `open_app_window` + 多根应用协议 + 复用 SQLite 数据空间 + 纯静态前端。
- 验收：① 一个围棋或记账应用能在**独立窗口**打开；② 数据在关闭重开后仍在；③ 改源文件后重新打包，窗口刷新即生效，**不重启 Trilobite**；④ **在没有项目工作区的情形下也能安装运行**。

### M2 生命周期与权限（把"随便装的应用"变成"可控的应用"）
- AppRegistry 两级对账 + 状态机（含 error 态）+ Effect 逆序回收 + 权限三档与授权 UI + 版本回退 + 降档/停用/卸载。
- 验收：① 卸载后重装不残留窗口/监听/端口；② 拒绝授权时应用不激活；③ `read-only` 档下写操作被拒且给出可读原因；④ 回退到旧版本后行为可复现。

### M3 协作与诊断（让 Agent 真正参与应用）
- `AppService` 双向通道（复用 L2 提交机制）+ 应用生成技能 + 装配树/激活状态诊断视图 + 可选受限 worker。
- 验收：① 围棋一回合能由 Agent 完成选点并回写棋盘；② 诊断视图能回答"某应用为何没生效"。

---

## 4. 与既有构件的关系（复用而非重造）

| 既有构件 | 如何复用 |
|---|---|
| `ui_serving.rs` 单根协议 | 扩成多根解析，路径校验/SPA 回退原样沿用 |
| `browser_workspace.rs` 动态建窗 | 作为"按 id 开窗"的实现先例与代码基础 |
| `generation.rs` 构建链 | 作为"应用包构建"的可选后端（纯静态应用不需要它） |
| `database.rs` 项目 SQLite | 作为 `scope=project` 的应用数据层，补 owner 与归属语义 |
| `data_dir.rs` 项目数据目录 | 作为"数据根集中存放运行物"的先例；应用包区沿用同一布局风格 |
| A2UI L2 提交（revision + 幂等键 + 账本） | 直接作为"应用 → Agent"的通路，不新造协议 |
| 工具审批 + 审计账本 | 作为应用权限的运行时执行点 |
| 技能系统 | 作为"应用生成"的落地方式（技能即方法论，不注册新工具） |

## 5. 未决问题

1. **应用落点**：§2.12 的源 / 包 / 数据三层是否成立？`app-sources/` 是否要平台自管 Git？version 保留策略？
2. **`scope=app` 的跨项目数据承载点**：新增全局库，还是 M1 先只支持 `scope=project`？
3. **网络粒度**：`net` 能力是全出网还是域名白名单？白名单由谁维护？
4. **shell 形态**：只允许"受限 worker + 声明式命令"，还是允许任意命令（后者与现有审批档如何映射）？
5. **权限档位与既有工具审批档的映射**：是同一套档位，还是两套并存的语义？
6. **应用来源**：只接受 Agent 生成与用户自建，还是开放第三方分发（后者需要签名/信任模型，本稿未设计）？
7. **UI slot**：是否同时提供"应用作为 UI 内视图"这条轻量路径（依赖 UI 侧扩展点）？

## 6. 未验证

- 本稿为架构设计：**未写代码、未跑构建、未实机开窗**。
- Windows（WebView2 / CEF helper）承载应用窗口未评估。
- DSH 机制为二手资料阅读，未安装运行。
- 性能与安全未实测：多应用并存的内存与启动开销、应用协议面的攻击面评估均待做。
- 已核（本轮）：数据根顶层无 `apps/`；`components/` 是 Python 依赖区；`trusted-roots.json` 中数据根与各工作区均为 `rw`；环境报的 `workspacePath`（hermes-desktop）与本对话绑定项目（trilobite）不同。

---

## 附 A：走查示例——「小账本」（需求 → 运行 → 与系统交互）

需求原话："我想要一个记账应用，能记每天的收支，按月看报表，最好能自动帮我分类。"

### A.1 开发过程：Agent 写文件，不是编译一个服务

| 步骤 | 谁做 | 具体动作 |
|---|---|---|
| 1 判定形态 | Agent | 要一直开着 + 有自己的数据 + 按自己节奏交互 → 独立窗口应用 |
| 2 生成源 | Agent | 在源目录（工作区 `apps/ledger/` 或数据根 `app-sources/ledger/`）写入清单、前端、schema |
| 3 自检 | Agent | 清单必填齐、入口存在、能力声明最小、schema 可建 |
| 4 说明 | Agent | 告诉用户"这个应用做什么、需要什么权限" |
| 5 安装 | 用户 | 看权限声明 → 授予 |
| 6 打包与激活 | 平台 | 打包为不可变版本、建表/视图、注册协议根、打开窗口、记授权 |
| 7 使用 | 用户 + 应用 | 录入数据；需要智能时发 `agent.call` |
| 8 改需求 | Agent | 只改源 → 重新打包新版本 → 窗口热更（**不重启、不重装**） |
| 9 卸载 | 用户 + 平台 | 逆序回收资源；数据默认保留 |

**没有构建步骤**：`dist/` 是纯静态文件（html/js/css），浏览器直接跑。所以"开发"在物理上就是"写文件"。

### A.2 产物

```
# 源（可编辑；有项目上下文时落工作区，否则落数据根 app-sources/）
<工作区或数据根>/apps/ledger/
├── app.yml          # 清单
├── dist/            # 前端产物（静态，免构建）
│   ├── index.html
│   ├── app.js
│   └── style.css
└── schema.sql       # 数据定义：表 + 约束 + 视图

# 包（用户安装后的不可变版本；永远落数据根）
<数据根>/apps/ledger/
├── 0.1.0/           # 一份不可变快照（含 rev 与来源记录）
├── 0.2.0/
└── current -> 0.2.0 # 当前生效版本（回退 = 改写这个指针）

# 数据（按清单 scope 决定）
<数据根>/projects/<pid>/apps/ledger/   # scope: project
```

`app.yml` 关键行：

```yaml
id: ledger
name: 小账本
entry: dist/index.html
capabilities: [data.read, data.write, agent.call]   # 无 net、无 shell
data: { scope: app }
```

`schema.sql` 关键点：用**整数分**记账（避免浮点误差），聚合用**视图**表达：

```sql
create table if not exists entry (
  id integer primary key,
  date text not null,
  amount_cents integer not null,
  direction text check (direction in ('in','out')),
  category text,
  note text
);
create view if not exists monthly as
  select substr(date,1,7) month, direction, sum(amount_cents) total
  from entry group by month, direction;
```

**产物分两类，别混**：可编辑的**源**（清单 + `dist/` + `schema.sql`）落在工作区或应用源区，有 Git 时可 diff 可回退；而用户**正式安装的版本**是数据根下的一份不可变快照（§2.12）。走查里原先说的"天然进 Git"**只对源成立**。平台侧的注册表条目、授权记录、审计条目是账本，不是应用产物。

### A.3 交互：只有四个接触点

| 接触点 | 方向 | 走什么通道 | 约束 |
|---|---|---|---|
| 数据 | 应用 ↔ 数据空间 | `app.data.*` → Host 门禁 → `database.rs` → SQLite | 档位（默认 `workspace-write`）+ 审计 |
| Agent | 应用 → Agent | `agent.call` / `agent.notify`（带幂等键）→ AppService → 触发一次 run | 清单声明 + 审计；重复投递不重复触发 |
| Agent | Agent → 应用 | run 中写回数据或推事件 | 同样经数据通道，归属记 `agent` |
| 宿主能力 | 应用 → 窗口 / 剪贴板等 | 白名单命令 | 不在白名单一律拒绝 |
| 凭据 | 应用 ✗ | 拿不到明文，只能请求引用 | 不开放 |

### A.4 自动分类的时序（应用 ↔ Agent）

```mermaid
sequenceDiagram
    participant A as 应用前端
    participant H as Host 门禁 / 数据 / 审计
    participant S as Sidecar AppService
    participant G as Agent 循环
    A->>H: agent.call(classify, 记录ID, 幂等键)
    H->>H: 审计 + 去重
    H->>S: 转发事件
    S->>G: 触发一次 run（带该应用的工具）
    G->>H: 读待分类记录 / 写回分类
    H->>A: 推送结果
    A->>A: 刷新列表（可先落"待确认"由用户确认）
```

### A.5 改需求 = 改源

用户："想按分类看饼图。" → Agent 只改 `dist/app.js` 与 `dist/style.css` → 源内容哈希变化 → 平台重新打包为新版本 → 通知已打开窗口 → 界面刷新出新功能。**不重启 Trilobite、不重装。**
若改动涉及 `capabilities`（例如新增 `net` 查汇率）→ 必须**重新征求授权**。

### A.6 卸载

逆序回收：窗口 → 事件订阅 → 协议根 → （若有）worker → 临时文件。**数据默认保留**（表与视图留着，owner 仍记 `app:ledger`），重装后接上；用户可显式选择删除。

### A.7 这个例子刻意没用的东西

| 没用 | 为什么 |
|---|---|
| 独立后端进程（worker） | 校验在前端、聚合在 SQL 视图，没有第三类逻辑 |
| sidecar 新路由 | 自动分类走 `agent.call`，不属于"产品级共享能力" |
| PocketBase | 数据权威在既有项目 SQLite，不引入第二套 |
| 构建工具链 | 前端是纯静态文件，改完即生效 |

反过来，若需求变成"自动导入银行 CSV 对账单"，才会引入受限 worker（L3），并在清单里声明 `worker` 与所需能力。
