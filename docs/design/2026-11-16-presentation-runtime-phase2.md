# 第二阶段：可动态扩展的交互展示运行时

- 日期：2026-11-16
- 阶段：BUILD（用户已明确授权按计划实现）
- 状态：experimental；P01–P07首版代码已接入，真实模型/麦克风、完整应用重启和Windows尚未验收。功能完成状态以features.json为准。
- 前置：[结果底座与 Markdown](2026-11-12-voice-result-presentations.md)、[统一展示方向](../../.harness/registry/decisions/2026-11-16-unified-presentation-runtime.md)。
- 配套：[页面与扩展编写规范](2026-11-16-presentation-authoring-contract.md)、[JSXGraph 可行性证据](../testing/2026-11-16-dynamic-jsxgraph-probe.md)。

## 实施快照（0.4.86）

已实现通用manifest/三种模板/SDK、opaque Blob iframe、独立回环资源lease、动态npm资源缓存和受控browser-bundle、固定版本包/checkpoint、主Agent工具包与语音请求级加载、URL历史结果及浏览器打开入口。保存、页面ready、动作执行、音频播放仍是不同回执。JSXGraph不在产品源码、依赖或锁文件内。

实施时收窄/调整：生成页由可信外壳创建Blob，父文档只允许`frame-src blob:`；回环服务仅提供当前包静态资源。v1禁止在线服务，WASM需manifest显式开启，SharedArrayBuffer不支持。构建器没有复用进化运行时artifact，而是在展示数据目录按官方SHA256固定下载独立Node 22.20.0工具链，配合固定esbuild 0.28.0；不读取用户npm配置或执行包脚本/插件。导出为需宿主的归档ZIP，不是可直接独立打开的网站。

macOS隔离Tauri探针、真实Chromium包生命周期、动态JSXGraph与第二个ESM库探针通过；这些适配器由工程验证脚本编写，不能计作真实Agent自主生成验收。外站复用现有原生browser workspace，另有显式系统浏览器入口；Windows/CEF及真实站点组合仍待验。详见[实施与验证记录](../testing/2026-11-16-presentation-runtime.md)。以下保留原计划及验收标准，未通过项不因首版接入而完成。

## 1. 交付目标与范围

用户提出数学讲解时，Agent 自己选择浏览器库、读取必要文档、生成页面和适配代码，调用通用服务按需获取依赖，验证后展示。保存的结果可以从原语音历史重开，离线恢复已归档资源与交互状态。

“项目不包含 JSXGraph”具体指：

- 不加入根目录/UI/sidecar 的产品依赖或锁文件，不打进安装包，不在生产源码 import 或 vendoring 库代码。
- 不启动预下载，不增加按库名分支的加载器，不内置 JSXGraph 专用工具、renderer 或适配器。
- 首次相关任务才下载到用户数据目录；后续按版本缓存复用。实际展示当然需要加载库字节，这些是运行时数据，不是产品内置依赖。
- 文档、测试场景和探针可以指明 JSXGraph；正式验收仍须让真实 Agent 从空扩展缓存完成任务。
- 其他新领域库复用同一路径。现有应用已依赖 Three.js / React Three Fiber，本期不删除或迁移其既有用途；新的展示包也不隐式共享应用自身的 Three.js 或 React 实例。

本期包括生成页面、动态依赖、交互与状态、历史恢复和外站链接的承载/降级。Excalidraw 专业接入与完整讲解时间线保留第三阶段；本期预留和验证控制/就绪协议，不承诺所有领域库自动兼容。

## 2. 当前已核查的起点

