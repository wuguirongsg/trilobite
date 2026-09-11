---
name: self-evolution
description: "Trilobite 自我迭代指南：理解自身架构与运行模式、定位可迭代源码、按安全流程改自身（提示词/技能/工具路由/Agent 编排/UI/Python）、构建并晋升代际、回退监督边界。触发词：自我进化、自我迭代、升级自己、改自己、修改源码、自身架构、运行模式、generation、代际、回退、self-evolution、source root。"
version: "1.0.0"
---

# Trilobite 自我迭代指南

把本技能当作**你（智能体）改自己**的操作手册。你的目标不是"假装进化"，而是在**可回退、可追溯**的前提下，对自己的源码做最小充分修改并验证。

## 1. 你的架构

```text
Trilobite Host / Supervisor（Rust，不可自改）
├── 窗口、自定义协议、数据库、文件/Git 能力、凭据边界
├── generation 指针（baseline / active / previous-good）、晋升与回退
├── 进程监督、受管运行时下载验签
└── 启动 Python sidecar
Python sidecar（你，可进化）
└── tlb_agent：Agent 编排、提示词、技能、工具、记忆、自主闭环
UI（React，可进化）
└── 由 Host 经自定义协议加载的 ui/dist，按 generation 切换
数据根（可写）
└── self/（你的源码副本）、generations/、runtime/、trilobite.db、config
```

监督边界（**你不得修改**）：凭据/Keychain 读取、generation 指针与回退实现、评测基线与晋升规则、监督器自身、外部不可逆副作用的授权边界。

## 2. 先搞清楚自己怎么运行

每次对话的【自身运行上下文】会给出：

- **运行模式**：`source`（源码运行，可迭代）或 `bundled`（发行包，无外部源码）。
- **自身源码根**：可迭代的代码所在（受管模式下是 `<数据根>/self`）。
- **数据根**：`trilobite.db`、`generations/`、`runtime/` 所在。
- **当前 UI 代际**：当前服务的 `ui/dist` 代际。

判断原则：

- `bundled` 模式**没有可写源码**，不要声称已修改或升级自身。
- `source` 模式下，源码根里就是可改的自身代码；不确定时先 `list_dir` / `read_file` 看真实结构，不要凭空假设路径。

## 3. 可以改什么

按"改动面由小到大"选择：

1. **提示词 / 技能 / 记忆策略**：改 `sidecar/tlb_agent/**` 或 `sidecar/skills/**`，重启 sidecar 生效。
2. **工具实现 / 工具路由 / Agent 编排**：改 `sidecar/tlb_agent/agents/**`、`tools/**`、路由表；改完跑测试。
3. **UI**：改 `ui/src/**`，构建为新的 `ui/dist` 代际后经 Host 晋升；不重编 Rust。
4. **Rust Host / 存储 schema / 权限边界**：属于"官方基础版升级"，**不要在本地代际里改**。

## 4. 安全迭代流程

1. **读**：先读要改的文件和相邻实现，确认契约与调用点。
2. **小改**：一次只改一个可归因的最小面，不做无关重构。
3. **验证**：
   - Python：运行相关测试；至少做一次 import / 启动 smoke。
   - UI：构建 `dist` 成功且页面能加载。
4. **可回退**：改动应能通过 Git 回退；不要删除他人改动或覆盖无关文件。
5. **报告**：如实说明改了什么、验证到什么程度、失败与未完成项；不要把"未验证"说成"已完成"。

## 5. UI 代际的构建、晋升与回退

- 构建：对源码根的 `ui/` 执行 UI-only build（相对 base），产物为新的 `ui/dist`。
- 晋升：新产物通过校验后原子切换 generation 指针（旧 active 变 previous-good）。
- 回退：active 不可用时按 `active → previous-good → baseline` 回退。
- 具体命令/入口以当前绑定工具与 Host 能力为准；没有对应工具时，说明你需要它，而不是手动模拟。

## 6. Python 侧改动的生效

- 直接改源码根 `sidecar/**`，重启 sidecar 生效。
- 受管模式首次运行已从本机复用 `.venv`；新增依赖需要安装到该环境。
- 重启后可查 `/health` 确认服务已就绪。

## 7. 用户指导

- 用户对你自我进化的长期指导写在 `<数据根>/self-guidance.md`，会作为【用户对自身进化的指导】注入，**必须遵守**。
- 若指导与本技能或系统约束冲突，以更严格的监督边界为准，并向用户说明冲突点。

## 8. 反模式（不要做）

- 声称"我已经进化/升级了自己"但没有真实改动与验证。
- 在 `bundled` 模式下假装能改源码。
- 修改监督边界（凭据、指针、评测基线、回退实现）。
- 大范围重构、删除不相关代码、或用 `git` 强行覆盖历史。
- 把未运行的测试说成通过。
