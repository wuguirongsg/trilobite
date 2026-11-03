# 伙伴 A/B 自驱运行：架构评估与长期自驱差距

日期：2026-11-02（Asia/Shanghai）。阶段：RETRO / 源码与账本核对。状态：评估与 proposed 建议，不修改运行代码、真实目标、features 或 Sprint。

本文是对以下三份已有复盘的**增量与修正**，不重复其结论：

- `.harness/registry/decisions/retro-2026-10-24-companion-gap-review.md`
- `.harness/registry/decisions/2026-10-22-companion-runtime-governance.md`（Claude Science 机制借鉴）
- `.harness/registry/decisions/retro-2026-10-31-ai-scientist-gap.md`

口径遵循 AGENTS.md：区分 implemented / experimental / planned。`features.json` 仍是完成状态的唯一权威；本文所述"缺陷"是设计判断，不改变任何 passes。

## 0. 结论摘要

**一句话判断：** 目前的 A/B 是一套"事件驱动的、带版本门的、会在每次醒来时重新读账本的多轮对话系统"，控制面（授权、版本、幂等、暂停语义）做得很扎实；但它**还不是一个能无人值守长跑的系统**。距离长跑差的不是"更聪明"，而是**四类基础设施**：独立监督、真实预算、长耗时作业模型、科学/验收层面的独立核验。

**我认为的致命项（会让"长期自驱"在设计层面不成立）共 5 条，按严重度：**

| # | 致命项 | 一句话 | 证据强度 |
|---|---|---|---|
| F1 | 调度器是单点、单线程、串行，且全部在 sidecar 同一事件循环内 | 一次 B 认知轮次阻塞整个调度；循环自身卡死没有任何外部人发现 | 源码确认 + 账本佐证 |
| F2 | 没有墙钟/进展超时，也没有真实费用预算 | 单次 B 轮最长 20 分钟、A 轮最长 29 分钟已发生；预算只数工具次数 | 源码确认 + 账本佐证 |
| F3 | 验收的"独立性"是形式上的：同一模型、同一上下文来源、自己给自己判 | 完成判定 = B 的模型对 A 的自述 + 工具回执做一次结构化输出 | 源码确认 |
| F4 | 没有长耗时作业（job）抽象，shell 硬上限 600 秒且禁后台 | 无法承载训练、批量实验、远程计算、等待外部事件的任务 | 源码确认 |
| F5 | 状态与证据存储没有收敛机制：账本单库已 801MB / 392 万事件，且每轮重放历史 | 运行越久，每轮上下文装配越贵，单库 SQLite 成为共享瓶颈 | 账本实测 |

**必须先说清的反面：** 不要把这些理解成"设计整体错了"。控制面的几项设计（版本门、持久幂等、用户暂停不可被 B 绕过、完成证据必须引用成功工具回执）是对的，且是长跑的必要前提，应当保留。问题是它们**只覆盖了"不要做错事"，没覆盖"要持续做对事、而且能被外部发现做不下去了"**。

## 1. 当前架构（我核对到的实际形态）

### 1.1 组成

- **B 目标运行时** `CompanionGoalRuntime`（`companion_goal_runtime.py`，约 1100 行）：持久目标 → 阶段(phase) → 节点(node, DAG, 深度≤3, 未完成≤16) → 每轮一次 B 认知。
- **控制器** `CompanionAutonomyController._loop`（`companion_autonomy.py:163`）：sidecar 内 asyncio 任务，默认 30 秒 tick，异常指数退避至 600 秒。
- **A 处理器** `CompanionAProcessor`（`companion_a.py`）：每个任务一个 drain worker，每条 B 消息触发一次有界 ReAct 轮。
- **公平调度** `companion_scheduling.py`：B 与 A 各一条 lane，用户组:默认组 = 3:1，等待老化。
- **A 并发** `claim_a_task`：全局 2，每目标 1，每项目 1，写租约互斥。
- **存储**：全部 SQLite，目标/账本/任务/调度与 `chat_runs`/`chat_run_events` 同在 `trilobite-chat/runs.db`（`companion_messages.py:141` 以同一 `db_path` 初始化 `CompanionGoalStore`）。
- **Host（Rust）**：`companion_policy.rs` 工具级行动门（项目/路径/来源/次数/过期）、写租约、一次性批准；`sidecar.rs` 只在启动时做 `/health` 握手与进程组清理。