| 当前事实 | 本期处理 |
|---|---|
| `voice/results.py` 使用 SQLite 固定版本；正文和 metadata 的 kind 均绑定 Markdown | 增量迁移，保留旧数据/ID/轮次及 Markdown 路径，不另建冲突的历史系统 |
| `VoiceResultWindow` 已有历史选择、待查看提示、独立收起 | 复用外壳；内容区增加受隔离的展示包承载 |
| `voice_result_request` 只允许 read/delete/thread，结果窗口导航限制为可信入口 | 新增具名操作并逐项授权，不改成任意 URL 或任意 Host 代理 |
| `HtmlPreview` 绑定项目文件和 asset URL | 不直接当成跨项目、持久、动态加载结果运行时 |
| 主 Agent 有 `search_tools/load_tool_pack`；语音 `tool_schemas()` 仍枚举固定工具 | 复用主 Agent 发现机制；语音单独增量做请求级加载，不声称已经兼容 |
| 应用有 Node artifact 解析及 dev esbuild，但安装环境不保证包含 UI node_modules | 构建器使用受管工具链，不能依赖开发目录或用户全局 npm |
| 根 Tauri 配置 CSP 为 null，现有权限按 webview label 限制 | 生成内容使用独立 CSP/来源/通道；不把应用全局现状当作生成页的隔离保证 |

第一阶段原生模型/麦克风/导出/重启验收仍保持待完成，不因为本计划或探针而通过。

## 3. 分层与所有权

```mermaid
flowchart TD
    A[语音或主 Agent] --> B[展示领域接口与编写规范]
    B --> C[草稿与依赖准备服务]
    C --> D[固定版本包缓存]
    C --> E[静态组装或受管构建器]
    E --> F[隔离预览与验证]
    F --> G[不可变结果版本与资源存储]
    G --> H[可信结果窗口]
    H --> I[隔离的生成页面]
    H <-->|窄消息桥| I
    G --> J[原对话轮次和历史卡片]
```

| 层 | 产品提供 | Agent 提供 |
|---|---|---|
| 结果外壳 | 版本、历史、导出/删除、就绪状态、自动弹出规则 | 标题、短摘要、展示意图 |
| 页面规范 | 模板、主题 token、基础控件和生命周期 SDK | 解释内容、布局选择、领域交互 |
| 依赖服务 | 获取、锁定、校验、缓存、构建与资源映射 | 库名、版本要求、需要的入口/资源 |
| 专业适配 | 通用注册/消息/状态协议 | 该库的构造代码、动作 schema、状态保存/恢复代码 |
| 验证服务 | 浏览器预览、日志/截图、受限操作检查与回执 | 可验证的任务断言、必要修正 |

适配器首先属于结果包，不自动晋升为产品插件。以后可以复用经过验证的扩展包，但需记录来源、版本、测试和失效条件。

## 4. 框架与模板决定

- **可信外壳**：沿用现有 React 18、应用组件/样式和 ink 主题，不引入第二套全局设计系统。
- **生成页面默认**：标准 HTML + CSS + JavaScript；可接受 TypeScript 经构建转换。交互由小型产品 SDK 提供连接、注册、状态和事件接口。
- **样式框架**：产品提供版本化 `presentation.css`，含主题变量、排版、布局、表单和反馈样式。禁止运行时 Tailwind CDN 和临时任意 UI 框架替换整体风格。
- **复杂交互**：按任务在展示包内声明 React 等前端依赖并独立构建；不从父页面获取 React 或应用 store。专业库保留自身画布交互。
- **初始模板**：`document`（说明与嵌入图）、`explain`（图形主区+说明/参数区）、`explore`（可操作场景+工具区）。模板是布局和行为规范，不包含 JSXGraph 等领域实现。

详细生成接口、主题与验收约束见配套 authoring contract。第一轮不建设通用页面编辑器或庞大低代码 DSL。

## 5. 展示包与动态依赖

### 5.1 最小展示包

每个包包含 `manifest.json`、源码/内容、构建输出、必要资源、依赖锁与许可、初始状态、状态 schema、验证回执与预览。manifest 使用产品的版本化 JSON Schema：

```json
{
  "schema_version": 1,
  "runtime_api": "1",
  "template": "explain",
  "entry": "index.html",
  "build_mode": "static-assets",
  "dependencies": [
    {
      "package": "jsxgraph",
      "version": "1.14.3",
      "assets": ["distrib/jsxgraphcore.js", "distrib/jsxgraph.css"]
    }
  ],
  "state_schema_version": 1,
  "state_schema": {"type": "object", "additionalProperties": true},
  "initial_state": {}
}
```

