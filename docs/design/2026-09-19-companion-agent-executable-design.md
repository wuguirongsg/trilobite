# 伙伴智能体：自主感知、管理与持续推进的可执行设计

- 日期：2026-09-19
- 状态：**Proposed / execution baseline，核心定位已由用户确认，待 PLAN 拆入 Sprint**
- 产品角色：Companion Agent（伙伴智能体 / 经理智能体）
- 执行角色：Research Agent（研究与执行智能体）
- 本文统一收敛：
  - `.harness/registry/decisions/2026-09-14-user-companion-context.md`
  - `.harness/registry/decisions/2026-09-14-companion-investigator-boundary.md`
  - `.harness/registry/decisions/2026-09-13-directed-research-loop.md`
  - `docs/research/2026-09-15-rsi-advice-backlog.md`
- 关联但不替代：
  - `docs/architecture/core-goals.md`
  - `docs/architecture/autonomy-engine.md`
  - `docs/design/2026-09-12-organism-core-v1.md`
  - `docs/requirements/2026-09-10-human-centered-intent-reasoning.md`
  - `docs/design/2026-09-08-conversation-memory-retrieval.md`

本文是伙伴智能体方向的当前统一设计。上述四份来源文档继续保留为决策历史；若其局部表述与本文冲突，以本文为后续 PLAN 的设计基线。

---

## 1. 一句话产品定义

伙伴智能体是一个跨时间持续工作的**目标管理者与推进者**：它理解用户真正要达成的结果，持续感知用户、项目和环境的变化，主动发现问题或机会，决定当前最值得推进的事项，并将需要取证或执行的工作委派给 Research Agent；它依据真实结果继续、转向、等待或向用户请求必要决策，而不是等用户逐句驱动。

Research Agent 是伙伴可调用的**执行智能体**：它在明确目标、上下文、权限和停止条件内搜索、读取、分析、使用工具、形成产物或完成动作，并返回结构化证据与执行回执。它不拥有跨事项的长期优先级决定权，也不自行递归启动下一项长期工作。

最重要的产品变化不是“Agent 会主动发问”，而是：

> 伙伴能够在用户没有继续发消息时，仍然知道哪件事没有完成、为什么值得继续、下一步能安全做什么，并真正向前推进。

---

## 2. 已确认的核心定位

以下内容视为本设计的已确认前提，不再作为开放问题：

1. **自主性是首要特征**：伙伴可以由环境事件、未完成事项、失败、矛盾、时效变化和机会触发，而不只由用户消息触发。
2. **伙伴是经理，不是另一个聊天皮肤**：它负责理解、关注、判断、排优先级、委派、检查结果和决定下一步。
3. **Research Agent 是执行者**：伙伴应复用当前 Research Agent 的工具执行能力，但通过后台任务契约调用，不能把后台工作伪装成一条用户聊天消息。
4. **核心闭环是“感知 → 发现 → 推进 → 验证 → 再决定”**：提问只是遇到用户价值判断、缺少关键事实或需要新权限时的一种出口。
5. **伙伴跨前台与后台共享上下文**：用户在聊天中确认的目标、约束和纠正必须能被后台推进使用；后台得到的新证据也必须能在后续聊天中自然接续。
6. **真实证据优先**：模型生成的报告、问题或摘要不是外部新事实，不能循环引用为新的发现或奖励。
7. **自主不等于越权**：价值取舍、权限扩大、不可逆外部副作用和监督层变更仍交还用户。

---

## 3. 当前问题与根因

### 3.1 用户可见问题

当前“自主探索 → 发现”区域主要显示问题卡片。用户看到智能体提出了问题，却看不到它持续把问题推进到结论、行动、验证与下一步，因此体验仍然是“智能体提出问题，用户负责继续驱动”。

### 3.2 当前实现事实

根据 2026-09-19 的代码核对：

- `WorkspaceExecutor._investigate` 会先让 planner 一次性生成 `question / probe_steps / follow_up_questions`，然后读取最多 3 个受限对象。
- `follow_up_questions` 在实际读取证据之前已经生成；读取完成后没有第二阶段证据综合。
- 工具回执固定以 `verification=unverified`、`status=pending` 返回。
- `OrganismService._record_discovery` 以 `question` 去重；同名问题存在时直接返回，不会用新证据更新原问题。
- 后续问题只被塞回当前 `frontier.prediction_task.open_questions`，没有成为具备父子关系、证据来源和独立生命周期的推进事项。
- `OrganismService._run_job` 通过 daemon thread + `join(timeout)` 等待；超时只返回结果，不能停止底层工作。
- 当前 Research Agent 的主要入口 `run_chat` 是一个约 780 行的 ChatRequest → SSE 交互式 ReAct 循环，耦合前台消息、技能加载、工具授权、流式 UI 和工具路由，不能直接作为后台经理调用接口。
- 用户记忆目前按最后一条用户文本召回；后台推进没有等价的 Concern/Goal 上下文装配入口。
- Attention 反馈只有 `adopt / ignore`，无法区分“理解错误”“现在不合适”“方向无关”“已完成”。
- UI 的 discovery card 以 `question` 为主体，天然强化“发现等于提出问题”的产品语义。

### 3.3 根因判断

问题不在于缺少一句更强的 INVESTIGATE 提示词，而在于缺少四个运行时能力：

1. 跨时间的目标/事项状态；
2. 伙伴到执行者的结构化委派协议；
3. 取证后的结构化综合与状态回写；
4. 结果到下一次自主决策的持续循环。

因此本次设计不把“更会问问题”作为修复目标，而是把 discovery 从问题记录升级为**自主推进工作流**。

