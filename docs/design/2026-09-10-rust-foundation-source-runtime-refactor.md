# Rust 基础运行时与源码代际重构

- 日期：2026-09-10
- 状态：experimental（Phase 0–2 已实现；Phase 3 已完成 legacy 清理与 `trilobite-protocol`/`trilobite-runtime`/`trilobite-capability` 三个边界 crate，Note 域与 `inknote-core`/`inknote-storage`/`trilobite-legacy` 全部退场；Phase 4 planned）
- 关联：`.harness/registry/decisions/2026-09-10-source-driven-ui-sidecar-runtime.md`

## 目标

把 Rust 收敛为稳定、可签名、可恢复的基础运行时和底层能力边界；UI 与 Python sidecar 作为可版本化代际独立演进。baseline 和 candidate 必须能并行运行，不能共享端口、数据目录、进程所有权或全局快捷键。

## 当前审计

### 进程与端口

| 服务 | 当前分配方式 | 并行实例风险 |
|---|---|---|
| Vite UI | 固定 `localhost:1420` | 必然冲突 |
| Rust Host API | 直接持有 `127.0.0.1:0` listener | 安全 |
| Python sidecar | Rust 先取空闲端口、释放后再由 Python 绑定 | 低概率 TOCTOU 竞争 |
| llama-server | Rust 先取空闲端口、释放后再启动进程 | 低概率 TOCTOU 竞争 |
| 全局快捷键 | 每个 Tauri 进程注册同一组合键 | candidate 会与 baseline 冲突 |
| 数据目录 | 默认 `~/.trilobite`，支持 `TRILOBITE_DATA_DIR` | 未设置 override 时会污染正式数据 |

### Rust workspace

当前 Rust 约 2.8 万行。问题不是 `crates/` 目录本身，而是边界与产品迁移方向不一致：

| 区域 | 约行数 | 判断 |
|---|---:|---|
| `src-tauri/src` | 24,900 | Tauri 适配、进程管理、运行时下载、数据库和旧笔记命令混在一起，过重 |
| `inknote-core` | 520 | 同时承载通用配置和旧 Note 模型，应拆分 |
| `inknote-storage` | 2,100 | 文件、Git、加密、全文索引仍被 Host 使用，不应直接删除 |
| `inknote-ingestion` | 540 | 只服务遗留 `ingest_url` 路径；Phase 3 已删除 |
| `inknote-agent` | 60 | 只是采集内容转 Note 的遗留 formatter；Phase 3 已删除 |

多个 library crate 最终仍静态链接成一个 Rust 可执行文件，不会增加用户安装项。把它们全部并入 `src-tauri` 只会扩大重编译范围、削弱无 UI 单测和不可变边界，因此不删除 `crates/`；应重命名并重画职责。

## 目标运行结构

```text
Trilobite Supervisor / Host（预编译 Rust）
├── baseline runtime
│   ├── embedded UI dist
│   └── bundled CPython + sidecar
├── active generation
│   ├── UI source + verified dist
│   └── Python source + managed environment
└── candidate instance(s)
    ├── Vite on 127.0.0.1:0
    ├── isolated Host API + sidecar + optional local model
    ├── isolated TRILOBITE_DATA_DIR
    └── no tray/global shortcut/external side effects by default
```

每个实例必须有一个不可复用的 `instance_id`，并记录实际分配的 endpoint、PID/process group、generation id、数据根和启动时间。端口永远属于实例，不写入全局配置。

## UI 与 Python 的运行方式

Python 可以直接解释代际源码。UI 是 React/TypeScript，不能被 WebView 原样执行，因此区分两条路径：

- candidate/开发：受管 Node 启动 Vite，监听 OS 分配的随机端口，支持快速验证和 HMR；
- active/正式：Supervisor 对 UI 源码执行 UI-only build，验收通过后加载不可变 `dist`。这一步不编译 Rust。

这样 UI 和 sidecar 的绝大多数演进都不触发 Cargo；只有 Host API、权限边界、存储 schema、进程监督或平台能力发生变化时才构建新的 Rust foundation。

## Rust 目标边界

建议保留 Cargo workspace，逐步收敛为：

```text
src-tauri/                  Tauri 窗口、菜单、事件和 command 薄适配层
crates/trilobite-runtime/   实例、进程、端口、代际、健康检查、晋升/回退
crates/trilobite-protocol/  UI/Host/sidecar 的版本化 DTO 与协议
crates/trilobite-capability/文件、Git、数据库、搜索及审计后的能力实现
```

