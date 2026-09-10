# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Runtime Foundation · Phase 3（legacy 清理 + protocol crate）
**目标**：删除已无生产调用的 inknote 遗留链路（文章采集、Agent 手写、退役图谱、note_operations）；创建 `crates/trilobite-protocol` 承载版本化 DTO/协议，先建接口不改行为。runtime/capability crate 迁移与 tauri 收敛记入 backlog 待后续。
**完成标准**：features.json 中本阶段所有条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：（由 RELEASE 阶段更新）
**规格**：`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`
**清理审计**：`docs/design/2026-09-08-legacy-note-dead-code-cleanup.md`
**决策**：`.harness/registry/decisions/2026-09-10-phase3-legacy-cleanup-scope.md`
**计划**：（Phase 3 条目见 features.json）
**上一阶段**：Runtime Foundation · Phase 2

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
| Runtime Foundation · Phase 2 | 2026-09-10 | 自定义协议加载外部 UI dist、generation 指针、UI-only build 原子切换/回退、移除 broad loopback IPC 授权 |
| Runtime Foundation · Phase 3（首批） | 2026-09-10 | 删除采集/手写/退役图谱/note_operations 遗留链；新建 trilobite-protocol crate（instance/generation schema） |