### 1.2 一轮 B 认知实际做了什么（以 `cycle → run_reviewed_cycle → _run_cycle` 为准）

一次醒来最多会串行触发：派发复审(1 次结构化 LLM) → 隔离复审 `prepare`(循环，每次迭代 1 次 LLM，含只读 inspect) → 业务 ReAct(最多 100 工具轮) → 流程发布(1) → 决策(1) → 决策纠偏(1) → 工作账本写入 → 公开消息。即**一轮"醒来"可能是 3~10+ 次模型调用加一个 ≤100 轮 ReAct**。

### 1.3 运行数据（只读 `~/.trilobite-dev/trilobite-chat/runs.db`，2026-11-02 采样）

| 指标 | 数值 | 含义 |
|---|---|---|
| 伙伴运行跨度 | 2026-10-20 → 11-02 | 约 13 天，间歇运行 |
| B run / A run | 103 / 17 | B:A ≈ 6:1，**B 是主要消耗者** |
| 目标 | 3（默认目标 paused、1 个 ended、1 个用户目标 paused，cycle_no=55） | 实际只有一个目标做过长跑 |
| 该用户目标 | 跨 134.7 小时、55 次 B 周期、727 次工具调用 | 周期平均间隔 8976 秒 |
| 该目标节点终态 | cancelled 7 / ready 4 / waiting 1 / **completed 0** | **五天多、55 轮、727 次工具，没有一个节点被验收完成** |
| 全库评估记录 | waiting 18 / evaluating 15 / **completed 1** | 评估几乎都是"等待/重新评估" |
| 任务 | blocked 8 / completed 2 / interrupted 1 / paused 1 | A 任务 12 条里 2 条完成 |
| B 运行失败类型 | `structured output timeout`×2、`review_read_budget_exhausted`×2、`review_source_not_found`、`invalid_task_transition`、上游 503 | 失败多数来自**复审/结构化环节而非业务执行** |
| 单次最长运行 | B 20.3 分钟 / A 28.9 分钟 | 无墙钟上限 |
| B 调度记录 | completed 48 / failed 5 / interrupted 6 / waiting_decision 4 | 约 22% 的轮次未正常完成 |
| 工作账本 | agent_b 15 / runtime 59（该目标）；全库 19 / 64 | **B 自己写的检查点远少于系统自动写的** |
| runs.db | 801MB，392 万 `chat_run_events` | 但伙伴 lane 仅约 19MB；体量主要来自普通聊天 |

注意：上表来自一个开发库的真实但**很小**的样本（一个目标、13 天、间歇运行），不能推断"稳定交付水平"。它能证明的只有：**设计存在上表所列的失败模式，且已经发生过**。

## 2. 致命设计缺陷（详述）

### F1 调度器是单点串行，且没有外部看门狗

**事实**

- `tick()` 末尾 `for goal in ranked[:1]: await self.cycle(...); return`（`companion_goal_runtime.py:437-440`）：**每个 tick 只服务一个目标，且 `await` 整个 B 认知轮次**。一轮最长实测 20 分钟，期间所有目标的到期检查、A 状态复审、回执对账、决定刷新都停摆（它们都在同一个 `tick()` 的前半段）。
- `tick()` 的前半段（`reconcile_receipts`、`GoalDecisionStore.refresh`、`reconcile`）每次都是 `store.snapshot()` 全量遍历；`cycle()` 里 `host_client.ensure_companion_goal_conversation` 等 Host 调用无 try/except，任何一个异常冒到 `_loop`，**所有目标共用同一个 `retry_delay` 退避**（最长 600 秒）。单个目标的"毒数据"会拖慢全体。
- Host 侧没有运行期监督：`sidecar.rs` 只在启动握手轮询 `/health`；`ping_sidecar` 是 UI 手动调用（2 秒超时，仅返回布尔）；`restart_sidecar` 只被 UI 设置页和语音命令调用。**没有任何进程在 sidecar 事件循环卡死或 B 轮次卡住时介入。** `/health` 即使通过，也不代表调度器在推进。
- 这与 `2026-10-22-companion-runtime-governance.md` 的结论一致，那份文档标为 proposed，`feat-companion-progress-governor` 仍 `passes=false`。**本次的新增判断是：这不是"可以以后补的治理增强"，而是当前架构的前提缺失。**