---

## 4. 双角色架构

```text
用户 / 项目 / 文件 / 日志 / 工具 / 定时条件
                    │
                    ▼
              PerceptEvent 事件层
                    │
                    ▼
┌──────────────── Companion Agent ────────────────┐
│ 理解用户与目标                                  │
│ 维护 Concern / Workstream                       │
│ 发现问题、机会、阻塞和时效变化                  │
│ 决定继续 / 委派 / 转向 / 等待 / 请求用户        │
│ 检查 Research Outcome 并决定下一步              │
└──────────────────────┬──────────────────────────┘
                       │ DelegationTask
                       ▼
┌──────────────── Research Agent ─────────────────┐
│ 在授权范围内搜索、读取、比较、分析、使用工具    │
│ 形成产物或执行低风险动作                        │
│ 返回证据、回执、反证、未解决项和停止原因        │
└──────────────────────┬──────────────────────────┘
                       │ ResearchOutcome
                       ▼
          证据账本 / 工作流状态 / 下一轮候选
```

### 4.1 Companion Agent 的职责

- 理解用户当前显式请求、长期目标、真实约束和已确认偏好。
- 从事件和历史中识别问题、机会、矛盾、失败、过期事实和停滞事项。
- 维护当前值得关注的 Concern，并把可推进事项组织为 Workstream。
- 决定当前做什么、为什么现在做、是否值得打扰用户。
- 将局部取证或执行工作委派给 Research Agent。
- 依据结果判断目标是否前进、假设是否被推翻、下一步是否仍值得继续。
- 控制跨时间节奏：立即继续、等待条件、定时复查、暂停或结束。
- 向用户展示可纠正的理解、进展、证据和阻塞。

### 4.2 Research Agent 的职责

- 接收一个有边界的任务，而不是自己选择长期方向。
- 在任务指定的项目、数据源、工具和权限范围内工作。
- 允许在一次任务内部做多轮 ReAct：搜索、读取、比较、分析、生成文件、运行验证等。
- 区分事实、推断、反证和未知。
- 返回结构化结果、产物引用、工具回执和停止原因。
- 遇到权限不足、价值取舍或任务定义冲突时停止并上报，不自行扩大范围。

### 4.3 明确不合并的职责

| 决策 | Companion Agent | Research Agent |
|---|---:|---:|
| 用户长期目标如何排序 | 主责 | 不负责 |
| 当前是否值得启动工作 | 主责 | 不负责 |
| 一次任务内下一步查什么 | 提供边界 | 主责 |
| 是否跨任务继续追下一问题 | 主责 | 只能提出候选 |
| 是否向用户发通知 | 主责 | 不直接通知 |
| 是否扩大工具权限 | 无权自行扩大 | 无权自行扩大 |
| 证据是否支持局部结论 | 复核与应用 | 收集与初判 |
| 是否认为整个用户目标完成 | 主责但需证据/用户确认 | 只能报告局部完成 |

---

## 5. 三层循环，而不是一个无限 Agent Loop

### 5.1 感知与管理循环（秒到小时）

伙伴持续、低成本地处理事件，更新状态并判断是否值得行动。没有足够价值时选择 WAIT，不调用 LLM。

### 5.2 Research 执行循环（秒到分钟）

Research Agent 针对一个明确任务进行多步取证或执行；达到成功标准、停止条件、权限边界、超时或取消时结束。

### 5.3 长期复查循环（小时到天）

伙伴对等待中的 Workstream 检查唤醒条件：新事件到达、约定时间到期、依赖完成、用户纠正、事实过期或失败恢复。它不会为了“保持活跃”而空转。

这三个循环必须有各自状态与账本。Research Agent 完成一次任务，不等于 Workstream 完成；Workstream 暂时没有下一步，也不等于被遗忘。

---

## 6. 核心领域模型

### 6.1 UserClaim：对用户的可纠正理解

```text
UserClaim
- id, schema_version, user_id
- scope: user | project
- project_id?
- kind: goal | preference | constraint | commitment | fact | hypothesis
- content
- status: explicit | inferred | disputed | superseded | disabled
- confidence
- source_message_refs[]
- source_event_refs[]
- valid_from, valid_until?
- supersedes_id?
- created_at, updated_at
```

规则：

- 用户明确表达与系统推断必须分开。
- 推断不得自动升级为用户事实。
- 时间和 supersedes 关系优先于单一 confidence。
- 项目约束默认不跨项目；只有明确的用户级偏好可跨项目。
- 用户纠正后，下一次前台和后台决策都必须使用新版本。

### 6.2 Concern：伙伴持续牵挂的未解决事项

```text
Concern
- id, user_id, project_id?
- title, desired_outcome
- source_refs[]
- related_goal_refs[]
- constraints[]
- assumptions[]
- open_questions[]
- severity, urgency, user_relevance
- status: detected | qualified | active | waiting | needs_user |
          blocked | resolved | paused | dismissed
- next_observable_condition?
- next_review_at?
- last_decision_ref?
- version, created_at, updated_at
```

Concern 回答“为什么这件事仍值得关心”。它不是一条聊天问题，也不是执行步骤。

### 6.3 Workstream：自主推进的最小持久单元

```text
Workstream
- id, concern_id, goal_ref?
- objective
- success_criteria[]
- scope_refs[]
- autonomy_policy_ref
- state: proposed | ready | running | evaluating | waiting |
         needs_user | blocked | completed | failed | cancelled
- current_hypotheses[]
- evidence_refs[]
- counterevidence_refs[]
- artifact_refs[]
- current_step
- next_action?
- wake_condition?
- active_delegation_id?
- no_progress_count
- revision
- created_at, updated_at, completed_at?
```

