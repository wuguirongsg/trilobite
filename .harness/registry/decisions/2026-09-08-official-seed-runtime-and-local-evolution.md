# ADR：官方 Seed Runtime 承载本地源码进化

- 日期：2026-09-08
- 状态：Proposed
- 替代：`2026-09-08-source-only-bootstrap-and-generation-runtime.md`
- 关联：`docs/architecture/evolution-system.md`

## 背景

纯源码发布要求普通用户在第一次运行前安装 Rust、Node.js、Python、Tauri 原生构建依赖并完成全量编译。即使提供自动化脚本，下载体积、系统授权、Windows 重启、Linux 发行版差异和编译失败仍会显著提高安装门槛，而且首次构建失败时没有可用的智能体帮助诊断。

新的产品设想是：官方定期发布经过签名、编译和验证的稳定基础版本。用户安装后立即获得可运行的 Trilobite；基础版本再从 GitHub 或 Gitee 获取与自身版本匹配的源码，在需要第一次全栈进化时安装开发工具链、构建候选代际，并负责健康检查、晋升和回退。

Python、React 和 Rust/Tauri 业务层仍允许进化。官方基础版本不是关闭源码进化，而是为源码进化提供一个始终可用的信任根和救援环境。

## 决策摘要

采用“官方 Seed Runtime + 本地 Evolution Workspace”的双层交付模式：

```text
官方签名 Seed Runtime
├── Launcher / Supervisor        不被本地候选覆盖
├── 可用的 baseline App          React + Rust/Tauri
├── bundled Python + sidecar     无开发环境也能运行
├── Recovery UI / Agent
└── source/toolchain 公钥与策略
                │
                ├── 获取并验证官方源码
                ├── 按需安装项目私有工具链
                ├── 创建隔离 worktree
                ├── 构建 Python / React / Rust candidate
                └── 评测、启动、晋升或回退
                            │
                            ▼
                 用户本地 Generation
```

桌面快捷方式始终指向官方 Launcher/Supervisor，而不是某个可进化应用。Supervisor 默认启动当前健康 Generation；其不存在、损坏或连续失败时，直接启动随 Seed Runtime 安装的 baseline App。

## 1. Seed Runtime 的组成

每个官方基础版本包含：

1. **Launcher/Supervisor**：启动进程、管理代际指针、验证源码和产物、安装工具链、健康检查、切换与回退；
2. **Baseline App**：该官方版本经过完整测试的 React + Rust/Tauri 应用；
3. **Bundled Python Runtime**：固定 CPython、基础 Python 依赖和 baseline sidecar 源码；
4. **Recovery UI/Agent**：候选编译或启动失败时仍能查看日志、修复源码、重新构建或回退；
5. **受信元数据**：官方源码 manifest 公钥、工具链 catalog 公钥、Supervisor/Host/数据 schema 兼容范围；
6. **固定评测入口**：候选不能修改的最低健康线和安全不变量。

Seed Runtime 本身通过正常的 macOS、Windows、Linux 发布管线构建和签名。当前仓库已经能够在 release 构建中携带 CPython、sidecar 源码和基础依赖，这部分可以直接演进为 baseline runtime，而不需要重新发明首次运行环境。

Seed Runtime 不必携带 Rust、Node、pnpm、完整 Python 开发环境和全部编译缓存。这些依赖体积大，只在用户启用本地全栈进化或候选首次需要相应层时按需安装。

## 2. 用户体验

### 第一次安装

1. 用户下载安装官方基础版本；
2. 应用立即使用内置 baseline App 和 Python sidecar 启动；
3. 完成模型、工作区等普通初始化；
4. 后台只获取小型、已签名的 source manifest，不立即安装编译器；
5. 用户可以在没有任何开发环境的情况下正常使用产品。

### 第一次进化

当智能体形成了需要修改源码的明确假设时：

1. 展示修改范围、预计下载量、磁盘占用、权限和重启范围；
2. 获取与当前 Seed Runtime 匹配的官方源码 commit；
3. `doctor` 判断本次变更需要哪些工具链；
4. 在用户目录安装缺失依赖；系统级管理员权限必须显式确认；
5. 创建 candidate worktree，修改、构建、测试、评测；
6. 健康检查成功后才允许晋升。

用户不需要运行 `pnpm tauri dev`。普通入口始终是桌面图标。高级界面可以提供“进化实验室”，展示 source、toolchain、candidate、active 和 previous-good 状态。

## 3. 源码获取与双镜像

GitHub 与 Gitee 只作为同一官方源码的传输镜像，不能成为两个独立的版本权威。

每个 Seed Runtime 内置或从官方端点获取签名的 `source-manifest.json`：

