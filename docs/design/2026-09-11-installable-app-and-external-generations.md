# 可安装应用与外部代际分层（Installable App + External Generations）

- 日期：2026-09-11
- 状态：design（方案记录；核心机制部分已实现，安装包与 Supervisor 接线为 planned）
- 关联：
  - `.harness/registry/decisions/2026-09-08-official-seed-runtime-and-local-evolution.md`（Seed Runtime + 本地进化总纲）
  - `docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`（Host/代际/受管运行时）
  - `docs/architecture/evolution-system.md`（Supervisor / Organism 与晋升回退）
  - `docs/architecture/core-goals.md`

## 1. 要解决的问题

希望同时满足两点：

1. 像一个正常桌面应用一样安装进系统（macOS 应用程序目录、Windows 开始菜单、Linux 应用菜单），双击即用；
2. 应用可以自行演进 UI / Python 并迭代，且可回退。

直觉上这似乎矛盾：装进系统的应用是只读/受系统保护的，怎么能改自己？

## 2. 结论：不是矛盾，而是分层

采用「**不可变信任根 + 外部可演进代际**」两层结构：

- **不可变层（安装包内）**：Rust Host / Supervisor、baseline UI、bundled baseline sidecar、签名 catalog 与内嵌公钥。只读、可签名/公证、可卸载升级。
- **可演进层（用户数据根内）**：UI/Python generation、代际指针、受管运行时、源码/工作树/评测等。可写、可原子切换、可回退。

被演进的对象（Organism）永远不修改不可变层；不可变层负责解析指针、健康检查、晋升与回退。这样「装进系统」和「自迭代」可兼得。

## 3. 目录结构

```text
应用安装目录（不可变、平台各异）
├── trilobite-host / Trilobite.app / *.AppImage    Rust Host / Supervisor
└── resources/
    ├── baseline-ui/             baseline UI dist
    ├── baseline-sidecar/        bundled CPython + baseline Python
    ├── runtime-manifest.json    签名 catalog（内嵌公钥验签）
    └── onboarding/

~/.trilobite/（可写；Windows 为 %APPDATA% 等价路径）
├── run/generation-pointer.json  active / previous-good / baseline
├── generations/<gid>/
│   ├── ui/dist/                 UI 代际
│   ├── sidecar/                 Python 代际（planned 蓝绿）
│   └── generation-manifest.json 父代/假设/评测/回退点（planned）
├── runtime/artifacts/…          受管 Node / UI 工具链 / llama / Chromium / 模型
├── sources/ · evolution/worktrees/ 源码同步与隔离工作树（planned）
├── toolchains/ · build-cache/ · logs/
├── config.json
└── trilobite.db
```

## 4. 包内包含什么

| 内容 | 作用 | 现状 |
|---|---|---|
| Rust Host / Supervisor | 窗口、自定义协议、数据库、文件/Git 能力、凭据边界、进程监督、代际指针、晋升/回退、artifact 下载验签 | Host 逻辑 implemented；**平台安装包 planned** |
| baseline UI dist | 无代际时兜底界面 | 内嵌 `frontendDist` implemented；经自定义协议作为 baseline 资源加载 experimental |
| bundled CPython + baseline sidecar | 不装 Python 也能跑 Agent | `scripts/build-sidecar.py` 具备；`resources/sidecar` 仍是占位 → planned |
| 签名 runtime catalog + 内嵌公钥 | 按需下载受管 Node/工具链/模型并验签 | implemented（Phase 4） |
| onboarding / 图标 / 元数据 / 签名 | 应用身份与首启体验 | onboarding implemented；签名/公证 planned |

包内不可被 Organism 修改。macOS 上修改会破坏签名/公证；Windows 上会破坏 Authenticode 且 `Program Files` 需要 UAC；Linux AppImage 运行期只读、Snap/Flatpak 不可变、deb/rpm 属 root。

## 5. 外部放什么来迭代