上面仅为验证场景示例；生产 schema 不枚举具体库名。integrity 和最终资源映射由可信依赖服务填入，不能相信 Agent 自报的校验结果。所有包内路径必须是规范化相对路径。

### 5.2 两种通用准备方式

1. **static-assets**：包已经发布浏览器 JS/CSS，下载发布归档并提取声明资源即可。本轮 JSXGraph 探针使用此方式，无需用户安装 Node。
2. **browser-bundle**：模块依赖使用产品控制的 Node/npm + esbuild runner，在数据目录独立工作区解析锁文件并构建。只运行可信 runner；不执行展示包的构建脚本、Vite 配置或第三方插件，不读取项目/用户 `.npmrc` 或应用秘密环境变量。受管构建器的获取和版本也要有可信 artifact 回执。

第二种方式复用 npm 的依赖解析/锁定，不重新实现整个 npm resolver。依赖准备阶段统一禁用生命周期脚本、audit/fund 等非必要请求；随后按锁定内容构建。esbuild 是构建器，不是安全沙箱。

首版只接受公共 npm registry 包，已声明的普通公开包无需逐库人工审批。禁止 git/file/workspace 协议、任意安装命令、原生 Node 插件；其他来源作为后续 provider，不以固定“允许的库名表”阻塞领域扩展。

### 5.3 获取、缓存与失败

- 解析阶段可查询最新稳定版本，提交的依赖锁必须是精确版本、registry、tarball integrity、传递依赖和所用资源 hash；历史重开不重新解析 latest。
- registry/tarball 请求须校验目标与重定向，阻断内网/凭据地址；归档提取拒绝路径穿越、符号/硬链接和过量文件，约束下载/解压大小与总耗时。
- 内容校验只证明所获发布内容一致，不证明第三方代码安全；隔离与执行权限仍独立存在。
- 准备任务异步持久化，返回 `job_id`、阶段和错误；不能在现有展示 ack 的 10 秒等待内完成全部下载/构建。可见阶段为“准备资源 / 生成页面 / 验证 / 已保存 / 展示失败”。语音只播简短进展。
- 多请求可共享同一依赖下载；取消当前展示不会损坏共享缓存，旧请求完成不得弹出新窗口。
- 首次离线且无缓存时如实降级为文字/静态图，不伪称交互就绪；缓存已就绪的包应可离线重开。

## 6. 承载与消息边界

可信 React 外壳持有 Tauri 权限；生成代码不得进入该文档。首选独立内容来源 + `sandbox="allow-scripts"` 子页面，配合专属 CSP 与 MessageChannel；不添加 allow-same-origin、弹窗、顶层导航、任意下载或 Tauri 权限。

内容路由只暴露当前展示包资源；使用短期、不可猜测、绑定包/实例的资源 lease，不暴露任意文件路径或整个数据目录。不复用带语音/sidecar token 的通用 API。ESM/Worker/WASM 所需 CORS/MIME 单独配置在资源路由，不放宽认证 API 的 CORS。

- 默认禁止外网连接、表单提交和未声明资源；需要在线数据的页面须显式声明域名和恢复限制，沿用任务已有授权。
- opaque-origin iframe 的 origin 为 null，不能仅凭 origin 接受消息。宿主只向已创建的目标 frame 交付一次端口；后续依靠私有端口和绑定的实例身份，不接受任意 window 消息里的 result_id/路径作为授权。
- 消息绑定 `result_id/revision/instance_id/request_id/seq`，校验 schema、payload 限额与操作声明；关闭/切换/删除即撤销 lease 和端口。
- CSP 和 iframe 不提供 CPU/内存硬隔离；重计算用可终止 Worker，隐藏/关闭停止动画与计时并释放 GPU。独立进程与更强资源隔离按真实平台验证后选用。
- 必须实测 macOS WKWebView 和 Windows WebView2 的加载、消息、CSP、导航回调和权限限制。Chromium 探针不替代此门槛；如果原生子页隔离无法成立，改用无 Host 权限的独立 webview，不通过放宽主页面解决。

## 7. Agent 工具、交互与语音