```json
{
  "foundation_version": "0.4.0",
  "source_commit": "<full git sha>",
  "source_tree_sha256": "<sha256>",
  "repositories": [
    "https://github.com/.../trilobite.git",
    "https://gitee.com/.../trilobite.git"
  ],
  "toolchain_catalog": "2026-09-08.1",
  "supervisor_protocol": 1,
  "host_api": { "min": 3, "max": 4 },
  "data_schema": { "min": 7, "max": 8 }
}
```

规则：

- 只能 checkout manifest 指定的完整 commit，不能直接拉取并执行远端 `main`；
- GitHub 不可达时可切换 Gitee，但 checkout 后的 commit/tree digest 必须相同；
- manifest 和工具链 catalog 必须由官方离线私钥签名；
- 下载中断可续传，但校验完成前不得进入构建；
- 用户可以查看来源、commit、签名和本地 diff。

Supervisor 不应假设系统已安装 Git。第一版可由内置 Rust Git 库获取固定 commit；需要完整 worktree/commit 能力时，再把固定版本的 portable Git 作为受管工具安装。

## 4. 动态安装开发环境

“由智能体动态安装”采用提案与受信执行分离：

- Agent 判断能力缺口、解释为什么需要 Rust/Node/Python 或系统库；
- Supervisor 根据签名的 toolchain catalog 生成确定性 InstallPlan；
- 下载 URL、版本、哈希、目标目录和允许的安装命令不能由模型自由填写；
- 语言工具链默认安装到 `~/.trilobite/toolchains`，不污染用户全局环境；
- sudo、UAC、Xcode/Visual Studio 安装及系统重启必须由用户确认；
- 每一步有结构化 receipt，可取消、续传、重试和清理。

按实际改动惰性安装：

| 候选变更 | 所需环境 |
|---|---|
| prompt / skill / 纯 Python 源码 | 受管 Python + uv |
| Python 依赖 | Python + uv + 可能的本机编译器 |
| React | Node.js + pnpm；最终需要 Tauri/Rust 重新嵌入 UI |
| Rust/Tauri | Rust + Cargo + 平台原生构建依赖 |

React 的 Node.js 是构建依赖，不是日常运行服务。baseline 和已构建 Generation 运行时只需要 Tauri 可执行文件及对应 Python sidecar。

Tauri 的平台依赖不能完全无感安装：macOS Command Line Tools、Windows MSVC/WebView2、Linux WebKitGTK 等可能需要图形安装器、管理员权限或重启。Seed Runtime 的优势是这些步骤失败时 baseline 仍然可用，而不是整个产品无法启动。

## 5. 本地目录与版本模型

建议结构：

```text
官方应用安装目录/
  trilobite-launcher
  foundation-manifest.json
  baseline-app/
  baseline-sidecar/

~/.trilobite/
  supervisor/state.json
  sources/<foundation-version>/repository.git
  evolution/worktrees/g000042/
  generations/g000041/
  generations/g000042/
  toolchains/
  build-cache/
  logs/
  trilobite.db
```

区分以下版本：

- `foundation_version`：官方稳定基础版本；
- `foundation_source_commit`：该基础版对应的官方源码 commit；
- `generation_id`：用户本地进化代际；
- `generation_commit`：候选修改后的本地 Git commit；
- `supervisor_protocol`、`host_api_version`、`data_schema_version`：兼容性版本。

Generation Manifest 还必须记录工具链 catalog、三个依赖 lock 摘要、构建 target、变更面、重启范围、产物哈希、评测结果、父代和 rollback target。

## 6. 构建、切换和回退

本地代际仍遵循隔离生命周期：

```text
observe → hypothesis → fork → mutate → build
        → evaluate → canary → promote → monitor
                                 │
                                 └── rollback
```

不同层的生效方式：

| 变更 | 生效方式 | 桌面重启 |
|---|---|---|
| prompt / skill / Python 配置 | 新 sidecar 健康后切流 | 否 |
| Python 代码 / 依赖 | sidecar 蓝绿切换 | 否 |
| React | 构建新前端并重新编译 Tauri app | 是 |
| Rust/Tauri/存储 | 构建新的 app executable | 是 |

Supervisor 永远保留三个入口：

```text
baseline_generation       官方 Seed Runtime
active_generation         当前本地健康代
previous_good_generation  上一健康代
```

候选启动失败时不修改 active；active 连续崩溃时先回到 previous-good；previous-good 也失败或协议不兼容时回到 baseline。任何本地构建、依赖安装或源码损坏都不能删除 baseline。

## 7. 官方基础版升级与本地代际

官方发布 `foundation v0.5.0` 时，不直接覆盖用户的 `g000042`：

1. 签名更新只升级 Launcher/Supervisor 和新的 baseline；
2. 旧 active generation 继续运行，前提是兼容新 Supervisor；
3. Supervisor 从新 foundation commit 创建 migration candidate；
4. 将用户代际相对旧 foundation 的变更集重放到新源码，而不是盲目 rebase 整个工作树；
5. 重新构建并跑完整基线；
6. 通过后晋升为新的本地代际；冲突或回归时保留旧 active，并由 baseline Agent 协助处理。

