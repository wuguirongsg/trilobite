# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：OrganismCore V1 · 可见的 SNN 自驱探索（MVP 闭环优先）
**目标**：交付可见的 SNN 自驱探索闭环 MVP：真实工作区探索 + 探索实验室同版，SNN 选择对象/动作、反馈改变读出与后续选择、过程与证据可审计。MVP 暂不启用运行时间/token 预算门控（仅预留接口），保留单次调用存活性超时；学习证据只在实验室验收，统计优越性推迟为后续 gate。
**完成标准**：features.json 中本阶段条目 passes = true（feat-organism-mvp-verify 收口）
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格**：`docs/design/2026-09-12-organism-core-v1.md`（第 19 节 MVP 修订）
**决策**：`.harness/registry/decisions/2026-09-12-organism-v1-mvp-scope.md`
**计划（Slice A→E，17 项）**：
- A 基础：`feat-organism-models-store`、`feat-organism-lab-adapter`、`feat-organism-service-loop`、`feat-organism-api`、`feat-organism-process-ui`
- B SNN：`feat-organism-snn-policy`、`feat-organism-action-space`、`feat-organism-frontier-scan`
- C 学习：`feat-organism-readout-learning`、`feat-organism-predictor-evaluator`、`feat-organism-lab-closed-loop`
- D 真实接入：`feat-organism-workspace-explorer`、`feat-organism-discoveries`、`feat-organism-workspace-e2e`
- E 硬化：`feat-organism-restart-recovery`、`feat-organism-participation-verification`、`feat-organism-mvp-verify`
**分支**：`feat-organism-core-v1`
**上一阶段**：Phase 5 · 自主事件存储与观察详情（5 项已通过）；Phase 4 · 发布运行时（`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停待具备条件后继续）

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
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | 进行中：Slice A 起步（协议/存储/实验室/服务/API/UI）；无预算门控，学习证据实验室验收 |
