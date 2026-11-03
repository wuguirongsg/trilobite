# 伙伴 A/B 与 DSH Super-agent 架构对齐：取舍与优先序

日期：2026-11-02。阶段：DESIGN。状态：proposed，源码复核后的架构建议；未获实现授权，不调整 Sprint/features，不启动或恢复真实目标。

评审对象：

- `docs/architecture/2026-11-02-companion-long-run-assessment.md`（Claude 撰写的长跑缺陷分析，保留原文不改）
- `.harness/registry/decisions/2026-11-02-companion-assessment-review.md`（本文之前的第一轮评审）
- `.harness/registry/decisions/2026-11-01-deepseek-superagent-reference.md`（DSH 原型仓库调研）
- 用户提供的《Super-agent 设计探索》中文转述（五模块：双层架构 / 事件驱动 / 多信道交互 / 计算状态环境分离 / Watchdog）

本文是**增量**：不重复上述两份的结论，只做三件前文未做的事——用 DSH 五模块骨架重排 A/B 的结构判断、修正四处与源码不符的事实表述、给出与已有优先序不同的分期理由。

## 0. 一句话判断

**当前不是"缺一套 Super-agent 架构"，而是"两套执行模型并存，对话面已经进化成 DSH 式订阅直通，目标自驱面还停在同步串行"。** 因此最高优先级的改动不是新建 Router/Worker 双层，而是**把目标面接到已经存在的异步能力上**——这比"重建调度器"小一个数量级，且不触碰任何权限、验收与认知语义。

## 1. 复核后的四处事实修正

前两份文档的部分表述与当前源码不符。修正如下（均带行号，路径相对 `sidecar/tlb_agent/`）。

| # | 前文表述 | 源码实际 | 影响 |
|---|---|---|---|
| R1 | Claude F1：调度器"30 秒 tick 轮询" | `_loop` 是**事件唤醒 + 30 秒兜底超时**：`await asyncio.wait_for(self._wake_event.wait(), timeout=retry_delay)`（`companion_autonomy.py:167-181`） | 缺陷不是"轮询慢"，而是**唤醒信号被 `await cycle` 饿死**——事件到了没人消费。修复方式完全不同：不是"改成事件驱动"，而是"让 tick 提交后立刻返回" |
| R2 | Claude 1.1：A 每条消息触发一次 B 轮次 | `CompanionBProcessor` 是 **per-conversation worker + `while next_b_message()` 队列消费**（`companion_b.py:183-197`）；A 结束时**直接 kick B**（`companion_a.py:190/289/353`），不经 tick | 对话面**已经是** DSH 的「Thread 订阅 + 直通」，无需新建。tick 里的 `pending_a_tasks() → kick()`（`companion_goal_runtime.py:371`）只是重启后的补偿兜底 |
| R3 | Claude 2.F2：一轮"醒来"是 3~10+ 次模型调用 | 结构属实，但关键点更具体：`start_companion_lane` **已异步返回 run 句柄**，`cycle` 随后立刻 `await wait_for_run(...)`（`companion_goal_runtime.py:568`） | 系统**已经具备**异步启动能力，只是在目标面又把它同步化了。这是最便宜的修复点 |
| R4 | Claude 2.F1：共享 `retry_delay` 会让单目标毒数据拖慢全体 | 节点失败是**节点级退避**（`fail()`：`attempts < 3`，60→900 秒，`companion_goal_runtime.py:574-580`）；共享 `retry_delay` 只在 **tick 整体抛异常**时触发 | 现状比前文描述更接近正确。真正的问题是 `for goal in ranked[:1]: await self.cycle(...)` 里任何异常都冒到 `_loop`，把节点级失败升级成全局退避 |

**仍然成立的部分**：F4（`shell` 上限 600 秒、沙箱 job 硬超时 300 秒且随 sidecar 死）、F5（`context_payload` 全量内联，见 §2.3）、Host 无运行期进展监督（`host_api.rs` 仅 `/health` 返回 `{"status":"ok"}`；`sidecar.rs` 的 `SIDECAR_HEALTH_TIMEOUT` 只用于启动握手）。

