# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：收口完成（2026-09-28）——Reasoning 修复四项验收全部通过；下一 Sprint 待选定
**目标**：在保留 Python sidecar、LangChain `get_llm()` 与现有凭据边界的前提下，修复 OpenCode DeepSeek 真实 reasoning stream 丢失，并建立可覆盖多供应商的推理归一化、provider/protocol adapter registry 与原始流式契约回归。
**完成标准**：`feat-reasoning-opencode-deepseek-adapter`、`feat-reasoning-normalization`、`feat-reasoning-provider-adapter-registry`、`feat-reasoning-stream-contract-tests` 四项验收全部通过；真实 OpenCode DeepSeek high 档能展示来自 provider 的 reasoning，且 thought/text/tool call 不串流、不重复。
**默认 Session 阶段**：BUILD
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**当前有效决策**：`docs/design/2026-09-28-reasoning-stream-compatibility-plan.md`；不为本次修复引入 Node 模型网关或整体迁移到 Vercel AI SDK。
**实现顺序**：OpenCode DeepSeek 专用适配 → canonical reasoning delta → provider/protocol adapter registry → raw streaming contract fixtures。
**现有代码基线**：`core/llm.py` 已有 ChatDeepSeek/ChatAnthropic/ChatOpenAI 分派；`core/inference.py` 已能发送 DeepSeek high 档；`agents/research_agent.py` 已有 thought/token 流，但 reasoning 结构解析不完整。
**本阶段明确不做**：重写 ReAct、改变凭据/授权边界、引入第二套 Node 推理进程、声称展示供应商未返回的隐藏思维链。
**保留约束**：凭据、授权、审计、不可逆外部副作用、监督器和回退边界继续遵守项目不可变安全规则，但不预设新的伙伴内部架构。
**回退记录**：当前 `main` 已直接回到普通对话基线 `f670af78d58f30ffa708d565fa65ed884a3e1bea`；其后的委派实现不再保留在当前分支。
**分支**：`feat/companion-minimal-desire-loop`
**上一阶段未收口（暂不阻塞）**：伙伴核心重新定位仍为 Proposed；`feat-companion-chat-mvp-verify`、`feat-opt-context-verify`、`feat-chat-context-usage-meter`、`feat-process-guidance-verify`、`feat-runtime-node-windows` 仍为 passes=false，本阶段不处理。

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
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | **历史方案已归档**：曾完成 Slice A+C；不再作为伙伴智能体的待恢复路线，新设计可独立评估现有代码是否保留或退役 |
| Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B） | 2026-09-15 | **完成**：11 项全部通过（stable id / per-conversation store + 应用级 chatRunClient / 授权队列 / sidecar 准入 / Host 历史原子写 / ChatRunSupervisor + SQLite 账本 / 可重放 events API / 断线重连与 interrupted UI）；Slice C 记入 backlog 待评估 |
| 可观测性与统一日志（Observability & Unified Logging） | 2026-09-15 | **完成**：8 项全部通过（JSONL 契约/脱敏/轮转、Host+Sidecar+UI 三层落盘、跨层 run_id 关联、read_logs API 与 Agent 工具、error 日志传感器） |
| 软件工程运行时（Software Engineering Runtime · KISS） | 2026-09-15 | **完成**：9 项全部通过（文档真相源、AGENTS/CLAUDE 分层发现注入、repo 只读探测+建议命令、`read_file` content_hash、`edit_file` expected_hash/stale_revision、`search_files` ignore+regex+glob、`shell_exec` 进程组终止/取消/输出上限、验证提示词、bootstrap 验收） |
| Reasoning / Thinking 流兼容性修复 | 2026-09-28 | **完成**：4 项全部通过（OpenCode DeepSeek 专用适配、canonical reasoning 归一化、provider/protocol adapter registry、raw 流契约 fixtures + GUI 实机冒烟）；OpenCode `deepseek-v4.1-flash` + high 真实 reasoning 持续输出，thought/text/tool 不串流不重复 |
