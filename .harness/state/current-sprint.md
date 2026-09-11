# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Phase 5 · 自主事件存储与观察详情（Autonomy Event Store）
**目标**：把自主事件从"200 条上限的扁平 JSONL"迁到 sidecar 自有 SQLite（保留 `min(2 年, 10 万条)`），提供游标分页的观察详情页，并让 `consult_world` 支持按时间范围查询历史观察。
**完成标准**：features.json 中本阶段条目 passes = true
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格**：`docs/design/2026-09-11-autonomy-event-store.md`
**决策**：2026-09-11 用户确认（面板入口全屏页 / 硬编码保留常量 / `days` 参数 / 独立阶段）
**计划**：`feat-autonomy-event-store`、`feat-autonomy-event-retention`、`feat-autonomy-events-api`、`feat-autonomy-observations-page`、`feat-world-consult-time-range`
**上一阶段**：Phase 4 · 发布运行时（`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停待具备条件后继续）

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
| Runtime Foundation · Phase 3b | 2026-09-10 | trilobite-runtime/capability/legacy 三个 crate；配置入 runtime；Note 模型+FsStorage 入 legacy；删除 inknote-core/inknote-storage |
| Note 域退场（Workspace 文件语义收口） | 2026-09-11 | 前端迁移到工作区文件语义（quick capture/plan/chat 引用/项目引用/app 路由/回收站）；删除 Note 后端命令、noteStore、types.ts Note 类型、sidecar note 工具与 trilobite-legacy |
| Phase 4 · 发布运行时（Release Runtime） | — | 部分完成：受管 Node/工具链、baseline generation、catalog 已就绪；`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停 |
| Phase 5 · 自主事件存储与观察详情（Autonomy Event Store） | — | 进行中 |
