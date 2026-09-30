# 当前阶段目标

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：伙伴三方对话与三列工作台（2026-09-30，用户确认设计并要求拆分实施）
**目标**：将用户↔B 正常对话、B↔A 持久双向消息、A ReAct 执行、用户运行中插话与三列同屏工作台落地；先完成可信消息账本与执行 lane，再接 B/A 调度、修订控制、界面和真实应用验收。
**完成标准**：按 `docs/design/2026-09-30-companion-three-party-implementation-plan.md` 的 C01–C07 验收；消息身份、幂等、项目/权限隔离、自动往返、插话及重启恢复须有回归与真实 Tauri 证据，完成状态只以 `features.json` 为准。
**默认 Session 阶段**：BUILD
**本期范围**：A/B 任务仍有具体目标与完成信号，由 B 从用户方向建立；B 的长期自主驱动欲望及无用户输入时的新目标生成延后设计和实施。沿用人工工具审批，不纳入自动审批 Reviewer。
**上一 Sprint 交接（Windows，未收口）**：原 Windows 工具适配完成与未完成状态均保留在 `features.json`；W08 真实相机/主伙伴避让/DPI、W14 macOS/真实 Tauri/干净机器证据及 W09/W10/W13 延期项独立跟进，不能因 Sprint 切换宣称通过。原计划及证据见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`、`docs/testing/2026-09-29-windows-tools-p1.md`。
**Windows 阶段范围调整（2026-09-29）**：TikZ/LaTeX 导出 W09、视频生成/预览 W10 延期；共享 Hook W13 保持原样，其未提交改动已全部撤回；三项保留 passes=false，综合验收移除 W10/W13 依赖。其余设备/macOS/应用/干净机器证据独立补齐。
**Windows 阶段交接**：W01–W07、W11/W12 已满足单项验收（状态只以 features.json 为准）；路径/可信根、脚本/编码/ignore、下载、真实环境/UA 与文件链接的原生 Windows 组合 385/前端 27 通过、TypeScript 通过。W08 仅设备名称/诊断/取消恢复增量，真实相机/主伙伴避让/DPI 待验；W14 CI 配置已准备，macOS/真实 Tauri/干净机器证据待补；W09/W10/W13 延期，共享 Hook/调用配置已核对无差异。证据见 `docs/testing/2026-09-29-windows-tools-p1.md`，首批见 `docs/testing/2026-09-29-windows-tools-adaptation.md`。后续独立补设备/应用/macOS 实机证据，不触碰共享 Hook；新代码需重新加载，原语音实机状态保留。
**W01 后续修复**：用户截图暴露固定 30 秒不适合构建和超时卡片误报成功；已改为默认 120 秒、`timeout_seconds` 1–600 秒，直接前台受管执行，超时保留日志并发送失败状态。补充原生 217/前端 15 回归通过，含实际 31 秒命令和截图同类后台管道复现；待重启 sidecar，未宣告真实 Cargo/桌面验收。见 `docs/testing/2026-09-29-shell-timeout-fix.md`。
**Windows 阶段授权与排期**：用户曾要求按审计建议拆任务、排优先级并开始适配；计划见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`，原审计见 `docs/testing/2026-09-29-windows-agent-tools-audit.md`。
**Windows 阶段有效决策**：每命令私有 Job + 启动门；POSIX 保留 session/process group；默认 cmd.exe 与显式 PowerShell；授权复杂语法保守要求确认，内部 worker 固定 UTF-8，文件编辑不整体改换行。详见适配计划。

## 上一阶段交接（语音，保留）

基础闭环见 `docs/testing/2026-09-28-voice-cloud-mvp.md`，执行旁白见 `docs/testing/2026-09-29-agent-live-commentary.md`；真实云端/主伙伴窗口、done 前出声、模型公开旁白生效率、延迟与打断恢复仍须按原验收标准收口。
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**语音阶段有效决策**：docs/design/2026-09-28-voice-cloud-mvp-and-local.md、docs/design/2026-09-29-agent-live-commentary.md 与 docs/design/2026-09-29-spoken-expression-layer.md。增量为工具轮模型旁白/异步播放，不先新增说话工具。第二阶段 SenseVoice/Kokoro，本期不做。
**本次授权增量**：docs/design/2026-09-29-expressive-agent-commentary.md；实测确认可选标签全部被省略后，加强说旁白时选白名单语气的要求、直接交流正反例、合成演绎指令；增加临时同正文语气试听。代码/回归与人工听感分开验收，不增加逐句 LLM。
**最新授权（优先于上条历史限制）**：用户确认实施 docs/design/2026-09-29-spoken-expression-layer.md；保留语气解析/合成/试听/播放基线，将口语创作转入独立无工具 LLM 上下文，经现有旁白请求异步生成，每条选中的进展增加一次调用。字幕与声音同稿，任务模型只提供公开进展；本次新增 feat-voice-spoken-expression*。
**增量交接**：独立表达代码与后端 184/前端 248 回归、TypeScript/生产 UI/最新 debug 测试包通过；完全退出后打开本仓新包并应用/重启 sidecar，使用 `docs/testing/2026-09-29-spoken-expression-layer.md` 新多步任务，比较口语措辞、同稿字幕、音色响应、额外延迟与主/伙伴打断。feat-voice-spoken-expression 已完成；新表达及既有三项实机验收保持 false。
**实现顺序**：已交付云端代码基线 → 工具轮 commentary 与来源校验 → 有界播放与字幕 → 隔离口语表达 → 当前 DeepSeek/豆包实机验收；新增完成标准见 feat-voice-live-commentary-*。
**现有代码基线**：Tauri/React、Python sidecar、现有 ChatRun 账本与 get_llm()。
**本阶段明确不做**：本地模型、唤醒词、自动发送、声音复刻、全双工；不重写 ReAct 或 Keychain。
**保留约束**：凭据、授权、审计、不可逆外部副作用、监督器和回退边界继续遵守项目不可变安全规则，但不预设新的伙伴内部架构。
**回退记录**：当前 `main` 已直接回到普通对话基线 `f670af78d58f30ffa708d565fa65ed884a3e1bea`；其后的委派实现不再保留在当前分支。
**分支**：`main`（2026-09-29 本次代码交付所在分支）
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