新增一个展示领域，具体操作为 `describe / draft / prepare / validate / commit / show / inspect / act`，分别定义结构化参数。`commit` 只接受验证通过的不可变草稿；`act` 只能调用当前包登记的动作，无任意 JS eval。

- 主 Agent 通过现有 search/load 工具包按需获得该领域。
- 语音只保留一个轻量发现入口；进入展示任务后按请求装配领域 schema 与规范，结束释放。不能假设主 Agent 的 loader 已可直接用于语音，也不把全部库文档常驻放入提示词。
- 库文档按需读取并带来源；把它当资料，不允许其覆盖宿主权限规则。复用现有检索能力；若当前语音缺少对应能力，需在该切片补齐或如实返回缺口。
- 保存、校验通过、画面可用、语音播完是不同回执。`show` 后等待当前实例 ready/首帧，再确认展示；主 Agent 声称的领域断言不能替代宿主证据。
- 交互事件只提交用户停下后的参数/选中对象/问题等有意义变化，不逐帧触发模型，也不把每个事件当成用户授权的新任务。
- 控制命令有幂等键和前置 state_seq。旧状态或未知回执先 inspect，不盲目重发。用户拖动优先，Agent 不持续覆盖用户的探索。
- 本期验证步骤级“修改画面 → ready → 短语音 → 播完”协议及插话失效。完整白板渐进绘制/时间线属于第三阶段。

## 8. 持久化与迁移

数据路径统一从绝对 `data_root()` 派生，不依赖 cwd，不写当前代码仓库：

```text
<data_root>/presentations/
  drafts/<draft_id>/          # 未提交源码、准备任务与回执
  packages/<content_hash>/   # 完整不可变展示包及归档资源
  dependency-cache/          # 固定版本缓存，可回收但不破坏历史引用
  toolchains/                # 受管构建器（或引用现有可信 runtime artifact）
  checkpoints/               # 关联结果版本的用户工作状态
```

现有 `voice/results.sqlite3` 继续作为语音结果身份/版本/轮次入口。迁移新增 kind 与 payload 引用时默认旧记录为 Markdown；备份/事务/幂等升级，旧读写及删除语义保持。包写入先 staging，再原子发布和数据库提交；失败不出现“已保存”卡片。

- 结果固定版本含初始状态；最近用户状态作为独立 checkpoint，带 state_seq 和 schema 版本。拖动结束/离开前保存，不为每个动画帧建版本。
- 历史默认显示当时交付内容，并提示存在已保存的探索状态，由用户恢复；继续修改内容生成新 revision。
- 页面仅能提交自身 checkpoint，经宿主限额/校验保存；不接触 SQLite、文件系统或历史对话正文。
- 包归档保留必要资源，不能只引用可随时被清理的缓存。删除结果撤销活动实例，清理其状态；共享资源仅在无存活引用后回收。
- 重开历史只读已存包和状态，不重新运行依赖安装、Agent 任务、麦克风或语音。失败时可看已存预览/摘要，并选择修复为新版本。

## 9. JSXGraph 验证场景与证据等级

标准任务：“讲解 y = a(x-h)²+k，让我改变 a 和 h，看开口和顶点怎么变化；语音简单讲，完整内容展示出来。”

本轮独立探针只证明发布包按需获取、浏览器隔离加载与交互恢复的可行性。正式验收必须同时满足：

1. 干净安装/缓存，项目依赖与安装包没有 JSXGraph；没有数学专用 Host 分支或预置适配器。
2. 真实 Agent 从任务自主发现/选择库、读取文档、生成包与适配代码，经通用流程完成展示。
3. 实际曲线路径和画面可见；修改参数后曲线、顶点、解释一致，抽样数值核对。
4. 用户交互可反馈；Agent 可通过已声明动作修改参数，旧状态命令被拒绝/重新观察。
5. 保存、关闭、结束对话、完整重启后，原历史卡片打开固定版本，主动恢复探索状态。
6. 已存资源在阻断外网时仍可展示；冷缓存离线明确降级；损坏包不执行。
7. macOS/Windows 原生组合中，生成页不能访问 Tauri invoke、语音 token、父 DOM 或未授权网络；关闭/切换撤销旧消息。
8. 真实语音保持简短，资源准备不会造成无解释的长等待；插话后旧任务不自动抢占。
9. 再选择一个没有内置实现的 ESM 库走相同流程，证明支持不依赖 JSXGraph 的特殊代码。化学/3D/CAD 大型集成另行验收，不由此推定全部通过。