`crates/trilobite-legacy/`（Note 模型 + `FsStorage`）已在 Note 域退场后删除；vault 句柄现为纯 `PathBuf`。

长期应把凭据、generation 指针、评测基线和不可逆副作用授权放在不可变 runtime/Host 边界。Tauri command 只做参数反序列化、调用 capability、返回 receipt。

## 分阶段迁移

### Phase 0：并行 source runtime（implemented）

- 增加 Cargo `source-runtime` feature，release Host 不再依赖 `debug_assertions` 才能启动源码 sidecar；
- source Host 编译时嵌入独立的最小占位页，不执行 React/Vite build，干净环境可只编译 Rust；
- 用 `TRILOBITE_SOURCE_ROOT`、`TRILOBITE_UI_URL`、`TRILOBITE_INSTANCE_ID` 显式描述候选；
- 校验 source root 和 loopback UI URL，bundled-only release 拒绝源码环境注入；
- 仅 source Host 构建对 loopback HTTP capability 开放，普通发布构建不获得该权限；source 窗口导航进一步锁定到启动时分配的精确 origin；
- candidate 跳过全局快捷键注册；
- `run-source-runtime.mjs` 让 Vite 绑定端口 `0`，并为候选设置独立 `TRILOBITE_DATA_DIR`。

### Phase 1：RuntimeInstanceManager（implemented）

- 从 `lib.rs`、`sidecar.rs`、`local_ai.rs` 抽出统一实例与子进程所有权；
- sidecar/llama 由子进程自身绑定端口 `0` 并通过控制通道回报，消除“探测后释放”的竞争窗口；
- candidate 禁用托盘、快捷键和默认外部副作用；
- 保存 instance receipt，崩溃或父进程退出时清理完整进程树。

### Phase 2：外部 UI dist 与代际切换（implemented）

- Host 支持加载已校验 generation `ui/dist`，不依赖编译期 `frontendDist`；
- UI-only build 输出临时目录，验收后原子切换；
- 失败时按 `candidate → previous-good → baseline` 回退；
- 对动态 UI origin 建立实例 token/nonce，Rust 不信任 UI 输入。
- 将当前按 loopback origin 授权的过渡方案收紧为每实例认证，防止其他本机 HTTP 服务借用 IPC 权限。

### Phase 3：Rust 包边界迁移（implemented：protocol/runtime/capability/legacy 已建，旧 inknote-core/storage 已删除）

- 先创建 runtime/protocol/capability 接口，再逐模块搬迁，避免一次性大改；
- `inknote-agent` 与 `inknote-ingestion` 在 `ingest_url` 替代入口完成后删除（Phase 3 已完成）；
- `inknote-core` 的配置模型进入 protocol/runtime，Note 模型进入 legacy；
- `inknote-storage` 中仍通用的文件、Git、加密与搜索能力迁入 capability；
- 最后让 `src-tauri` 只保留平台适配和 command wiring。

### Phase 4：发布运行时（planned）

- Python：baseline 必须自带固定 CPython 与基础依赖，因为正常 Agent 启动就需要它；
- Node：如果每次启动都跑 Vite，则发布包必须自带 Node 和前端构建依赖；推荐 baseline/active 使用已构建 dist，首次 UI 演进时再按签名 catalog 下载受管 Node；
- 不复制当前开发 `node_modules`/`.venv`：本机审计体积已超过 1 GB。发布流水线应生成平台化、锁定、裁剪并验签的 runtime layer。

## Phase 0 使用方式

```bash
pnpm build:source-host
pnpm source:run -- --instance candidate-g000001
```

第一条命令只执行 Cargo；构建时使用 `src-tauri/source-host-ui/index.html`，不会构建 `ui/dist`。启动器从 Vite 取得实际随机端口，再把 UI URL、源码根和隔离数据根传给预编译 Host。并行启动另一个 `--instance` 会获得不同 UI、Host API 和 sidecar endpoint。

Phase 0 的启动器仍从候选源码树加载已安装的 Vite，并从 `sidecar/.venv`（没有时回退系统 Python）启动 Python。发布版的受管 Node/CPython 层、依赖恢复和验签属于 Phase 4，尚未完成。

## 验收边界

- baseline 与至少两个 candidate 可同时运行，端口和数据互不覆盖；
- UI/Python 变更不触发 Cargo；
- candidate 无法修改 baseline、active 指针或正式数据；
- source runtime 失败不会阻止 bundled baseline 启动；
- Rust crate 迁移期间现有 `/chat`、文件、项目、数据库和回退链路持续可用。