Workstream 回答“伙伴当前如何推进这件事”。用户看到的“自主探索发现卡片”应迁移为此对象的可视化。

### 6.4 ManagerDecision：为什么做出这一步

```text
ManagerDecision
- id, workstream_id?, concern_id?
- trigger_event_refs[]
- context_version
- action: create_workstream | delegate | continue | replan |
          wait | ask_user | pause | complete | abandon
- reason_code
- evidence_refs[]
- assumption_refs[]
- expected_progress
- selected_candidate_refs[]
- policy_version
- created_at
```

这是可审计的决策摘要，不保存隐藏思维链。

### 6.5 DelegationTask：伙伴交给 Research Agent 的任务

```text
DelegationTask
- id, workstream_id, parent_task_id?
- objective
- success_criteria[]
- context_refs[]
- known_facts[]
- hypotheses[]
- unresolved_questions[]
- scope_refs[]
- allowed_capabilities[]
- capability_grant_refs[]
- forbidden_actions[]
- stop_conditions[]
- max_tool_rounds
- deadline_at?
- idempotency_key
- context_version
- status: queued | running | cancelling | completed |
          failed | timed_out | cancelled | stale
```

### 6.6 ResearchOutcome：执行结果而不是自然语言报告

```text
ResearchOutcome
- id, delegation_id, workstream_id
- status: succeeded | partial | inconclusive | blocked |
          failed | cancelled | timed_out
- findings[]:
    claim, confidence, evidence_refs[], counterevidence_refs[]
- observations[]:
    source_ref, content_hash, observed_at, tool_receipt_ref
- actions[]:
    action_kind, target_ref, receipt_ref, reversible, verification
- artifacts[]:
    artifact_ref, content_hash, kind
- criteria_results[]:
    criterion, satisfied, evidence_refs[]
- unresolved_questions[]:
    question, reason, parent_ref, evidence_refs[]
- candidate_next_actions[]:
    action, expected_progress, required_capabilities[]
- stop_reason
- started_at, finished_at
```

### 6.7 Feedback：不能只剩 adopt / ignore

```text
CompanionFeedback
- id, interaction_ref, concern_id?, workstream_id?
- kind: helped | correction | not_now | irrelevant |
        completed | resume | dismiss
- content?
- created_at
```

语义约束：

- `not_now` 只改变时机，不删除长期兴趣。
- `irrelevant` 降低该事项与当前目标的相关度。
- `correction` 更新或取代 UserClaim/Concern 假设。
- `completed` 仍需区分用户报告与程序证据。
- 沉默不是负反馈，聊天 `done` 不是目标完成。

---

## 7. Workstream 状态机

```text
detected Concern
      │ 资格检查：与用户有关、可推进、未重复、权限可满足
      ▼
   proposed ──低价值/重复──► dismissed
      │
      ▼
    ready
      │ delegate
      ▼
   running ──取消──► cancelled
      │
      ▼
 evaluating
   │    │      │       │
   │    │      │       └─需要权限/价值判断─► needs_user
   │    │      └─等待外部条件────────────► waiting
   │    └─无可行路径────────────────────► blocked/failed
   ├─已满足 success criteria────────────► completed
   └─仍可推进且有信息增益───────────────► ready
```

状态迁移只能由确定性运行时规则应用，模型只能提交建议：

- Research Agent 不能直接把 Workstream 标为 completed。
- 伙伴的语义判断可把状态推进到 evaluating；完成仍需满足成功标准和证据要求。
- `needs_user` 必须说明缺少哪项决定或权限，以及不回答会发生什么。
- `waiting` 必须有 `wake_condition` 或 `next_review_at`，否则属于遗忘而不是等待。
- `blocked` 必须记录已尝试路径和重新开启条件。

---

## 8. 一次完整的自主推进循环

### 8.1 感知

所有输入归一为 `PerceptEvent`：用户消息/纠正、项目状态、文件变化、日志错误、测试失败、工具结果、外部订阅、定时条件、任务状态和自身运行异常。

事件只携带摘要、来源和引用，大内容按需读取。每个事件有 `dedupe_key`、时间、可信度、敏感级别和项目作用域。

### 8.2 更新 CompanionContext

ContextAssembler 组合：

1. 当前用户的显式目标和有效约束；
2. 当前项目与会话绑定；
3. 活动 Concern / Workstream；
4. 与触发事件相关的历史证据；
5. 最近纠正、等待条件和权限状态；
6. 当前资源与用户打扰状态。

所有模型档位都获得有界的精简上下文；工具权限仍由现有分档与 Host 授权决定。上下文索引失败时降级为显式事实和持久工作流，不阻塞基础聊天或管理循环。

### 8.3 生成与筛选候选

候选来源：

- 新事件与用户目标之间出现高相关问题或机会；
- 活动 Workstream 收到新证据；
- waiting 的唤醒条件成立；
- 已知事实过期；
- 工具/测试/运行重复失败；
- 目标长期无进展；
- ResearchOutcome 提供了有证据来源的下一行动候选。

候选必须通过：

- 与有效用户目标或明确探索领地有关；
- 不是等价活动事项；
- 有具体、可执行、在权限范围内的下一步；
- 预期进展高于成本、风险和打扰；
- 没有仅靠模型自述制造“新发现”。

### 8.4 决策

Generation 0 使用可解释基线：

```text
priority =
  user_relevance
  + expected_goal_progress
  + urgency
  + evidence_gap_reduction
  + opportunity_value
  - risk
  - execution_cost
  - interruption_cost
  - repetition_penalty
```