## 2. DSH 五模块映射

判定分三类：**同构可复用**（能力已在，直接接上）、**错位需调整**（能力在但位置不对）、**不适用不抄**（与产品边界冲突）。

### 2.1 双层架构 Router / Worker —— 错位

| 层 | DSH 形态 | 当前对应物 | 判定 |
|---|---|---|---|
| Router | 常驻、只做分发与跨任务协调、不执行具体任务、可用轻量模型 | B 的**调度职责**散落在 `CompanionGoalRuntime.tick` 里 | **职责存在但没有独立的位置**：tick 既选目标（路由），又在同一个 `await` 里跑完整个 ReAct（执行） |
| Worker | 上下文隔离、挂完整工具、专注单一任务、可 fork subagent | A（隔离上下文 + 完整工具）+ `CompanionBProcessor` 的 per-conversation worker | **形态已经正确**，是全系统最接近 DSH 的部分 |

**关键判断**：需要拆的是 **tick 内部的两段职责**（选择+提交 / 认知执行），不是拆 B 这个角色。DSH 的 Router 用轻量模型，前提是它"只做分发、不做技术决定"；Trilobite 的 B 按用户既有要求承担产品/项目经理与技术决策并保留完整工具，**不能照抄模型降级**——采纳职责分离，不采纳能力降级。

### 2.2 事件驱动 Trigger / Thread / 订阅直通 —— 部分同构

| DSH 概念 | 当前对应物 | 缺口 |
|---|---|---|
| Trigger（环境事件） | `_wake_event`（`companion_autonomy.py:163-181`）、A 完成时的 `kick`、`reconcile_receipts` | 有触发器，但**目标面没有"事件 → 哪个目标该醒"的路由表**，靠 tick 遍历 `due_goals()` 重算 |
| Thread（连续上下文） | `conversation_id`（B/A 各自会话）、`goal_conversation()` | Thread 已存在，但**线程只在对话面被订阅**，目标面不订阅 |
| Fast Path 直通 | A→B 的 `kick(conversation_id)` 已实现 | 目标面**没有直通**：目标轮次结束 → 要等下一次 tick 才会被再次评估 |
| Slow Path / 降噪 | `rate`/`expires_at`/`policy_blocked` 有部分前置过滤 | 缺 DSH 那种**两级过滤**：程序层确定性 gate 便宜、语义层判断贵，当前混在一起 |

**采纳方向**：给目标面补一张「事件 → 目标」的订阅表，让 run 终止、A 回执、作业完成这些事件**直接唤醒对应目标**，而不是唤醒后全量重扫 `due_goals()`。这也是 §3 的 P0-a。

### 2.3 Inline / Spill + 链式召回 —— 正好缺 Spill

`context_payload`（`companion_goal_runtime.py:505-518`）实际装配：

- `goal`（完整记录）+ `current_node` + `plan`（**全部节点**）
- `work_ledger.context()` + `management_context` + `working_procedure` + `procedure_templates`
- `action_policy` + `human_decisions` + `resume_brief`
- `evidence`：最近 3 个 B run 的工具回执取尾 24 条 + 最近 16 条 observations + 子节点
- `goal_conversation`：每条消息前 2500 字符

**全部内联，无 Spill**。而 `555` 与 `605` 两处会各自重建一次 payload（`run_reviewed_cycle` 里为版本安全再装配一次）。

**反面证据（重要）**：系统其实**已经具备链式召回的基础设施**——`reviewed_reference()` 支持按 `a-run:<run>:tool:<seq>` 精确回读单条回执并恢复 `ok`/`stale_task_revision`/`historical` 元数据，`goal_review_read` 支持按域读节点原文，`companion_review_context` 有重复读取 checkpoint。**也就是说：Spill 所需的"引用 + 按需读回"已经建好了，只是装配时不使用它。**

这让 P0-c 的成本大幅低于 Claude 报告的估计：不是"新增长期记忆系统"，而是**把已有的按需回读接进装配路径**。