因此每次本地进化应尽量记录结构化 mutation/diff，而不只是保存一个最终 commit。这样上游升级时可以判断哪些变更已被官方吸收、哪些需要重放、哪些已经冲突。

官方 Seed Runtime 自身可以使用 Tauri 签名 updater 或正常安装包升级，但更新签名密钥属于发布基础设施，不交给本地进化 Agent。

## 8. 权限与供应链边界

编译源码本身就是执行代码：Cargo `build.rs`、npm lifecycle script、Python build backend 都可能在构建阶段执行任意逻辑。因此必须把构建视为高权限动作，而不只是文件转换。

最低要求：

- 候选构建进程不继承 Keychain/API keys；
- 构建目录与用户工作区分离；
- 依赖恢复默认只访问 lockfile 和 catalog 允许的来源；
- 构建期间网络、HOME、文件写入范围尽量隔离；
- candidate 不能直接写 Supervisor 状态或 baseline 文件；
- 凭据和不可逆外部动作继续通过 Supervisor/Host 的受控 IPC；
- 系统级包安装单独授权并保存 receipt；
- Git 回退不宣称撤销邮件、交易、删除等外部副作用。

如果允许进化后的 Rust 进程以用户完整权限直接读取 Keychain、修改 launcher 或任意访问 HOME，所谓不可变监督边界在技术上并不存在。长期实现必须把凭据、代际指针和高风险外部能力移出可进化 Tauri Host，放进独立 Supervisor，并通过版本化 IPC 提供最小能力。

## 9. 推荐实施顺序

### Phase A：把现有安装包定义为 Seed Runtime

- 保留当前 bundled Python + sidecar 的开箱即用路径；
- 增加 foundation manifest、baseline 标识和 recovery 启动入口；
- 桌面快捷方式改为指向独立 launcher；
- 启动失败能明确回到 baseline。

### Phase B：可信源码同步

- 发布签名 `source-manifest.json`；
- 支持 GitHub/Gitee 镜像和完整 commit/tree 校验；
- 建立 `~/.trilobite/sources` 与只读 foundation checkout；
- UI 展示源码来源、commit、签名和同步状态。

### Phase C：受管开发环境

- 签名 toolchain catalog；
- 实现 doctor、InstallPlan、下载校验、断点续传和权限 receipt；
- 先支持 Python-only 进化，再增加 React，最后接入 Rust/Tauri 和系统原生依赖；
- 安装失败不影响 baseline 使用。

### Phase D：全栈 Generation

- 隔离 worktree、Generation Manifest、构建缓存和固定评测；
- Python 蓝绿切换；
- React/Rust 新进程接管；
- active → previous-good → baseline 三级回退。

### Phase E：基础版升级与本地变更重放

- 官方 foundation 签名更新；
- mutation patch stack；
- 新旧 foundation 兼容检查；
- 自动吸收、重放、冲突处理和完整回归。

## 10. 验收标准

- 一台没有 Rust、Node、Python 的受支持机器安装基础版后可以立即使用聊天和 baseline Agent；
- 不启用源码进化时，不下载任何编译工具链；
- 开始 Python-only 进化时只安装必要环境，不强制安装完整 Rust/Node；
- GitHub 与 Gitee 任一镜像被篡改或 commit 不一致时拒绝构建；
- 工具链安装和 candidate 构建失败时 baseline 仍可启动；
- Python 候选失败不中断当前 sidecar；
- React/Rust 候选失败不替换 active executable；
- active 与 previous-good 都失败时可自动进入官方 baseline recovery；
- 新官方基础版不会静默删除或覆盖用户的本地代际；
- candidate 无法读取凭据、修改 Supervisor 指针或覆盖 baseline。

## 结果

该方案同时获得低门槛和全栈可进化：用户第一次安装就是普通桌面应用体验；开发环境只在真正需要时由已经可运行的智能体辅助安装；Python、React 和 Rust 仍然可以形成独立、可评测、可回退的本地代际；任何进化失败都有官方 baseline 兜底。

代价是官方需要维护跨平台签名基础版本、source/toolchain manifest、兼容协议和 Recovery 能力。但这些工作本来就是把自主修改从实验功能变成可靠产品所必需的基础设施。

## 参考

- [Tauri 构建前置依赖](https://v2.tauri.app/start/prerequisites/)
- [Tauri Updater 与签名更新](https://v2.tauri.app/plugin/updater/)
- [Tauri 外部 sidecar](https://v2.tauri.app/develop/sidecar/)
- [Rustup 安装与工具链管理](https://rust-lang.github.io/rustup/devel/installation/other.html)
- [uv 管理 Python](https://docs.astral.sh/uv/guides/install-python/)