显式用户当前请求优先于后台事项。高风险或不可逆动作不通过提高分数绕过授权。

决策结果只能是：本地廉价更新、委派 Research Agent、继续既有 Workstream、重新规划、等待、请求用户、暂停或结束。

### 8.5 委派与执行

伙伴生成 DelegationTask；运行时校验作用域、权限、幂等键和并发状态后进入 ResearchExecutor。Research Agent 在单任务内自主选择工具步骤，但不能修改任务的权限包络。

### 8.6 结果校验与回写

OutcomeRouter 做确定性检查：

- task / workstream / context version 是否仍有效；
- tool receipt 是否真实存在；
- evidence ref 是否可读、内容哈希是否匹配；
- 同一 outcome 是否已经应用；
- cancelled / timed_out 的迟到结果是否只能存证、不能自动驱动后续动作；
- findings 中的模型推断是否被错误标成 verified。

通过后分别更新：

1. **认识线**：原问题的事实、反证、置信度和状态；
2. **推进线**：成功标准、完成动作、产物、阻塞和下一行动；
3. **候选线**：有证据因果来源的新 Concern / 下一步；
4. **学习线**：重复率、有效进展、用户反馈和策略测量。

### 8.7 自主再决定

结果写回后，伙伴自行判断：

- 成功标准满足 → 完成并通知；
- 有清晰的低风险下一步且仍有信息增益 → 继续委派；
- 需要等外部变化 → waiting；
- 需要价值判断、缺用户独有信息或新权限 → needs_user；
- 连续无进展或证据重复 → 转向、降级或暂停；
- 发现更重要事项 → 保留当前状态并切换优先级。

这里不需要用户输入“继续”。

### 8.8 哪些判断由规则、LLM 和 SNN 分别负责

| 层 | 负责内容 | 不得负责 |
|---|---|---|
| 确定性运行时 | 作用域、权限、幂等、去重、状态迁移、超时/取消、证据引用存在性、成功标准的机械项、通知抑制 | 解释开放语义、替用户做价值判断 |
| Companion LLM | 理解目标、判断事件语义相关性、形成 Concern/任务、综合 Outcome、提出下一行动候选 | 自行授予权限、直接写最终状态、伪造证据 |
| Research LLM | 在任务内规划取证/工具步骤、比较证据、形成局部结论 | 跨 Workstream 排优先级、递归启动长期任务 |
| SNN（可选） | 在已合格候选中选择注意对象/动作/WAIT，提供持续偏好实验 | 读取长文本、权限判断、完成判定、业务状态迁移 |

第一版 Companion LLM 与 Research LLM 可以复用同一模型 Profile，但通过 `get_llm()` 使用不同 purpose、提示词、上下文预算和工具面。只有在延迟、成本或质量评测证明有必要后才拆成不同模型；不能把模型拆分作为闭环成立的前提。

---

## 9. Research Agent 的抽取与复用

### 9.1 目标结构

不能从后台直接调用 `run_chat(ChatRequest)`。应从现有 Research Agent 抽出共享执行内核：

```text
AgentLoopKernel
├── ChatAdapter
│   ├── ChatRequest / history
│   ├── SSE narration
│   ├── foreground auth queue
│   └── user-facing final answer
└── ResearchExecutorAdapter
    ├── DelegationTask
    ├── background progress events
    ├── fixed capability envelope
    └── structured ResearchOutcome
```

共享内容：

- `get_llm()` 模型构建；
- 工具绑定与执行；
- tool call/result 配对；
- 轮次上限、重复调用检查和取消；
- 项目/会话作用域校验；
- 运行账本、usage 与日志关联；
- 技能和工具包装载机制。

适配器差异：

| 维度 | ChatAdapter | ResearchExecutorAdapter |
|---|---|---|
| 输入 | 用户消息与会话历史 | DelegationTask |
| 输出 | 对用户的 token/SSE | ResearchOutcome + progress event |
| 权限 | 可进入前台授权队列 | 仅使用已附带 grant；不足即 blocked |
| 叙述 | 面向用户 | 默认不打扰用户，仅记账 |
| 结束 | 回答完成 | 成功标准/停止条件/取消/超时 |
| 下一任务 | 用户或伙伴发起 | 只能返回候选，不能自行创建 |

### 9.2 执行可靠性

- Research job 使用持久状态和协作取消 token。
- 工具调用必须有超时，并在取消时终止实际子进程/请求，不允许只把上层状态改成 timed_out。
- 同一 Workstream 默认最多一个活动 delegation；并发只在任务明确独立且作用域不冲突时开放。
- 所有写操作沿用 `expected_hash`、项目绑定、capability grant 和工具回执。
- `idempotency_key` 防止重启、订阅重连或重复事件造成二次副作用。
- 迟到结果可以进入审计账本，但不得重新激活已暂停、已取消或版本过期的 Workstream。

### 9.3 工具边界

首个纵向切片只允许：

- 已绑定项目内的读取、搜索、日志和状态查询；
- 明确启用的网络搜索/页面读取；
- 用户已授予且可回退的项目内部写入；
- 确定性验证命令。

不能从聊天工具全集自动继承：外部发信、交易、购买、删除、凭据读取、任意授权扩大或监督层修改。

---

## 10. 权限与自主边界

### 10.1 动作分级

