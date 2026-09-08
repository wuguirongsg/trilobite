# ADR：源码唯一发布下的本地构建、全栈代际运行与回退（已被替代）

- 日期：2026-09-08
- 状态：Superseded
- 替代方案：`2026-09-08-official-seed-runtime-and-local-evolution.md`
- 关联：`docs/architecture/evolution-system.md`

## 背景

Trilobite 计划只发布源代码，不发布预编译应用。用户取得源码后，必须在自己的机器上完成环境检测、依赖安装、编译和运行。后续自迭代可以修改 Python 智能与业务逻辑、React UI，以及 Rust/Tauri 宿主、存储和高性能能力。

当前仓库存在两套不同语义：

- 开发模式通过 `pnpm dev` / `tauri dev` 启动 Vite、编译 Rust，并从工作区启动 Python sidecar；
- 现有 release 构建把 CPython 3.11、sidecar 源码和依赖复制进 Tauri resources，生产代码固定从安装包资源目录启动 Python。

第二种方式适合发布预编译安装包，但不适合“源码唯一发布 + 全栈可进化”：每次代际变更都可能修改源码、依赖、前端或 Rust，运行入口必须能够选择一个已构建且已验证的本地代际，而不是固定选择安装包资源。

另外，Rust 与 Tauri 的构建依赖不止 Rust 本身。macOS 需要 Xcode Command Line Tools，Windows 需要 Microsoft C++ Build Tools 和 WebView2，Linux 需要各发行版对应的 WebKitGTK、编译器和系统库。启动器不能把“找到 rustc、python、node”误判为环境完整。

## 决策摘要

采用“源码包 + 原生冷启动脚本 + 本地 Supervisor + 隔离 Generation”的四层结构：

```text
bootstrap.sh / bootstrap.ps1       只负责第一次冷启动
                │
                ▼
Local Supervisor                  最小、不可由被评测代际修改
                │
        ┌───────┴────────┐
        ▼                ▼
Generation worktree   Build/runtime cache
Python + React + Rust  Python env + UI/Rust executable
        │                │
        └──── health ────┘
                │
                ▼
        active / previous-good
```

源码是唯一发布物；本地生成的 Supervisor、Tauri 可执行文件、前端资源和 Python 环境都是用户机器上的派生产物，不是项目发布物。

## 1. 冷启动脚本

仓库提供两个不依赖项目运行时的入口：

- `bootstrap.sh`：macOS / Linux，使用系统自带 POSIX shell；
- `bootstrap.ps1`：Windows，使用系统自带 PowerShell。

脚本只承担在“Rust、Python、Node 都不存在”的机器上也能执行的工作：

1. 识别 OS、CPU 架构和发行版；
2. 验证源码版本及 `toolchains.lock.json`；
3. 检测 Tauri 系统级构建依赖；
4. 在用户目录安装项目私有的 Rust、Node.js、pnpm、uv/Python；
5. 编译最小 Supervisor；
6. 把控制权移交给 Supervisor，完成首个 Generation 构建和启动。

冷启动是可恢复状态机，状态写入 `~/.trilobite/bootstrap/state.json`。遇到 Windows 重启、Xcode Command Line Tools 图形安装、Linux sudo 授权或网络中断时，用户重新运行同一脚本即可从上一个完成步骤继续。

脚本不得静默获取管理员权限，不得直接执行未校验的远程脚本，不得覆盖用户已有的全局工具链。下载文件先落临时目录，校验签名或 SHA-256 后再原子移动到项目私有目录。

## 2. 环境检测与安装策略

不能只判断命令是否存在；检测项必须包含版本、目标架构、组件和一次最小编译探针。

### 系统构建依赖

- macOS：检测 `xcode-select -p`、clang、SDK；缺失时触发官方 Command Line Tools 安装并暂停等待用户完成；
- Windows：检测 MSVC linker/Windows SDK/WebView2；优先使用 `winget` 启动官方安装器，可能需要用户确认或重启；
- Linux：识别受支持的发行版和包管理器，计算缺失的 WebKitGTK、OpenSSL、appindicator、rsvg、编译器等包；展示将执行的命令，用户同意后再使用 sudo。

不支持的发行版进入 `doctor` 失败状态并给出缺失项，不猜测包名继续安装。

### 项目私有工具链

建议目录：

