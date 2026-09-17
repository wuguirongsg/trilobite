# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：项目开发过程模型 · 增量 1（开发日志 + 完成合约门控）+ 优先优化（运行抖动 / 跨回合工具历史 / 会话上下文只注入一次）+ 对话上下文用量计 MVP
**目标**：为项目开发补上可追溯的"留痕"与不可自欺的"完成合约"——引入 append-only 开发日志（决策/约束/运行摘要/拒收/里程碑）与运行纪律（brief + 运行时兜底 run_summary）；为任务/需求引入完成合约字段（证据类型、只前进的完成状态、证据引用）并由**不可进化的运行时门控**保证执行者永不置 verified、程序化证据必须新鲜且退出码为真；并在 Agent 输入区显示由 sidecar 统计的模型上下文用量。
**完成标准**：features.json 中本阶段 8 项 `feat-proc-*` 全部 passes = true（feat-proc-completion-verify 收口），4 项 `feat-opt-*` 全部 passes = true（feat-opt-context-verify 收口），`feat-chat-context-usage-meter` passes = true，以及 3 项 `feat-process-*`（A/B 指导层）全部 passes = true（feat-process-guidance-verify 收口）。
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**规格/决策**：
- 过程模型总纲：`docs/design/2026-09-15-project-development-process-model.md`
- 实现设计：`docs/design/2026-09-15-project-process-implementation.md`
**计划（8 项）**：
- 开发日志：`feat-proc-dev-log-store`、`feat-proc-dev-log-api`、`feat-proc-dev-log-tools`
- 运行纪律：`feat-proc-run-discipline`
- 完成合约：`feat-proc-completion-fields`、`feat-proc-verifier-gate`
- 界面：`feat-proc-dev-log-ui`
- 收口：`feat-proc-completion-verify`
**过程指导层（A/B，2026-09-17 追加）**：
- 设计：`docs/design/2026-09-17-process-guidance-and-discipline.md`（C/D 已实现，本组只补 A/B）
- 指导提示词：`feat-process-guidance-prompt`（七阶段步骤规则 + 当前阶段注入 + `process_guidance_loaded`）
- 手册技能：`feat-process-skill`（**单一** `sidecar/skills/project-process/SKILL.md`，项目运行优先加载）
- 收口：`feat-process-guidance-verify`（行为验收；纯提示词+技能，无 DB/Host 改动）
**优先优化（插入本 Sprint，先做 · 2026-09-16）**：
- **顺序**：先 `feat-opt-chat-run-no-duplication`（用户可见的运行抖动/重复渲染，P0），再 `feat-opt-tool-history-context` 与 `feat-opt-session-context-once`（可合并为「会话上下文装配」增量），最后 `feat-opt-context-verify` 收口。
- **附加（2026-09-16 16:50）**：`feat-opt-devlog-run-summary-noise` 开发日志运行摘要降噪——兜底 run_summary 仅异常运行写入（失败 / 有 error 事件）；开发日志默认视图「主要记录」隐藏 run_summary，`all` 保持字面全部。已完成 passes=true。
- 抖动根因（已定位，UI 侧）：`AgentPanel` 挂载 `restoreChatRuns` 在 HMR/重挂时重复执行 + `reconnectChatRun` 以 `after_seq=0` 重放且不清空消息 + `consumeRunStream` 不按 seq 去重 + 旧消费者未 abort。证据：`runs.db` 事件账本干净无重复。
- 决策依据：`decisions/2026-09-16-tool-history-in-context.md`。
- 详细背景与验收见 backlog「优先优化（Next）」区。
**对话上下文用量计 MVP（用户确认 · 2026-09-16）**：
- 条目：`feat-chat-context-usage-meter`；范围为设计文档 Slice A–C（窗口配置、计量事件、UI/持久化），不含 Slice D token 预算压缩保护。
- 规格：`docs/design/2026-09-16-chat-context-usage-meter.md`。
**分支**：`feat/proc-model`
**本增量边界（已裁决）**：
- 门控 v1 仅做 **programmatic 机械档 + 执行者不可自评**；语义档（独立验证运行）推到**增量 2**。
- 任务↔需求沿用现有分离表 `task_links`（link_type=requirement），**不新增 `tasks.req_id` 列**，零数据迁移；"一任务一需求"按需加唯一性校验。
- UI 纳入本增量（条目 `feat-proc-dev-log-ui`）。
**下一增量（待规划）**：增量 2 = 阶段 + 方向区 + 资料扩展；增量 3 = 阶段技能 + Profile；增量 4 = 发布/回顾产物。见 backlog `待评估`。
**上一阶段**：软件工程运行时（KISS）（9 项通过，2026-09-15）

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