### 2.4 异步全双工 ReAct —— 缺，但只缺最后一步

`start_companion_lane(...)` 返回 `result.run`（已异步启动），紧接着 `await wait_for_run(result.run.run_id)`（`companion_goal_runtime.py:568`）。

DSH 的对比是 `start()` 立即返回、工具跑完通过通知回传。这里**异步能力已经在 `chat_run_supervisor` 里**（run 状态机 + `_subscribers` 队列 + `events_after` 回放），只是 `cycle` 主动把它同步化了。

### 2.5 计算 / 状态 / 环境分离 —— 部分不适用

| DSH 做法 | 对 Trilobite | 判断 |
|---|---|---|
| Agent Loop 放云端可替换容器 | 凭据在 Keychain、文件在本地工作区、Tauri Host 是边界 | **不适用**。搬云端违背本地优先与凭据边界 |
| BYOM（端上 daemon 执行命令） | 已经是：Host（环境）+ sidecar（计算）+ SQLite（状态） | **同构**，无需引入 |
| 状态独立于计算（容器挂了状态还在） | 状态在库，但**作业进程随 sidecar 死**（沙箱 job 硬超时 300 秒） | **采纳这一条**：持久作业实体（P2） |

DSH 的「淡化 Session」也不适用：Session/会话在 Trilobite 是用户可见的产品语义（伙伴窗口、项目对话），不是要隐藏的实现细节。要淡化的应该是**用户不需要操心的调度细节**，不是会话本身。

### 2.6 Watchdog —— 真空白，但顺序要倒过来

Host 侧没有运行期监督（已复核）。DSH 明确指出「很多时候不是进程丢失，而是 LLM 内部循环死锁或偏离目标」，这一点与 F1 完全一致。

**但顺序要倒过来**：Watchdog 的判据依赖两个当前**不存在**的数据——`last_progress_at`（按"有新证据/节点推进"计，不按"跑了多久"）和 `waiting_for`（合法等待登记）。先建 Watchdog 只能判进程死活，等于把 `/health` 换个地方，仍然看不出"活着但卡住"。

所以：**先产出可观察状态（P0-b），再做 Host 独立监督（P1）**。这是本文与已有优先序的主要分歧之一。

## 3. 采纳的 P0 三项

### P0-a 统一执行模型（一个改动，四个收益）

把 `cycle` 尾部从「提交 + `await wait_for_run`」改为「提交 + 登记 + 返回」，run 终止时唤醒 tick（复用 `CompanionBProcessor` 已验证的 kick 模式，不新建调度器）。

保留的不变量：B 并发上限、公平准入、每目标唯一在途 run、`busy` 保护、用户暂停优先。

同时解决：

1. tick 不再被单个 20 分钟认知轮饿死，其他目标的到期检查恢复 30 秒级
2. 异步 ReAct（DSH 2.4）
3. 目标面直通唤醒（DSH 2.2 Fast Path）
4. Node 级失败不再冒到 `_loop` 升级成全局退避（R4）

### P0-b 可观察状态与统一等待（Watchdog 的前置）

- 增加 `waiting_for = {kind, since, expected_by, evidence}` **投影**：从现有 `stage`/节点状态/`next_wake_at` 派生，**不重写状态机**
- 增加 `last_progress_at`：以"新证据 / 节点推进"为进位条件，不用"心跳"
- sidecar 暴露只读端点，Host 可查
- 区分四类：`alive`（心跳）/ `progressing`（有推进）/ `legal_wait`（用户、审批、作业、策略）/ `stalled`（超期无推进）

价值独立于 Watchdog：UI 的"持续等待"提示、阻塞原因展示、剩余额度显示都依赖它（账本已有 `policy_blocked` 表述不清的历史问题）。

### P0-c 装配 Spill（对症当前最活跃失败源）

现状：`docs/testing/2026-11-02-companion-structured-timeout.md` 记录复审 payload 达 **17.6–23.2 万字符**，两笔单次 120 秒期限失败；压缩只覆盖 `next_task`，`TaskReview`/`DispatchReview`/决策仍全 payload。