**为什么致命**

长期自驱的第一要求是"出事能被外部发现并恢复"。现在发现故障的角色就是故障本身。一次 LLM 请求挂住（`llm.py` 里只有本地模型设置了 `timeout=120`，云端 `ChatOpenAI(**kwargs)` 路径没有显式超时），整条调度链就在一个 `await` 上无限期等待，且 `wait_for_run` 用 `asyncio.shield(task)`——**连取消都不会传播**。

**建议方向（planned）**

1. Host 侧新增独立监督循环，查询 sidecar 的 `last_tick_at / last_progress_at / current_phase / waiting_for`（新增只读端点），区分"存活/进展/合法等待"。不依赖 sidecar 事件循环。
2. B 认知轮次不再 `await` 在 tick 里：tick 只做"选择 + 提交",认知轮作为后台任务，tick 继续对账。
3. 给每个目标独立的失败退避，禁止共享 `retry_delay`。
4. 所有云端 LLM 调用设置请求级超时，并在 `wait_for_run` 外层加总墙钟上限与取消传播。

### F2 没有墙钟/进展预算，也没有真实费用预算

**事实**

- B 的 ReAct 最多 100 工具轮（`_MAX_TOOL_ROUNDS`），没有墙钟上限；`grep` 未在 `research_agent.py` 中找到 `asyncio.timeout`/`wait_for(`/deadline 类约束。账本实测 B 单轮 20.3 分钟、A 单轮 28.9 分钟。
- "预算"仅有 `max_tool_calls`（默认 500/阶段，`companion_goal_policy.py:31`），通过 `companion_goal_action_usage` 计数（`companion_policy.rs:554`）。账本显示该用户目标已用 727 次，**这个计数在阶段内累计而不按成本区分**：读一个小文件和跑一次 10 分钟的构建各算 1 次。
- 一轮醒来的模型调用数不受任何计数约束（见 1.2：3~10+ 次结构化调用，每次都带完整 payload）。**真正的成本大头（每轮重复装配的上下文 × 每轮多次调用）完全不在预算内。**
- `context_usage.py` 存在，但伙伴链路没有读取它做预算结算；`research_agent` 之外没有 usage 汇总到目标级。

**为什么致命**

没有预算，"持续运行"在经济上不可控；有了工具次数预算但无费用预算，又会出现**反向失效**：用户把 `max_tool_calls` 调高以让目标继续（账本里 `policy_changed` 事件 5 次，以及 `policy_blocked` 阶段阻塞的历史记录），实际上是在用一个与成本无关的旋钮控制成本。

**建议方向（planned）**

- 单位改为 token/费用（实际/估算/未知三分，沿用 `feat-companion-run-budget` 的验收口径），预留-结算两段式。
- 增加墙钟预算与"无进展预算"（连续 N 轮无新证据/无节点推进即自动降频或暂停并说明）。
- 把"每轮醒来的模型调用次数"纳入预算与度量。

### F3 验收的独立性是形式上的

**事实**

- 节点完成条件（`apply` → `complete`）：`decision.evidence_refs` 与"本轮成功工具证据集 success"有交集即可（`companion_goal_runtime.py:919-925`），其中 `success` 排除了管理类工具与历史/过期证据。**这是一个很好的底线**：不能只引用 A 的自述。
- 但**判官与被判者共用模型与配置**：`_structured(session_id, config, ...)` 用的是同一 `req._run_llm_config`；决策 prompt（`DECISION_GUIDE`）与执行 prompt（`GOAL_GUIDE`）同源；没有第二个模型、没有第二条上下文来源、没有独立复现。
- "证据成功"只检查 `ok is not False`（`tool_end.ok`）。一个返回 0 退出码的测试命令即使没有真正覆盖验收标准，也会被当作成功证据；系统不检查"这条证据是否真的对应 `success_signal`"，那一步由同一个模型的结构化输出完成。
- 此处与 `retro-2026-10-31-ai-scientist-gap.md` 的判断一致（"B 核对 A 的工具回执是基础，但不自动证明实验设计合理、结果可复现或结论具有科学价值"）。本次补充：**这对工程类目标尚可（测试通过=较强证据），对研究/科学类目标是缺陷**——后者没有"测试"这个外部裁判。

