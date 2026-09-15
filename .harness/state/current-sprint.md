# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B）
**目标**：不同 conversation 可并行执行，同一 conversation 同一时刻只允许一个活动回合；每个运行有独立 run_id、状态、事件序列、取消句柄与授权请求。首版不支持同一 conversation 内多个回答同时生成。交付 Slice A（进程内可用并行：前端 per-conversation run map、应用级 ChatRunClient、独立授权队列、Host 历史原子写、sidecar 准入）+ Slice B（可重连后台运行：ChatRunSupervisor、SQLite run/event 账本、可重放 SSE API、重启 interrupted 语义）。
**完成标准**：features.json 中本阶段条目 passes = true（feat-chat-parallel-slice-b-verify 收口）
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格/决策**：`.harness/registry/decisions/2026-09-14-multi-conversation-parallel-runs.md`
**计划（Slice A+B，11 项）**：
- A0 身份：`feat-chat-message-identity`
- A1-A3 前端：`feat-chat-conversation-store`、`feat-chat-run-client`、`feat-chat-auth-attention-queue`
- A4-A5 后端/宿主：`feat-chat-admission-control`、`feat-conv-history-atomic-write`
- A 收口：`feat-chat-parallel-slice-a-verify`
- B 运行账本：`feat-chat-run-supervisor`、`feat-chat-run-events-api`
- B 重连 UI：`feat-chat-run-reconnect-ui`
- B 收口：`feat-chat-parallel-slice-b-verify`
**后续（不在本轮）**：Slice C 共享资源并发安全（工作区写冲突、JSON store 并发、Provider 限流诊断）记入 backlog「待评估」，另立迭代。
**分支**：`feat/chat-parallel-runs`
**上一阶段**：OrganismCore V1 · 可见的 SNN 自驱探索（**暂停**：Slice A+C 已完成，`feat-organism-restart-recovery`、`feat-organism-participation-verification`、`feat-organism-mvp-verify` 仍 passes=false，待恢复）；Phase 5 · 自主事件存储与观察详情（5 项已通过）；Phase 4 · 发布运行时（`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停）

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
| Phase 5 · 自主事件存储与观察详情（Autonomy Event Store） | 2026-09-11 | 事件迁入 SQLite（`events.db`）、保留策略、游标分页 API、全屏观察详情页、`consult_world` 时间范围查询（5 项全部通过） |
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | **暂停**：Slice A+C 完成（协议/存储/实验室/服务/API/UI/学习/发现）；剩 restart-recovery / participation-verification / mvp-verify 未完成，待恢复 |
| Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B） | 2026-09-15 | **完成**：11 项全部通过（stable id / per-conversation store + 应用级 chatRunClient / 授权队列 / sidecar 准入 / Host 历史原子写 / ChatRunSupervisor + SQLite 账本 / 可重放 events API / 断线重连与 interrupted UI）；Slice C 记入 backlog 待评估 |