```text
~/.trilobite/toolchains/
  rustup/
  cargo/
  node/<version>-<target>/
  pnpm/<version>/
  uv/<version>/
  python/<version>-<target>/
```

- Rust：通过 rustup 安装 `rust-toolchain.toml` 指定的工具链和最小 profile，设置 Trilobite 专用的 `RUSTUP_HOME` / `CARGO_HOME`，不改全局默认版本；
- Node.js：下载官方目标平台归档并校验官方 checksum，版本由 `toolchains.lock.json` / `.node-version` 固定；
- pnpm：在项目私有 Node prefix 中安装精确版本，根 `package.json` 同时写 `packageManager`；
- Python：先安装固定版本的 uv，再由 uv 安装 `.python-version` 指定的 CPython，并以 `uv sync --frozen` 恢复依赖；
- 三个 lockfile 必须参与构建身份：`Cargo.lock`、`pnpm-lock.yaml`、`sidecar/uv.lock`。

已有系统工具链若精确满足锁定版本可以复用；否则默认使用项目私有工具链。不要尝试升级或改写用户的系统 Python、Node 或 Rust。

仓库需要新增一个单一权威 `toolchains.lock.json`，至少固定：Rust toolchain、Node、pnpm、uv、Python、支持的 target、下载 URL/来源和校验值。现状只有 Python `>=3.11`、README 的 Node 20+/pnpm 9+，不足以保证代际可复现。

## 3. 启动方式

### 首次启动

```bash
./bootstrap.sh
```

或 Windows：

```powershell
.\bootstrap.ps1
```

脚本完成工具链安装、首代构建、健康检查和桌面快捷方式注册。

### 日常启动

用户不运行 `pnpm tauri dev`。日常入口是本地编译出的 Supervisor：

```text
trilobite run
```

桌面快捷方式也只调用这个入口。Supervisor 读取 `active_generation`，校验构建产物与源码/lock 摘要是否一致，然后启动对应的 Tauri 应用与 Python sidecar。若当前源码没有变化，启动不进行编译。

建议提供的命令：

```text
trilobite doctor             环境、磁盘、权限、工具链和构建探针
trilobite build              从当前稳定源码显式构建候选代际
trilobite run                运行 active generation
trilobite dev                显式进入 Vite + Tauri dev 开发模式
trilobite status             查看源码、构建、进程、代际和健康状态
trilobite evolve             启动一次隔离自迭代
trilobite rollback [gXXXX]   回到上一健康代或指定健康代
```

`pnpm tauri dev` 仍可作为底层开发命令，但只由 `trilobite dev` 调用，不是普通用户入口。dev 模式不允许成为稳定代际，也不写 `active_generation`。

## 4. 本地构建流水线

每次构建都从隔离 Git worktree 运行，不在当前稳定工作树原地覆盖：

1. 从当前 `active_generation` 的 commit 创建 candidate worktree；
2. Agent 修改 Python、React、Rust 或其组合；
3. 计算受影响层和构建计划；
4. 使用项目私有工具链执行冻结依赖恢复；
5. 执行分层测试和固定评测；
6. 生成本地 release-mode 产物；
7. 启动候选并完成进程级健康检查；
8. 进入 canary/观察期，通过后原子切换 active 指针。

首选 release-mode 本地运行，而不是长期使用 dev server：

- React：`pnpm --filter ui build` 生成静态资源；
- Python：使用候选代际自己的源码，加按 `uv.lock` 构造的隔离环境；
- Rust/Tauri：使用 `cargo --locked` 和 Tauri 的 release/no-bundle 构建生成本地可执行应用；需要安装包时才额外 bundle。

构建缓存按输入摘要复用：

```text
build_key = target
          + toolchains.lock digest
          + Cargo.lock digest
          + pnpm-lock digest
          + uv.lock digest
          + source tree digest
          + build profile
```

不能仅凭文件时间判断可复用，避免回退到旧 commit 时错误复用新产物。

## 5. Supervisor 与可进化边界

用户设想中的 Rust 底层仍然可以进化，包括 Tauri Host、存储、索引、高性能操作和 Host API。只有下面这个极小的 Rust Supervisor 不属于被评测代际：