**为什么致命（对 Claude Science 类场景）**

Claude Science 这类长跑的关键机制之一，是**独立的评测基线与对照**：结论必须由与生成者分离的评测给出。当前系统的"评测"就是 B 自己。对于"我做完了/结果成立"的类型的声明，系统没有任何结构去抵抗**自洽但错误**的结论。

**建议方向（planned）**

- 验收标准结构化：`success_signal` 之外增加"可执行核验"（命令/断言/基线对比），由 Host 或独立 worker 执行，而不是由 B 解读。
- 引入第二评审者（可以是同一供应商的不同模型，或同模型的独立上下文），对"完成"类决策做抽查；至少对默认自我改进目标强制执行。
- 研究类目标：基线/对照/重复实验/结论-证据映射作为一等公民（见第 4 节）。

### F4 缺少长耗时作业模型

**事实**

- `shell_runtime.py`：`DEFAULT_SHELL_TIMEOUT=120`、`MAX_SHELL_TIMEOUT=600`，并在超时消息里明确"本工具不保留后台进程，不能用 start /B、nohup 等绕过超时"。
- `async_exec.py`：`start_*_job/check_job/kill_job` 存在，但 `_HARD_TIMEOUT_SECONDS=300`，且仅支持 z3/python/ortools/openspiel 沙箱，**进程挂在 sidecar 里，sidecar 重启即丢失**。
- 没有"远程作业 ID + 查询/取消/对账"的抽象（10-22 文档的第 7 点：在途工作单独治理）。`grep` 未发现 slurm/ssh/remote_job 类工具。
- A 的一轮最长约 29 分钟（实测），超过后只能靠"分阶段报告 progress"。

**为什么致命**

科学计算、模型训练、批量实验、爬取、长构建、等待外部评审/回调——这类任务的典型耗时是小时到天。当前运行时**结构性地不能表达"我提交了一个 6 小时的作业，现在休眠，作业结束时唤醒我"**。这不是工具缺一个，是缺"作业 = 持久实体（id、状态、产物、取消、重启后对账）"这个抽象。

**建议方向（planned）**

- 引入 Host 托管的持久作业实体（由 Rust Host 拥有进程，sidecar 仅持有句柄），支持：提交、轮询、取消、日志尾读、产物登记、重启后对账。
- B/A 以"作业完成/失败/超时"事件唤醒，而不是轮询。这与 10-22 文档第 4 点"短轮次与事件唤醒"一致。

### F5 状态与证据没有收敛，且每轮重放

**事实**

- 每轮 `context_payload` 都装配：目标、当前节点、工作账本索引与检查点、管理上下文、流程、模板、策略、人类决定、**整个计划**、`evidence`（最多 80 条，其中包含最近 3 个 B 运行与最近 3 个 A 运行的工具回执）、恢复简报、目标会话消息。随后 JSON 化后作为 user 消息传入，且在 `_run_cycle` 内**同一份 payload 会被二次、三次序列化给不同的结构化调用**（dispatch / decision / correction / procedure）。
- 账本实测：B 单次运行平均 1100 个事件、最大 10390；同一 `runs.db` 同时承载普通聊天（311MB）与伙伴（19MB），总计 801MB、392 万事件。`append_event` 每次事件先 `SELECT MAX(seq)` 再 `INSERT` 再 `UPDATE chat_runs`（`chat_run_supervisor.py:233-248`），每事件一次独立连接/事务。`grep` 未发现 `chat_run_events` 的保留、压缩或归档机制。
- `fingerprint`、`snapshot`、`reconcile` 每次 tick 做全量表扫描（`store.snapshot()` 内还会对每个目标再开多个连接）。
- 工作账本 agent 作者条目明显少于 runtime 自动条目（19 vs 64）。**说明"B 主动整理长期记忆"并未真正发生，系统在依赖"重放近期证据"而非"沉淀结论"。**
- 事件记忆（M01–M06）已接入主聊天与语音，但 `grep` 显示 `companion_*.py` 与伙伴 lane 没有引用 `memory.context`/事件记忆工具；伙伴只用自己的账本。**长期运行最需要的跨时间记忆，恰恰没有接到长期运行的主体上。**（研究工具 `search_memory_events` 在 `research_agent` 工具集里是否对伙伴 lane 可见需另行实测，本次只确认伙伴代码未显式依赖。）