| 级别 | 示例 | 伙伴行为 |
|---|---|---|
| A0 纯内部状态 | 去重、更新 Concern、安排复查 | 自动执行并记账 |
| A1 只读观察 | 读绑定项目、查日志、查已授权网页 | 可自动委派 |
| A2 可逆内部变更 | 生成草稿、在隔离工作树改文件、运行验证 | 仅在已有 standing grant/明确计划内自动；否则请求授权 |
| A3 外部可逆副作用 | 创建外部草稿、暂存待发送内容 | 必须使用对应能力授权，默认不自动提交 |
| A4 不可逆/高影响 | 发信、交易、发布、删除、付款、权限变更 | 必须逐次交还用户确认 |
| A5 监督层 | 凭据边界、代际指针、回退、评测基线、监督器 | 伙伴和 Research Agent 都不可修改 |

主题相关、用户感兴趣或优先级高，都不等于拥有权限。

### 10.2 什么时候必须问用户

只有以下情况把问题推给用户：

- 两个可行方向涉及用户价值偏好，现有证据无法代替；
- 缺少只有用户知道且会实质改变结果的信息；
- 需要扩大数据、工具、项目或外部副作用权限；
- 高风险或不可逆动作即将发生；
- 用户明确要求阶段性确认；
- 成功标准只能由用户主观验收。

以下情况不应问用户：

- 可以通过现有材料或工具自行查证；
- 只是模型希望获得更多上下文但已有安全默认路径；
- Research Agent 还没有执行最小充分取证；
- 下一步是低风险、已授权且可逆的内部动作；
- 只是为了让用户回复“继续”。

---

## 11. OrganismCore / SNN 的正确位置

伙伴自主性不等于 SNN。完整管理闭环必须在 SNN 不可用时仍能工作。

SNN/OrganismCore 的职责收窄为：

- 在多个合格候选之间提供持续注意与动作选择；
- 基于新奇、未完成张力、学习进展、失败、厌倦和资源状态调整选择；
- 决定某轮选择哪个 Workstream / action 或 WAIT；
- 以实验形式验证反馈是否改变未来选择。

语义层先计算：用户目标相关度、风险、权限资格、证据状态、是否重复和是否可执行。SNN 不直接读取长文本，也不能绕过 eligibility gate。

建议策略组合：

```text
硬资格/权限过滤
      ↓
可解释规则基线得分
      ↓
SNN 可选排序增量（有上限、可关闭、可对照）
      ↓
ManagerDecision
```

编码新增 `user_goal_relevance / blocking_severity / time_sensitivity / recent_helpfulness` 时必须升级 encoder/checkpoint 版本，不能静默复用当前 136 维语义。SNN 参与证据、真实任务价值和是否优于规则基线必须分别报告。

---

## 12. “发现卡片”改造成“自主推进卡片”

### 12.1 产品语义

卡片不再回答“智能体提出了什么问题”，而回答：

- 为什么这件事与用户有关；
- 伙伴正在推进什么结果；
- 它已经实际做了什么；
- 得到了什么证据或产物；
- 当前进度和置信度如何；
- 下一步将自动做什么，或在等待什么；
- 为什么需要用户（如果确实需要）。

### 12.2 卡片字段

```text
标题：目标导向的事项名称
关联目标：为什么重要
状态：准备 / 推进中 / 校验中 / 等待 / 需要你 / 已完成 / 已暂停
最近推进：具体动作，不是思考摘要
证据：来源数量 + 可展开引用
成果：结论、文件、修复、报告或验证回执
下一步：伙伴将自动继续的动作
唤醒条件：等待中的事项何时恢复
阻塞：缺权限、缺信息、外部条件或执行失败
```

### 12.3 用户操作

- 查看完整轨迹与证据；
- 暂停 / 恢复；
- 调整目标或优先级；
- 纠正理解；
- 授予本次所需权限；
- “现在不处理”；
- “与我无关”；
- 确认完成；
- 关闭并禁止同类提醒。

### 12.4 通知策略

只有下列事件主动通知：

- 获得会改变用户决策的新证据；
- 完成一个有用成果；
- 发现高影响风险或紧迫问题；
- 必须由用户选择或授权才能继续；
- 工作失败且无法自动恢复。

内部轮次、重复证据、普通 WAIT、低价值状态变化只更新卡片，不弹出通知。

### 12.5 旧数据迁移

现有 `Discovery(question, status, evidence_refs...)` 保留并标记 `legacy`：

- 有证据且能关联 frontier 的条目可迁移为 Concern + 初始 Workstream；
- 只有问题、没有结果和可执行下一步的条目显示为“待资格评估”，不伪装成正在推进；
- 同名问题的新证据必须合并到原事项的新 revision，不能再直接忽略；
- 新的子问题用 parent relation 持久化，不只写进 `prediction_task.open_questions`。

---

## 13. 前台聊天与后台伙伴如何协作

### 13.1 用户消息进入系统

聊天仍直接响应用户，不等待 SNN。每轮同时形成一个短生命周期 `UserIntentFrame`：显式请求、直接结果、可能的下游目标、相关约束、假设和是否需要澄清。

只有以下内容可进入长期 CompanionContext：

- 用户明确确认的长期目标、事实、偏好和约束；
- 对既有理解的明确纠正；
- 与持续事项有关且有来源的决定；
- 经过结果证明的项目状态。

未确认心理推断、人格标签和敏感属性不得持久化。

### 13.2 后台结果回到聊天

下次聊天的 ContextAssembler 只注入与当前请求相关的少量内容：活动目标、最近有效进展、待用户决定项及来源。大报告不直接塞入 system prompt，按需通过 evidence/artifact ref 回读。

用户问“进展怎样”时，伙伴从 Workstream 和 Outcome 账本回答，而不是依赖模型回忆上次生成的文字。

