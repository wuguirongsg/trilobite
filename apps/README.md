# 协作应用

`apps/` 承载可独立开窗、由用户和主智能体共同操作的产品应用。对话统一使用主智能体，各应用保留操作界面和必要的协作状态。

| 目录 | 应用 | 构建边界 |
| --- | --- | --- |
| `browser/` | 现有 Tbrowser CEF 浏览器 | 保留独立 Cargo workspace；`scripts/tbrowser-build.sh` / `.ps1` |
| `terminal/` | 人机协作终端 | 根 Rust workspace 会话内核；`ui/` 为 pnpm 前端包，由主宿主独立开窗 |

`src-tauri/` 保留可信窗口入口、凭据/授权和进程生命周期边界，`sidecar/` 保留主智能体工具适配，`crates/` 承载实际共享的基础设施。`experiments/` 继续用于研究和短期验证。

浏览器在 2026-12-23 从 `experiments/cef-browser/` 搬到此处；二进制名称、profile 及用户数据根不变。历史验证文档中的旧路径是当时证据，开发入口以这里和当前脚本为准。

终端功能及验收状态以 `.harness/state/features.json` 为准，实施顺序见 `docs/design/2026-12-23-collaborative-terminal-plan.md`。