**为什么致命**

长期自驱的单位成本应随时间**下降或持平**（因为结论被沉淀），现在是**上升**（证据、事件、账本、扫描都线性增长，且每轮全量重装配）。同时，单个 SQLite 写库被 chat、A、B、调度、记忆捕获共用，WAL 下仍是单写者，长跑后写争用会变成延迟和失败来源（账本里已有 `structured output timeout`、`invalid_task_transition`、`review_read_budget_exhausted` 等失败，虽然未直接归因到 DB，但这些环节都是 DB 密集的）。

**建议方向（planned）**

- 把"B 的长期记忆"明确为**沉淀产物**：每个阶段结束写结构化结论（带证据引用与有效期），后续轮次读结论而不是重放原始回执；原始证据按需回读（现有 `goal_review_read` 已有雏形）。
- 伙伴 lane 接入事件记忆概览与检索（这是 M04 概览"注入所有 Agent"的既定目标，目前没覆盖到这条链路）。
- 伙伴库与聊天库分离；事件表分区/保留策略；`append_event` 批量化。

## 3. 其他重要设计问题（非致命，但会长期放大成本）

### D1 "B 既是经理又是执行者又是自己的评审"造成职责塌缩

`GOAL_GUIDE` + `MANAGER_GUIDE` + 复审 + 决策 + 纠偏，让**一个角色在一轮内扮演调查者、计划者、派发者、验收者、流程作者、账本记录者**。数据印证：B 运行 103 次、A 仅 17 次，B 工具调用远多于 A（B 调度 completed 48 次共 318 次工具；A 9 次共 396 次工具）。设计意图是"B 调度、A 执行"，实际运行形态是**B 在做大量执行性工作**。这会让 F3 更严重，也让单次 B 轮次变长（F1）。

### D2 提示词承担了本应由代码承担的不变量

`GOAL_GUIDE` 约 55 行中文指令，包含大量"不得 / 必须 / 先…再…"。其中相当一部分对应已有代码门（版本、暂停、授权）——这是好的；但也有一批**只存在于提示词里**：如"不要重复同样失败的派发"、"证据不足不制造工作"、"重复读取将保存调查并等待"。长期运行下，模型漂移或换模型会使这些软约束失效。**没有对应的"违反则拒绝"的代码门，就不应被当作不变量。**

### D3 "等待"状态过多，且缺少统一的等待模型

账本里 `waiting` 评估 18 条 vs `completed` 1 条；停止原因散落在 `stage`（`wait/observe/reconcile/execute/resource_wait/policy_blocked/awaiting_decision/user_paused/scheduled_wait`）、节点状态、任务状态、`next_wake_at` 四处。缺一个统一的 `waiting_for = {kind, since, expected_by, evidence}`。后果：UI 与监督都难判断"合法等待"还是"卡死"（10-30 的 TUI 目标"持续等待条件"问题即此类）。

### D4 失败处理是"计数重试"，不是"根因分类"

`fail()` 用 `attempts` 计数 + 指数退避（最多 3 次），耗尽后"等待新证据或用户恢复"。账本里 B 失败的 6 类原因（上游 503、结构化超时、复审读取预算耗尽、来源未找到、非法状态迁移）对应**完全不同**的处理（重试 / 降级 / 修数据 / 报 bug），目前统一走同一条退避。长跑里最常见的是基础设施瞬时故障，应当**不消耗业务重试预算**。

### D5 并发上限过于保守且与目标数耦合不清

A 全局并发 2、每目标 1、每项目 1，B 全局串行 1。对"一个科学目标并行多个假设"的场景完全不够（AI Scientist / Agentic Scientist 的核心就是并行假设检验）。这属于有意的保守默认，不算缺陷；但应作为**可配置的预算化资源**，而不是写死的常量（`companion_goals.py:624` 的 `a_concurrency_limit: 2` 直接写在快照里）。

### D6 旧模块残留增加认知成本