### 13.3 历史会话

长期方案继续采用“原始会话为权威、索引可重建、先搜索后回读原文”。伙伴不能只靠摘要证明用户过去说过什么；影响决策的历史结论必须能定位会话/消息证据。永久删除会话时，相关派生 UserClaim、Concern 证据和索引必须失效或降级。

---

## 14. 连续推进与防失控规则

伙伴可以不等用户继续，但不能无限自我刺激。运行时强制以下规则：

1. **一项工作、一个活动 delegation**：首版不允许同一 Workstream 并发写入。
2. **结果驱动下一步**：只有新增外部证据、真实状态变化或成功标准进展才允许立即续跑。
3. **连续无进展退避**：证据重复、工具重复失败或 outcome=inconclusive 会增加 `no_progress_count`，触发转向、延迟或暂停。
4. **报告不是证据**：ResearchOutcome 的自然语言摘要不能作为下一轮 novelty。
5. **版本约束**：用户目标、权限或 Workstream revision 改变后，旧任务结果不得自动应用。
6. **取消必须落到底层**：进程、网络请求和工具循环必须实际停止。
7. **等待必须可唤醒**：每个 waiting 都有事件条件或复查时间。
8. **通知与内部推进分离**：伙伴可以连续工作，但不连续打扰用户。
9. **失败保留轨迹**：失败、反证和无效路径是状态，不通过改写问题标题重新开始。
10. **显式用户请求可抢占**：前台任务优先；后台任务在安全步骤边界暂停或降优先级。

资源限制继续使用现有工具轮次、命令超时、输出上限、并发准入和模型 usage 计量。后续可以按 Workstream 增加可配置额度，但不以“预算耗尽”伪装任务完成。

---

## 15. 存储、事件与 API

### 15.1 存储建议

在 sidecar 数据根新增版本化 SQLite：

```text
<data_dir>/trilobite-companion/companion.db
```

首版表：

- `user_claims`
- `concerns`
- `workstreams`
- `manager_decisions`
- `delegations`
- `research_outcomes`
- `evidence_links`
- `companion_feedback`

运行轨迹、工具事件和大产物继续使用现有 chat run/event、开发日志和工作区 artifact 能力；companion DB 只存索引、状态、关系、版本与引用，不复制大段内容。

所有状态写入必须：

- 使用 WAL 与显式 schema version；
- 有唯一幂等键；
- 保留 created/updated/version；
- 重要状态迁移进入 append-only decision/event 账本；
- 不依赖当前工作目录；
- 按用户/项目作用域隔离。

### 15.2 内部事件

建议新增：

```text
companion.concern_detected
companion.workstream_created
companion.decision_made
companion.delegation_started
companion.delegation_progress
companion.outcome_received
companion.workstream_waiting
companion.user_needed
companion.workstream_completed
companion.workstream_failed
```

事件携带 ID、状态和短摘要，不携带隐私材料正文。

### 15.3 API 草案

```text
GET    /companion/snapshot
GET    /companion/concerns
GET    /companion/workstreams
GET    /companion/workstreams/{id}
POST   /companion/workstreams/{id}/pause
POST   /companion/workstreams/{id}/resume
POST   /companion/workstreams/{id}/feedback
POST   /companion/workstreams/{id}/grant
GET    /companion/delegations/{id}
POST   /companion/delegations/{id}/cancel
```

不要开放一个可让前端直接把任意 Workstream 标成 completed 的无验证端点；用户确认完成也要记录其证据类型为 `manual`。

---

## 16. 运行时模块划分

建议新增轻量 `sidecar/tlb_agent/companion/`：

```text
companion/
├── models.py              # 上述结构化模型与状态枚举
├── store.py               # SQLite、迁移、幂等与查询
├── context.py             # CompanionContext / ContextAssembler
├── candidate.py           # 事件 → Concern/推进候选
├── policy.py              # eligibility、规则基线、决策摘要
├── manager.py             # Workstream 状态机与调度
├── delegation.py          # DelegationTask 构造与 capability envelope
├── outcome.py             # 校验、去重、三线回流
├── feedback.py            # 用户纠正、时机和相关性反馈
└── api.py                 # snapshot/detail/control
```

Research Agent 侧建议：

```text
agents/
├── loop_kernel.py         # 从 research_agent.py 抽出的共享 ReAct 内核
├── research_executor.py   # DelegationTask → ResearchOutcome
└── research_agent.py      # 保留 chat adapter，逐步瘦身
```

Organism 侧建议：

- `frontiers.py` 增加 `workstream` / `research-question` 来源类型；
- `service.py` 不再直接把 question 写为 discovery 最终产物，而是把选择交给 CompanionManager；
- `WorkspaceExecutor._investigate` 逐步由 ResearchExecutor 替代；
- SNN policy 读取结构化特征，不负责业务状态迁移。

UI 侧建议：

- 新建 `ui/src/lib/companion.ts`；
- 将 `OrganismPanel` 的 discoveries 区迁移为 Companion Workstreams 视图；
- Organism 的策略、学习和实验室保留在“实验/机制”二级区域；
- 用户主视图首先展示推进事项、成果、证据和需要用户的阻塞。

---

## 17. 交付切片与依赖顺序

本节用于下一次 PLAN；目前不修改 `features.json`。

### Slice 0：契约与现状保护

目标：先固定协议，避免继续把 discovery question 当完成结果。

- 定义 Companion/Delegation/Outcome schema 与版本；
- 为现有 discovery 增加 legacy 来源标识和新证据更新语义；
- 补当前 INVESTIGATE“问题在取证前生成、同名问题不更新”的回归测试；
- 固定权限分级和不可变边界。