## 10. 实施切片与顺序

| 切片 | 交付 | 验收重点 |
|---|---|---|
| P01 契约与模板 | manifest/SDK/动作状态协议，三种模板，主题与控件规范 | 不含领域库；纯本地小页面贯通生命周期和非法消息拒绝 |
| P02 隔离运行时 | 结果壳内子页、专属资源 lease、CSP/消息桥/销毁 | 先过真实 macOS/Windows 隔离可行性门槛，确认技术路径 |
| P03 动态依赖准备 | registry 获取/锁定/缓存、静态资源、受管 esbuild、异步任务 | 空缓存/复用/取消/离线/篡改/路径穿越与无脚本执行 |
| P04 持久结果恢复 | schema 迁移、不可变包、用户 checkpoint、历史与清理 | 老 Markdown 无损，固定版本与工作状态分离，重启和离线 |
| P05 Agent 接入与验证 | 主/语音按需工具、预览验证、提交/展示回执、步骤控制 | 无库常驻文档、无伪成功、迟到/插话不抢占，真实模型闭环 |
| P06 动态数学验证 | 真实 Agent JSXGraph 任务和第二库的通用性验证 | 上节九条逐项证据，未达不标通过 |
| P07 外站承载 | URL 结果、受管浏览器打开和嵌入失败降级 | 不把普通外站当生成页；不绕过网站限制或声称历史镜像 |

P01 → P02；P03 可在契约确定后开发，但必须等 P02 原生门槛通过后宣称可运行；P04 依赖包/实例契约与准备服务；P05 依赖前述闭环；P06 最后验收。P07 可独立收口，不阻塞数学动态展示验证，也不因此遗漏原第二阶段外站要求。

用户已在后续消息授权实现这些切片；本轮首版为experimental，不将probe计为P06完成，不改变第一阶段/第三阶段passes。

## 11. 预计代码边界

- 新增通用 `sidecar/tlb_agent/presentations/`：schema、draft/store、依赖准备、验证任务、动作 broker；名称/实现不绑定数学。
- 增量修改 `voice/{results,read_tools,react,routes,threads}.py` 与主 Agent 工具包目录，保留旧 Markdown 路径。
- SDK实际位于`sidecar/tlb_agent/presentations/assets/runtime.js`，可信实例桥为`InteractiveResult.tsx`；复用结果窗口/历史卡片。
- `src-tauri/src/voice_results.rs` 和专属 capabilities 仅增加具名生命周期/资源动作；不开放任意 URL、路径或通用调用。
- 构建器使用独立固定hash工具链（实施调整见上）；依赖和产物位于数据目录，不改用户项目package/lock。
- 实现每个代码切片时按仓库规则递增迭代版本并定向验证；本轮文档与临时探针不递增版本。

## 12. 官方参考与仍待确认的实现门槛

- [JSXGraph 官方仓库](https://github.com/jsxgraph/jsxgraph)：独立浏览器发布文件及使用方式。
- [JSXGraph API](https://jsxgraph.org/docs/)：具体对象与曲线接口；版本以实际依赖锁为准。
- [Tauri capabilities](https://v2.tauri.app/security/capabilities/)：原生权限按窗口/来源控制；仍须补实际子页 IPC 验证。
- [esbuild API](https://esbuild.github.io/api/)：浏览器构建与受控配置，禁止把其当沙箱。
- [npm install](https://docs.npmjs.com/cli/v11/commands/npm-install/)：锁定与脚本策略。

macOS隔离探针已确认Blob子页方案；Windows仍须实测。Node按数据目录冷获取与第二库构建已通过，干净安装、实际语音/模型及完整应用重启仍须独立验收，不以开发机工具存在为完成证据。