- 启动和进程监控；
- 工具链清单验证；
- worktree 与 generation refs 管理；
- active / candidate / previous-good 指针；
- 固定评测入口和晋升门槛；
- 凭据读取边界；
- 构建产物校验；
- 自动回退和恢复模式。

这是不可消除的信任根。如果同一个代际既能修改业务 Rust，又能修改代际指针和回退实现，损坏代际就能够把自己标记为健康、删除父代或阻止回退。

Supervisor 本身也以源码随仓库发布并由用户本地编译；“不可进化”表示运行中的 Organism 没有权限修改或替换它。Supervisor 升级只能来自用户选择的新上游源码版本，或用户显式进入维护模式。

## 6. Generation Manifest 与 Git 版本控制

区分四种版本，不再用单个 `0.1.0` 表示所有状态：

- `source_release`：上游源码版本/tag，例如 `v0.3.0`；
- `generation_id`：用户本地自迭代序号，例如 `g000042`；
- `source_commit`：该代际的不可变 Git commit；
- `protocol/schema`：Supervisor 协议、Host API 和数据 schema 兼容版本。

上游 `main`/tag 只表示官方源码历史。用户本地代际保存在受保护的 refs 中，例如：

```text
refs/trilobite/generations/g000041
refs/trilobite/generations/g000042
```

候选在 `~/.trilobite/evolution/worktrees/g000042/` 中开发，完成后必须 commit；不通过的代际保留 manifest、diff 和评测结果，但不移动 active 指针。Supervisor 不依赖当前工作目录，也不通过 reset/checkout 覆盖用户正在编辑的工作树。

每个 Generation Manifest 至少记录：

```yaml
generation_id: g000042
parent: g000041
source_release: v0.3.0
source_commit: <sha>
target: darwin-arm64
toolchain_lock_digest: <sha256>
changed_surfaces: [python, react, rust]
restart_scope: desktop
protocol:
  supervisor: 1
  host_api: 3
data_schema:
  from: 7
  to: 8
artifacts:
  app: { path: ..., sha256: ... }
  python_env: { path: ..., lock_digest: ... }
evaluation:
  baseline: evals/core-v1
  targeted: evals/storage-v2
  result: passed
status: candidate
rollback_to: g000041
```

## 7. 变更如何生效、是否需要重启

按变更面选择最小重启范围：

| 变更 | 构建 | 生效方式 | 整个桌面应用重启 |
|---|---|---|---|
| prompt / skill / Python 配置 | Python candidate | 启动新 sidecar，健康后切流 | 否 |
| Python 代码 / Python 依赖 | `uv sync --frozen` + Python tests | sidecar 蓝绿切换 | 否 |
| React UI | 前端 build + Tauri 本地 build | 新 app 进程接管 | 是 |
| Rust/Tauri/存储代码 | Cargo/Tauri build | 新 app 进程接管 | 是 |
| Supervisor | 仅上游维护升级 | 维护模式替换并重启 | 是 |

Python 不做危险的模块热重载。Supervisor 在新端口启动 candidate sidecar，等待 `/health` 和协议握手成功，再把 Host 路由切到新进程，最后停止旧 sidecar；失败则旧进程继续服务。

React 静态资源嵌入 Tauri 可执行文件，Rust 是已加载机器码，两者都不能安全地在原进程内替换。Supervisor 应先要求当前应用保存会话/任务 checkpoint，启动候选进程并完成 ready 握手，再退出旧进程。UI 可以提示“正在切换到 g000042”，但技术上仍是一次应用重启。

进行中的不可逆外部动作不得因为重启自动重放。动作 receipt、幂等键和终态必须在切代前持久化；恢复时只查询状态，不猜测重做。

## 8. 晋升、调试与自动回退

候选代际的状态机：

```text
draft → building → tested → booting → canary → active
            │          │         │         │
            └──────────┴─────────┴─────────┴→ failed
```

晋升前至少通过：

- 冻结依赖恢复成功；
- Python、React、Rust 分层测试；
- Tauri + sidecar 启动 smoke；
- 固定安全不变量；
- 针对本次假设的评测；
- 数据 schema 兼容检查；
- CPU、内存、循环和启动时限预算。

`active_generation` 使用临时文件 + fsync + 原子 rename 更新，Windows 不依赖 symlink。始终保留 `previous_good_generation` 和其完整构建产物。

自动回退触发条件：