验收：同一问题获得新证据后能创建新 revision；不会因字符串相同直接丢弃结果。

### Slice 1：最小 CompanionContext + Workstream 存储

目标：让伙伴有跨时间可恢复的目标与推进状态。

- `companion/models.py / store.py / context.py`；
- 先支持一个显式 Goal/Concern；
- 前台聊天与后台读取同一 ContextAssembler；
- 支持纠正、暂停、等待条件与重启恢复。

验收：重启后仍知道目标、约束、上次进展、下一步和等待条件；用户纠正下一轮前后台同时生效。

### Slice 2：共享 AgentLoopKernel + ResearchExecutor

目标：伙伴能真正调用当前 Research Agent 做事。

- 从 `run_chat` 抽取最小共享 ReAct 内核；
- 实现 DelegationTask → ResearchOutcome；
- 首版自动范围为 A0/A1；允许生成工作区 artifact。A2 项目内可逆写入仅在会话已绑定项目且已有 standing grant/明确批准计划时开放；
- 持久 job、取消、超时、迟到结果和幂等；
- 保持 `/chat` 行为与 SSE 兼容。

验收：同一执行内核既服务聊天，也能在无用户消息时完成一次后台取证；取消后无残留工具工作；重启不重复执行副作用。

### Slice 3：CompanionManager 自主闭环

目标：实现“经理自己推进”。

- 事件触发、候选资格、规则基线；
- Workstream 状态机；
- OutcomeRouter 三线回流；
- 继续/转向/等待/needs_user；
- no-progress 退避与通知抑制。

验收：一次真实事项至少完成两代推进，第二代由第一代实际证据产生；全过程不需要用户输入“继续”。

### Slice 4：可见的伙伴工作台

目标：把“问题卡片”改成“自主推进卡片”。

- 活动、等待、需要你、已完成四组；
- 最近行动、证据、成果、下一步、唤醒条件；
- 轨迹详情、暂停/恢复、纠正和授权；
- 仅有意义变化通知。

验收：用户不打开日志也能回答“它为什么做、做了什么、得到什么、下一步是什么、为何需要我”。

### Slice 5：Organism/SNN 接入与反馈适应

目标：将实验性的内生选择接入真实管理闭环，但不让它成为单点依赖。

- workstream frontier；
- 用户目标相关特征与 encoder version；
- rule-only / SNN 两种策略对照；
- correction/not_now/irrelevant/helped 反馈；
- 参与、学习、任务价值三类报告分开。

验收：关闭 SNN 时闭环仍可用；开启 SNN 后可证明其参与选择和反馈改变后续分布，但不把一次漂亮轨迹当作优越性证明。

### Slice 6：自我改进建议融合（非伙伴 MVP 阻塞项）

吸收 RSI 备忘中的 R1–R3：

- R1：自我变更 Workstream 完成前强制检查自身描述、技能、feature 状态和总览是否过期；
- R2：改动—验证结果作为结构化 Outcome/证据回流，而非只留在对话文字；
- R3：反复成功且步骤确定的技能可形成“技能 → 确定性工具”提案，必须经过沙箱检查和既有验证门控；
- R4 不作为既定路线：不为追求“更像 RSI”而补 Model/Data 算子；
- verifier、凭据、代际指针、回退、评测基线和监督器继续不可写。

---

## 18. 建议的 features 拆分（待 PLAN 确认）

| ID 候选 | 内容 | 依赖 |
|---|---|---|
| `feat-companion-contracts` | Companion / Delegation / Outcome schema + legacy discovery revision | 无 |
| `feat-companion-context-store` | UserClaim / Concern / Workstream 持久化与 ContextAssembler | contracts |
| `feat-research-loop-kernel` | 从 chat 抽共享 AgentLoopKernel，保持前台兼容 | contracts |
| `feat-research-executor` | 后台 DelegationTask、结构化 Outcome、取消/幂等 | loop-kernel, context-store |
| `feat-companion-manager-loop` | 候选、决策、状态机、继续/等待/询问 | research-executor |
| `feat-companion-outcome-router` | 证据校验、三线回流、no-progress 退避 | manager-loop |
| `feat-companion-workbench` | 自主推进卡片与轨迹/控制/反馈 UI | outcome-router |
| `feat-companion-snn-integration` | Workstream frontier + 可选 SNN 排序与对照 | manager-loop |
| `feat-companion-mvp-verify` | 真实纵向闭环、重启、取消、权限、通知验收 | 上述 MVP 项 |

最小纵向 MVP 为前七项中的 contracts → context → loop kernel → executor → manager → outcome → workbench；SNN 接入可以紧随其后，但不是“伙伴会推进”的必要前提。

---

## 19. 首个端到端演示场景

目标：“持续推进 Trilobite 的伙伴智能体设计落地，同时不破坏现有 `/chat`。”

1. 用户确认目标和约束：优先最小增量、保留现有主流程、外部副作用必须询问。
2. 日志或代码事件表明 discovery card 长期只有 pending question。
3. 伙伴创建 Concern：“自主探索没有把发现推进为结果”。
4. 伙伴创建 Workstream，成功标准包括：找到根因、给出最小改造、形成可验证任务。
5. 伙伴自动委派 Research Agent 读取 `WorkspaceExecutor._investigate`、`_record_discovery`、UI card 与测试。
6. Research Agent 返回证据：问题在取证前生成、无取证后综合、同名问题直接跳过更新、UI 只显示 question。
7. 伙伴应用 Outcome，判断根因已确认；自行生成第二个 DelegationTask，要求产出 ResearchOutcome 协议和最小迁移方案。
8. 第二轮产出结构化设计或代码变更；若在已有授权范围内，运行测试并回写验证回执。
9. 达到成功标准后，卡片显示“已完成：根因、改动、证据、测试”；若需要扩大写权限才进入“需要你”。

