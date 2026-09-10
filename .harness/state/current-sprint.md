# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Runtime Foundation · Phase 1
**目标**：把散落在 `lib.rs`/`sidecar.rs`/`local_ai.rs` 的实例与子进程所有权收敛为 RuntimeInstanceManager；消除端口探测竞争，隔离 candidate 的托盘/快捷键/外部副作用，并保证进程树可完整清理。
**完成标准**：features.json 中本阶段所有条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：（由 RELEASE 阶段更新）
**规格**：`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`
**计划**：（Phase 1 条目见 features.json）
**上一阶段**：Generation 0 → Generation 1 · 最小自主探索闭环

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