`companion_autonomy.py` 里 `_cycle / _observe / _FORM_SYSTEM / _CYCLE_SYSTEM / _DECIDE_SYSTEM / DesireProposal` 等整套旧"欲望循环"代码仍在，`tick()` 只调用 `goal_runtime.tick()`；`_cycle` 在仓库内无调用者。`companion_desires.py` 362 行与 `companion_loop.py` 506 行状态也需核对（`companion_loop.py` 内有 `reflect_cycle / evaluate_cycle`，是否仍被使用本次未逐一确认）。AGENTS.md 要求"删除前先画清依赖"，本文**不建议立即删除**，只提示：它们会误导读者，也会让评估"哪些是现行路径"变得困难。

## 4. 对标 Claude Science 类长期自驱：还缺什么

对标口径沿用 10-22 / 10-31 文档（公开资料：Anthropic 案例说明与公开多目标提示词；Sakana AI-Scientist-v2；2026-10 Agentic Scientist）。公开提示词里的指令不等于每条保障都被独立实施，故下表"对标"只表示**机制类别**，不表示效果。

| 能力类别 | 目标形态 | 当前状态 | 差距性质 |
|---|---|---|---|
| 独立存活/进展监督 | Host 级 Watchdog，区分心跳/进展/合法等待 | 无（见 F1） | **缺基础设施** |
| 心跳与租约/代次 | 旧进程不能提交新动作 | 仅有版本门（目标/任务/策略版本），无执行代次 | 部分 |
| 统一预算 | token/费用/墙钟，预留-结算 | 仅工具次数（见 F2） | **缺基础设施** |
| 准入检查 | 每次昂贵动作前复核停止/预算/租约 | 工具级有（`goal_tool_action`）；模型调用级无 | 部分 |
| 恢复对账 | 冻结→读账本→核对实际 run/进程/远端作业→恢复 | 重启恢复与 `reconcile` 有；**远端/长作业对账无**（F4） | 部分 |
| 长作业与外部事件 | 作业实体、事件唤醒、产物登记 | 无（见 F4） | **缺抽象** |
| 并行假设检验 | 多分支并行、共享经验、可剪枝 | A 并发 2、每目标 1、DAG 单分支执行（`ready_node` 注释写明"A root holds a single execution branch"） | **架构上限** |
| 独立评测与基线 | 固定基线、对照、消融、重复 | 无；评测=B 自己（F3） | **缺能力** |
| 结论-证据映射 | 每条结论指向产物与实验 | 工作账本有"证据引用"，无"结论对象" | **缺数据模型** |
| 失败经验共享 | 失败原因结构化并复用于后续假设 | `AgentExperienceStore` 存在于主链路，伙伴链路未接 | 部分 |
| 能力晋升 | 候选技能/工具经评测版本化启用 | 仅流程模板；可执行产物晋升未做（`feat-companion-capability-artifact-promotion` false） | **缺能力** |
| 自我改进闭环 | 隔离工作树→评测→晋升/回退 | 单文件 macOS 首版（`companion_source_variants.rs`） | 部分 |
| 人类介入点设计 | 明确的方向引导/检查/修改入口 | 有（用户插话、暂停、待办决定）；缺"定期汇报与检查点审阅"的节奏设计 | 部分 |
| 24h+ 实测证据 | 分级 1~2h→8h→24h→72h | 无；最长连续证据是 134.7 小时跨度里的 55 次间歇周期，**没有一次有效节点完成** | **缺证据** |

**判断：** 当前处于"控制面完整、执行面可用、监督与资源面缺失、科学/验收面缺失"的状态。把它直接当作 Claude Science 类长跑平台使用，会先撞上 F1/F2/F4，而不是撞上"模型不够强"。

## 5. 与既有结论的修正

1. 10-31 文档称"运行架构已有实质基础；主要欠缺稳定交付的实测与科研专用证据闭环"。**本次判断更严**：除实测与科研闭环外，还有 F1（调度单点）、F4（作业模型）、F5（状态收敛）三项**架构层**缺口，不是单靠"多测几次"能解决的。
2. 10-30 的修复（证据窗口、完成回执、流程修订）解决的是**正确性**缺陷；本次列出的是**可持续性**缺陷。两者不冲突，也不应互相替代。
3. 账本中"该用户目标 55 周期、0 个节点完成"**不能直接归因于系统缺陷**：该目标是开发 TUI 的需求，期间多次因 A 被 blocked、用户暂停、额度 500/500 而停；其间有多次修复（见 backlog 10-27~11-01）。它只能说明：**在最严格的"有效进展"口径下，目前没有任何一个目标被证明可以自己走到验收完成**。

