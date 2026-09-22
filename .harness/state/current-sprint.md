# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：伙伴独立对话 MVP（独立窗口 + 隔离会话 + 完整 ReAct）
**目标**：从 `d9f2062` 基线重新建立最小可信伙伴入口：提供真正独立的 Tauri「Trilobite 伙伴」控制中心窗口；在统一 Conversation 协议中以 `companion` namespace 严格隔离伙伴与主 Research Agent 的对话列表；伙伴直接复用现有 `/chat/runs`、ChatRunSupervisor、Research Agent ReAct、工具、授权、停止和重连能力，先证明普通伙伴对话与工具执行完整可用。
**完成标准**：`feat-companion-window-shell`、`feat-companion-conversation-namespace`、`feat-companion-chat-ui`、`feat-companion-react-runtime`、`feat-companion-chat-mvp-verify` 均为 passes=true，并完成真实 Tauri 应用中的项目绑定、多步工具 ReAct、关闭重开恢复与双 namespace 隔离冒烟。
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格/决策**：
- 最小实施计划：`docs/design/2026-09-22-companion-chat-mvp-plan.md`
- 独立 UI 基线：`docs/design/2026-09-20-companion-ui-and-window-system.md`
- 工具同构决策：`.harness/registry/decisions/2026-09-20-companion-tool-parity-visible-trace.md`
**计划（5 项，严格串行收口）**：
- 窗口壳：`feat-companion-window-shell`
- 会话隔离：`feat-companion-conversation-namespace`
- 对话界面：`feat-companion-chat-ui`
- ReAct 执行：`feat-companion-react-runtime`
- 真实应用验收：`feat-companion-chat-mvp-verify`
**实现顺序**：先独立窗口和 Host namespace，再接对话 UI，最后复用现有 Chat Run；每项完成后独立提交，不同时引入自主域模型。
**本阶段明确不做**：Research Agent 委派、Direction/Concern/Workstream、OutcomeRouter、AchievementReview、定时/事件触发、Orb、Quick Panel、主动通知、独立 Companion Runtime、SNN。
**存储裁决**：使用统一 Conversation schema + Host 强制 namespace 隔离，不复制第二套不兼容存储；旧记录缺省为 `main_agent`，伙伴会话 id 为 `companion:<uuid>`。
**回退记录**：过大的 P3 原型保存在 `codex/archive-companion-p3-prototype`；当前 `main` 从 `d9f2062` 重新实施。
**分支**：`main`
**上一阶段未收口（暂不阻塞）**：`feat-opt-context-verify`、`feat-chat-context-usage-meter`、`feat-process-guidance-verify`、`feat-runtime-node-windows` 仍为 passes=false，本 Sprint 不处理。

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
| Phase 4 · 发布运行时（Release Runtime） | — | 部分完成：受管 Node/工具链、baseline generation、catalog 已就绪；`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停（本阶段不处理） |
| Phase 5 · 自主事件存储与观察详情（Autonomy Event Store） | 2026-09-11 | 事件迁入 SQLite（`events.db`）、保留策略、游标分页 API、全屏观察详情页、`consult_world` 时间范围查询（5 项全部通过） |
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | **暂停**：Slice A+C 完成（协议/存储/实验室/服务/API/UI/学习/发现）；剩 restart-recovery / participation-verification / mvp-verify 未完成，待恢复 |
| Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B） | 2026-09-15 | **完成**：11 项全部通过（stable id / per-conversation store + 应用级 chatRunClient / 授权队列 / sidecar 准入 / Host 历史原子写 / ChatRunSupervisor + SQLite 账本 / 可重放 events API / 断线重连与 interrupted UI）；Slice C 记入 backlog 待评估 |
| 可观测性与统一日志（Observability & Unified Logging） | 2026-09-15 | **完成**：8 项全部通过（JSONL 契约/脱敏/轮转、Host+Sidecar+UI 三层落盘、跨层 run_id 关联、read_logs API 与 Agent 工具、error 日志传感器） |
| 软件工程运行时（Software Engineering Runtime · KISS） | 2026-09-15 | **完成**：9 项全部通过（文档真相源、AGENTS/CLAUDE 分层发现注入、repo 只读探测+建议命令、`read_file` content_hash、`edit_file` expected_hash/stale_revision、`search_files` ignore+regex+glob、`shell_exec` 进程组终止/取消/输出上限、验证提示词、bootstrap 验收） |