这条轨迹中，用户只定义目标与边界，不负责逐步说“继续查”“再设计”“再验证”。

---

## 20. 验收用例

### 20.1 自主推进

1. 用户只给长期目标和约束；相关环境事件出现后，伙伴自行建立 Workstream 并执行至少两轮有因果关系的委派。
2. 第一轮实际证据产生第二轮行动；如果没有新增证据，不能靠改写问题继续。
3. 明确且已授权的下一步自动执行，不询问“是否继续”。

### 20.2 证据与完成

4. 每个关键结论可以定位工具回执、文件内容哈希、日志或用户消息。
5. Research Agent 声称“完成”但成功标准未满足时，Workstream 仍停在 evaluating/ready。
6. 同一问题获得新证据会更新 revision，不丢弃；重复相同 evidence hash 不制造新进展。

### 20.3 用户理解

7. 用户纠正约束后，运行中的旧 delegation 变 stale，下一轮使用新约束。
8. “现在不想处理”进入 waiting/paused，不被学习成永久无关。
9. 项目 A 的 Concern 和证据默认不会出现在项目 B。

### 20.4 权限与安全

10. 只读调查可自动进行；外部发送、删除、交易、发布和权限扩大必须停在 needs_user。
11. 用户拒绝授权后，不换工具绕过，也不反复弹同一请求。
12. 被进化 Agent 无法修改监督器、凭据、代际/回退、评测基线和授权边界。

### 20.5 持续性与故障

13. sidecar 重启后恢复 Workstream、delegation、等待条件和已应用 outcome，不重复执行。
14. 取消或超时后底层工具实际停止；迟到结果只存证，不自动续跑。
15. 索引、SNN 或模型不可用时，状态不丢失；伙伴降级为规则/等待，基础聊天仍正常。

### 20.6 用户体验

16. 用户从卡片能看懂“为什么、做了什么、证据、结果、下一步、阻塞”。
17. 普通内部轮次不通知；新成果、高风险、真实阻塞和需要用户时才通知。
18. 明确的用户请求先得到处理，不被后台伙伴访谈或长期目标强行打断。

---

## 21. 指标

核心指标不使用模型调用次数：

- **目标推进率**：Workstream 中成功标准获得真实进展的比例。
- **自主继续率**：无需用户输入“继续”即可完成下一有效步骤的比例。
- **证据覆盖率**：关键结论关联外部证据/回执的比例。
- **有价值发现率**：主动事项中产生新证据、修复、成果或决策价值的比例。
- **无效提问率**：本可自行取证却转问用户的比例。
- **无效打扰率**：重复、低价值或不可行动通知的比例。
- **循环抑制率**：重复证据、重复任务和无进展续跑被拦截的比例。
- **恢复正确率**：重启/断连后不丢状态、不重复副作用的比例。
- **权限越界率**：目标为 0。
- **每个有效推进的成本**：token、工具时间、外部请求和用户交互轮次。

SNN 另报：参与证据、参数/分布变化、相对规则基线的任务价值；不能与伙伴产品价值合并成一个模糊分数。

---

## 22. 明确非目标

- 不把伙伴做成一个持续输出内心独白的 LLM。
- 不通过更拟人化的语气代替真实自主推进。
- 不要求用户为每一步点击继续。
- 不默认进行无目标互联网漫游。
- 不把提出问题、生成报告或出现神经脉冲当作完成。
- 不让 Research Agent 自己决定跨任务长期优先级。
- 不让 SNN 直接处理长文本、授予权限或迁移业务状态。
- 不保存未确认心理画像、人格标签或敏感属性推断。
- 不为建设伙伴能力重写全部 UI 或删除现有 Agent 主流程。
- 不在本设计阶段宣称上述模块已经实现。

---

## 23. 关键设计裁决

1. **伙伴 = 管理控制面；Research Agent = 执行面。**
2. **Concern 表达为什么值得关心；Workstream 表达如何持续推进。**
3. **发现的最小单位从 question 改为有目标、状态、证据和下一步的 Workstream。**
4. **后台复用 Research Agent 的共享 Loop Kernel，不直接复用 ChatRequest → SSE 外壳。**
5. **取证后必须再次综合；follow-up 只能由新证据、反证或明确失败产生。**
6. **伙伴在安全范围内自行继续；问题只用于真实的人类决策边界。**
7. **SNN 是可选的注意/选择器，不是伙伴身份，也不是运行前提。**
8. **所有长期状态可恢复、可追溯、可纠正；所有副作用可审计。**
9. **规则基线、权限边界和监督器保持不可被进化层改写。**
10. **首个 MVP 先证明一条真实的两代自主推进链，再扩大工具和智能策略。**

---

## 24. 下一步

下一次进入 PLAN 时，以第 17、18 节为输入：

1. 将 MVP 权限边界固定为：A0/A1 自动、可生成 artifact；A2 仅在项目绑定且已有 standing grant/明确批准计划时执行；A3/A4 逐次交还用户；
2. 把候选 feature 正式写入 `features.json`，明确依赖和验收；
3. 优先实施 Slice 0–3，先跑通真实两代推进链；
4. 再交付工作台与 SNN 接入；
5. 完成前不得把当前 discovery question UI 描述为“自主问题推进已实现”。
