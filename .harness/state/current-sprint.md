# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Runtime Foundation · Phase 2
**目标**：让 Host 通过带 per-instance nonce 的自定义协议加载外部、已校验的 generation `ui/dist`；支持 UI-only build、原子切换与 `candidate → previous-good → baseline` 回退；删除 loopback broad remote IPC 授权，Vite 仅作显式开发模式。
**完成标准**：features.json 中本阶段所有条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：（由 RELEASE 阶段更新）
**规格**：`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`
**决策**：`.harness/registry/decisions/2026-09-10-ui-generation-protocol-and-auth.md`
**计划**：（Phase 2 条目见 features.json）
**上一阶段**：Runtime Foundation · Phase 1

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
| Runtime Foundation · Phase 2 | 2026-09-10 | 自定义协议加载外部 UI dist、generation 指针、UI-only build 原子切换/回退、移除 broad loopback IPC 授权 |