做法：

- payload 分两段：**inline**（当前节点、当前阶段结论、活跃约束、策略、人类决定、下一步候选）+ **spill**（其余节点、历史回执、旧会话正文），spill 只给 `evidence_id` + 一句摘要
- 统一**所有**结构化复审的装配口径，不再只压 `next_task`
- 读回走已存在的 `reviewed_reference` / `goal_review_read`

这不是成本优化，是**当前最活跃失败源的直接对症**。

## 4. 分期

| 期 | 内容 | 依赖 | 为什么这个顺序 |
|---|---|---|---|
| **P0** | a 统一执行模型 / b 可观察状态 / c 装配 Spill | 无（可并行） | 三项都不改变认知与验收语义，是纯控制面 + 装配面改动；做完才有资格谈长跑 |
| **P1** | 模型计量与预算、失败分类、Host 独立监督 | b（监督需要 b 的投影） | 度量先于设限额；监督需要可判据的状态 |
| **P2** | 持久作业实体、标准结构化核验 | a（作业完成要能唤醒目标） | 作业是"能做长事"的前提，但它依赖事件唤醒先通 |
| **P3** | 并发预算化、结论对象沉淀、存储治理 | 有测量证据后 | 见 §5 的分库取舍 |

**验证方式**（沿用前两份，不重复）：1–2h → 8h → 24h 分级；故障注入 sidecar 崩溃、LLM 请求挂起、工具超时、重复回执、授权期间停止、机器休眠恢复。衡量**有效节点完成数、人工救援次数、重复副作用、实际花费、恢复耗时、误报率**，不用"存活时长"代表成功。

## 5. 明确不采纳

| 建议 | 来源 | 不采纳理由 |
|---|---|---|
| 云端容器 / BYOM 存算分离 | DSH | 凭据在 Keychain、文件在本地；搬云违背产品边界。只取"状态独立于计算"一条 |
| 投机执行（Speculative Execution） | DSH | 当前没有费用预算基础，后台投机会让成本失控；本地单机无富余算力 |
| 淡化 Session | DSH | Session/会话是用户可见的产品语义，不是要隐藏的实现细节 |
| Router 用轻量模型 | DSH | 采纳职责分离，不采纳能力降级；B 按用户要求承担技术决策并保留完整工具 |
| B 不再做执行（D1） | Claude | 要区分"B 不该做**重复的**执行工作"与"B 不该有执行能力"。用户已明确保留后者；应先统计重复业务执行与真实耗用，而不是削工具 |
| 立即分库 | Claude F5 | 共享库承担原子领取、目标/任务链接与跨表证据查询；801MB 中 311MB 是普通聊天、伙伴仅 19MB，体量不证明 SQLite 不适用。先测锁等待/追加延迟/每轮读取量，做有界索引与批量写 |
| 立即扩大并发 | Claude D5 | 监督与预算缺位时放开并发只会放大失败面。应作为预算化资源在 P3 引入 |
| 立即删除旧欲望循环模块 | Claude D6 | AGENTS.md 要求删除前先画清依赖；先标注"非现行路径"，不立即删 |

## 6. 边界

- 未运行测试、未启动目标、未调用真实模型、未写入任何库；本节所有行号来自工作树源码直读。
- 未重新联网核对 DSH 原文，五模块口径来自用户提供的中文转述 + 2026-11-01 对官方仓库文档的已核实结论（该调研已注明：文章设想 ≠ 仓库已实现）。
- 本文不改变任何 `features.json` 的 `passes`，不构成排期或实现授权。
- 与 `2026-11-02-companion-assessment-review.md` 的关系：该文对 Claude 报告的九条取舍（尤其"不削 B 工具""暂缓分库""长作业按需接入"）本文全部沿用，不重开讨论；本文的分歧只有两处——**D3 等待模型应早于 Watchdog**、**F5 的 Spill 应从 P1 提到 P0**。
