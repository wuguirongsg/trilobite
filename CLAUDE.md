# Trilobite — Claude Code 工作规范（兼容导入）

> 本文件**只保留 Claude 专属差异**。通用工作规范、架构约束与工程规则以 `AGENTS.md` 为**唯一权威**，请先读它。
> 不要在本文件重复 `AGENTS.md` 或 `.harness/` 的内容；任何功能状态以 `.harness/state/features.json` 为准。

@AGENTS.md

## Claude 专属补充

- Session 边界：开始前读并执行 `.harness/SESSION_START.md`，结束前读并执行 `.harness/SESSION_END.md`。
- 文档真相源：`README.md` = 产品与开发入口（不复制生命周期状态）；`AGENTS.md` = 项目规则主权威；`docs/` = 需求与设计文档；`.harness/` = 过程状态。
- 代码主目录：桌面层 `src-tauri/` + `crates/`；智能层 `sidecar/tlb_agent/`；前端 `ui/src/`。
- 中文优先：用户面对话、commit message、文档默认简体中文；标识符与代码注释用英文。
- 修改代码后运行相关验证（见 `AGENTS.md` 的工程规则）；无法验证时如实说明未验证范围。