- 候选无法 ready；
- 启动后连续崩溃或健康检查失败；
- Host/sidecar 协议不匹配；
- 资源预算失控或循环检测触发；
- 固定关键任务严重回归；
- 数据迁移未完成或校验失败。

Python 代际回退只切回旧 sidecar；React/Rust 代际回退由 Supervisor 重启上一健康 app。连续启动失败时，Supervisor 不再尝试 candidate，直接进入 previous-good 或 recovery UI。

调试失败 candidate 时，复制或继续其 worktree，生成子代 `g000043`；不修改已失败代际的 commit 和 manifest。这样每次调试都有明确父代、diff 和结果。

## 9. 数据迁移约束

代码可回退不代表数据库可回退。允许 Rust 存储层进化时，必须额外满足：

- 代际数据与用户工作区数据独立于源码和构建目录；
- 自动代际只允许可回退或向后兼容的 expand/contract 迁移；
- 迁移前创建一致性快照，并记录迁移 journal；
- active 与 previous-good 都必须声明可读取的 schema 范围；
- destructive migration 不得由自动进化直接执行，只能形成提案；
- 外部副作用继续依赖审计、幂等和补偿策略，不能宣称由 Git 回退撤销。

## 10. 需要调整的现有实现

后续实现应分阶段完成：

### Phase A：可复现源码冷启动

- 新增 `bootstrap.sh`、`bootstrap.ps1`、`toolchains.lock.json`；
- 新增 Rust/Node/pnpm/Python 的版本 pin；
- 实现 `doctor`、断点恢复和平台依赖探针；
- 首次构建生成本地 release-mode 应用和快捷方式。

### Phase B：本地 Supervisor

- 从现有 Tauri Host 中拆出最小 launcher/supervisor crate；
- 实现 active/previous-good 状态、进程握手和 recovery；
- 将凭据、评测门槛、generation 指针和回退保留在不可进化边界。

### Phase C：全栈 Generation

- 实现受保护 Git refs、隔离 worktrees 和 Generation Manifest；
- 构建计划按 Python/React/Rust 变更面增量执行；
- release-mode sidecar 不再固定使用 Tauri resources 中的源码，而由 Supervisor 注入 active generation 的受验路径和 Python 环境；
- 实现 Python 蓝绿切换、桌面进程接管和失败回退。

### Phase D：长期可靠性

- 数据 schema 兼容门；
- canary 观察窗口和资源预算；
- 构建缓存 GC，至少保留 active、previous-good 和正在调试的 failed candidate；
- 上游源码更新与用户本地代际的 rebase/merge 冲突处理。

## 11. 不采用的方案

### 每次都运行 `pnpm tauri dev`

dev server、热更新和 debug 构建适合开发，不提供稳定代际、确定产物、启动接管和可靠回退，也会让每次使用依赖 Node/Vite 常驻。

### 每次启动都重新编译全部源码

启动时间不可控，也会让一个临时编译错误阻止用户回到上一健康版本。正确做法是“源码变更生成 candidate，构建成功才切换；无变更直接运行缓存的 active 产物”。

### 让进化中的 Rust 同时管理自己的回退

这会破坏最小监督边界：候选可以修改健康判定、active 指针或删除父代。Rust 业务层可进化，但 Supervisor 必须独立。

### 直接使用和修改系统全局环境

会污染用户机器、造成版本漂移，并使回退不能复现。系统级原生依赖只能检测并经用户授权安装；语言工具链默认隔离到 `~/.trilobite/toolchains`。

## 参考

- [Tauri 构建前置依赖](https://v2.tauri.app/start/prerequisites/)
- [Tauri 外部 sidecar 设计](https://v2.tauri.app/develop/sidecar/)
- [Tauri 桌面应用分发与平台要求](https://v2.tauri.app/distribute/)
- [Rustup 安装与最小 profile](https://rust-lang.github.io/rustup/devel/installation/other.html)
- [uv 安装和管理 Python](https://docs.astral.sh/uv/guides/install-python/)

## 结果

用户只需从源码完成一次冷启动，之后获得普通桌面应用体验；所有 Python、React 和 Rust 业务变更仍可形成可复现的本地代际。编译失败不会破坏当前可运行版本，Python 变更可以无整应用重启切换，React/Rust 变更通过 Supervisor 安全重启生效，任何候选失败都能回到上一健康代际。