## 6. 建议路线（proposed，非 Sprint 承诺）

按"先让它出事时可被发现、再让它花钱可控、再让它能做长事、最后才谈聪明"排序：

**P0（长跑的前提，缺则不应启动 8 小时以上实测）**

1. Host 独立监督 + 新增 sidecar 只读进展端点（`last_tick_at`、`last_progress_at`、当前阶段、`waiting_for`）。
2. 云端 LLM 请求级超时、B/A 轮次墙钟上限、`wait_for_run` 取消传播；tick 与认知轮解耦。
3. 每目标独立退避；基础设施瞬时故障不消耗业务重试预算。
4. 记录并展示"每轮醒来的模型调用数与 token"，先**度量**再谈预算。

**P1（让成本与规模可控）**

5. token/费用/墙钟预算与预留-结算；无进展预算。
6. 伙伴库与聊天库分离；`chat_run_events` 保留与压缩；`append_event` 批量化。
7. 阶段结论沉淀（结论对象 + 证据引用 + 有效期）；伙伴 lane 接入事件记忆概览与检索。
8. 统一 `waiting_for` 模型，替换散落的 stage/status 组合。

**P2（让它能做长事、做对事）**

9. Host 托管持久作业实体（提交/查询/取消/对账/事件唤醒）。
10. 验收标准结构化 + 可执行核验 + 对"完成"类决策的第二评审者。
11. 研究类目标的基线/对照/重复/结论-证据映射数据模型（仅当产品要走科研方向）。
12. 并发上限预算化与多分支并行执行（依赖 P0/P1 的监督与预算，之前不建议放开）。

**验证方式：** 分级 1–2h → 8h → 24h；注入故障：sidecar 崩溃、LLM 请求挂起、工具超时、重复回执、授权期间停止、旧进程回归、机器休眠恢复、磁盘/DB 锁争用。衡量：**有效节点完成数、人工救援次数、重复副作用、实际花费、恢复耗时、误报率**；不用"存活时长"代表成功。

## 7. 本评估的边界与可信度

**已核对（源码/账本直接确认）：** F1 的串行 `await` 与共享退避；Host 无运行期监督；F2 的无墙钟上限、工具次数预算、云端无显式超时；F3 的同模型判定与 success 判定条件；F4 的 shell/job 上限；F5 的单库、无保留、每轮装配；账本全部数字（只读）。

**推断（需实测验证）：**
- "云端 LLM 请求无超时会让 tick 无限等待"：我确认了 `llm.py` 中只有本地模型显式设置 `timeout`，云端分支未见；但底层 SDK 可能有默认超时（如 httpx/openai 默认值），**未实测**。
- "SQLite 写争用是长跑的实际瓶颈"：未做压测，仅从共用单库与账本中的超时类失败推断可能性。
- "伙伴 lane 看不到事件记忆工具"：仅确认 `companion_*.py` 未显式引用；`research_agent` 工具集构建时统一追加了 `build_memory_event_tools`（`research_agent.py:1348-1353`），因此工具层面**可能是可见的**，只是未被目标运行时的提示词/上下文使用。需要单独实测伙伴 lane 的工具清单。

**没有做的事：** 未运行测试、未启动任何目标、未写入任何库；账本只读（`mode=ro`）；未联网重新核对 Claude Science / AI Scientist 的公开资料，沿用 10-22 与 10-31 文档已核对的版本。样本只来自一个开发库的一个长跑目标，不代表稳定统计。

## 证据

- 源码：`sidecar/tlb_agent/core/companion_{autonomy,goal_runtime,goals,a,review,review_context,scheduling,messages,goal_policy,goal_phases,work_ledger}.py`、`chat_run_supervisor.py`、`auth_gate.py`、`llm.py`、`tools/{shell_runtime,async_exec}.py`、`agents/research_agent.py`、`src-tauri/src/{sidecar.rs,companion_policy.rs,commands/sidecar.rs}`
- 账本：`~/.trilobite-dev/trilobite-chat/runs.db`（只读）
- 既有文档：见开头三份复盘；`.harness/state/features.json`（`feat-companion-progress-governor`、`feat-companion-run-budget`、`feat-companion-autonomy-iteration-verify`、`feat-companion-capability-artifact-promotion` 均 false）
