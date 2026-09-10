# ADR：预编译 Rust Host 与源码驱动的 UI/Sidecar

- 日期：2026-09-10
- 状态：Accepted（Phase 0 implemented，后续分阶段迁移）
- 关联：`2026-09-08-official-seed-runtime-and-local-evolution.md`

## 问题

评估是否可以只编译不可变的 Rust Host/Supervisor，而把 React UI 与 Python sidecar 作为可版本化源码交付和运行，使两者演进时不必重新编译 Rust/Tauri。

## 当前能力

现有开发模式已经验证这条链路：Tauri 通过 `devUrl` 加载本地 Vite 服务，debug Rust Host 从仓库 `sidecar/` 启动虚拟环境中的 Python 和 `main.py`。但该行为由 `debug_assertions` 控制；release Host 固定加载内嵌前端，并要求安装包资源中的 bundled CPython/sidecar，尚不能在正式运行时选择受信源码代际。

## 结论

技术上可行，但 React/TypeScript 不能像 Python 一样由 WebView 原样解释。建议采用：

1. Rust Host/Supervisor 作为预编译、受签名保护的稳定边界；
2. Python sidecar 从受管虚拟环境直接解释代际源码，变更通过 sidecar 蓝绿重启生效；
3. UI 源码保留在代际目录，由受管 Node/Vite 做 UI-only build，再由 Rust Host 从该代际的 `dist` 加载；开发/诊断时才允许常驻 Vite dev server；
4. Supervisor 校验 generation manifest、源码/lockfile/产物哈希和兼容协议后，才把 active 指针切到新 UI/sidecar；失败时回到 previous-good 或内置 baseline；
5. 只有 Rust Host、IPC、存储 schema 或不可变安全边界变化时才重新编译 Rust。

## 为什么不把 Vite 开发服务器作为默认生产入口

- 启动时必须携带并运行 Node、包管理器和前端依赖，冷启动与故障面更大；
- 固定 `localhost:1420`、编译期仓库路径和 `debug_assertions` 不适合便携发布；
- HMR 与开发错误页适合实验，不适合作为 baseline 恢复界面；
- 可变 UI 拥有 Tauri IPC 入口，Rust Host 必须把它当作不可信客户端并继续执行权限、路径和不可逆副作用校验。

## 建议的运行结构

```text
signed Rust Host / Supervisor
├── bundled baseline UI + sidecar       救援与回退
└── ~/.trilobite/generations/gNNNN/
    ├── ui/source + lockfile
    ├── ui/dist                          UI-only build 产物
    ├── sidecar/source
    ├── sidecar/venv 或依赖层
    └── generation-manifest.json
```

## 需要的实现变化

- 将 source/bundled 选择从 `debug_assertions` 解耦，改由 Supervisor 验证后的 generation descriptor 决定；
- Rust Host 支持加载外部、已校验的 UI `dist`，并支持原子切换/回退；
- sidecar 启动器接受已校验的 generation root，不再依赖编译期 `CARGO_MANIFEST_DIR`；
- 增加受管 Node/Python 运行时、lockfile 恢复、健康检查和结构化启动日志；
- baseline UI 与 bundled sidecar 继续保留，避免源码、依赖或构建损坏后无恢复入口。

## 结果

该模式能让绝大多数 UI、Prompt、Skill、工具和 Python Agent 变更避开耗时的 Rust 重编译，同时保留稳定的权限与回退边界。它仍不是“零构建”：Python 是解释运行，React UI 至少需要即时转译或 UI-only build。

Phase 0 已实现独立的 `source-runtime` Host 构建、随机 loopback UI 端口、隔离数据目录、源码 sidecar 选择与候选快捷键隔离。受管 Node/CPython、子进程端口握手、实例 receipt、外部 UI dist 晋升以及 crate 边界搬迁仍按后续阶段实施。

详细审计、端口模型、Rust crate 边界和迁移顺序见 `../../../docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`。