- UI 代际：`generations/<gid>/ui/dist/`，由受管 Node + 工具链做 UI-only build，不重编 Rust。
- Python 代际：`generations/<gid>/sidecar/` + 代际环境，蓝绿启动（planned）。
- 代际指针：原子切换 `active / previous-good / baseline`。
- 受管运行时：Node/UI 工具链仅在首次 UI 进化时按需下载；baseline 不携带（Phase 4 方案 A）。
- 进化基础设施：可信源码、隔离工作树、工具链、构建缓存、日志（planned）。
- 数据/配置：`trilobite.db`、`config.json`；凭据在 Keychain（或平台等价），**不进代际**。

## 6. 迭代后的启动与应用关系

1. Host/Supervisor 启动，读代际指针。
2. 按 `active → previous-good → baseline` 校验并选中第一个可用代际（`index.html` 存在且非空）。
3. 经带 per-instance nonce 的自定义协议服务选中 `ui/dist`；active 损坏自动回退。
4. sidecar 选择：优先 active 代际 Python，健康检查失败回退（蓝绿为 planned；当前为 bundled/源码）。
5. 主窗口加载，Agent 运行。

切换关系：

- 晋升：候选通过评测 → 原子移动指针（旧 active → previous-good）→ 窗口 reload，不重编、不重启外壳。
- 回退：`previous-good → baseline`；baseline 永不删除。
- 并行候选：独立数据根与端口，不共享副作用。
- 边界：代际不能改安装包、凭据、代际指针、评测基线和不可逆外部授权。

## 7. 跨平台对照

| 平台 | 安装形态 | 原地修改 | 迭代数据根 |
|---|---|---|---|
| macOS | `.app` / `.dmg` | ❌ 破坏签名；Hardened Runtime；App Translocation | `~/.trilobite` |
| Windows | NSIS `.exe`（per-machine 需 UAC；可 per-user） | ⚠️ 技术可行但不该（Authenticode 失效、杀软/卸载完整性） | `%APPDATA%` 等价目录 |
| Linux | AppImage / `.deb` / `.rpm` / Flatpak / Snap | ❌ AppImage 只读挂载、Snap/Flatpak 不可变；deb/rpm 需 sudo | `~/.trilobite` 等价目录 |

平台差异只影响**外壳形态与摩擦**，不影响分层。Linux 部分形态更严格，Windows 摩擦更大。代际机制（UI/Python）跨平台同构，只需替换 `app_data_dir`。

## 8. 不可变边界（安全）

安装包内的以下内容属于监督层，被进化的 Organism 不得修改：

- 凭据/Keychain 读取边界；
- generation 指针与晋升/回退实现；
- 评测基线与晋升规则；
- 监督器自身；
- 外部不可逆副作用的授权边界。

## 9. 现状与缺口

- **implemented**：Host 自定义协议、generation 指针、UI-only build 晋升/回退、受管 Node/UI 工具链 catalog 与按需下载、candidate 隔离、源码运行时快照。
- **experimental**：baseline 经自定义协议加载（当前依赖 `TRILOBITE_BASELINE_UI_DIST` 等环境变量；双击场景需 Supervisor 自动接线）；Windows 目录联接回退（未实机验收）。
- **planned**：
  1. 平台安装包（macOS `.app`/`.dmg`、Windows NSIS、Linux AppImage）与签名/公证；
  2. Supervisor 自动代际接线（启动时从数据根解析，不依赖环境变量）；
  3. bundled CPython sidecar 与 Python 蓝绿代际；
  4. 评测基线、隔离工作树、官方源码/工具链 manifest；
  5. Rust Host 演进（官方基础版升级路径，非本地代际）。

## 10. 下一步建议

优先补三块，即可实现「装进系统 + 自迭代」：

1. 把 Host 打成平台安装包（自用可先 ad-hoc 未公证）；
2. Host 启动路径内建 Supervisor 自动代际解析（含 bundled baseline 注册）；
3. bundled CPython sidecar 构建并作为安装包资源。

三项完成后，各平台均可在不重编/不重装外壳的前提下演进并回退 UI/Python 代际。
