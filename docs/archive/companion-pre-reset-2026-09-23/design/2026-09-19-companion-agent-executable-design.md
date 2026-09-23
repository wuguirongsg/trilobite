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

- 独立 UI 与常驻窗口系统：`docs/design/2026-09-20-companion-ui-and-window-system.md`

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
3. **Research Agent 是可选执行者**：伙伴自身保留完整工具执行能力，也可以通过后台任务契约调用当前 Research Agent；不能把后台工作伪装成一条用户聊天消息。
4. **核心闭环是“感知 → 发现 → 推进 → 验证 → 再决定”**：提问只是遇到用户价值判断、缺少关键事实或需要新权限时的一种出口。
5. **伙伴跨前台与后台共享上下文**：用户在聊天中确认的目标、约束和纠正必须能被后台推进使用；后台得到的新证据也必须能在后续聊天中自然接续。
6. **真实证据优先**：模型生成的报告、问题或摘要不是外部新事实，不能循环引用为新的发现或奖励。
7. **自主不等于越权**：价值取舍、权限扩大、不可逆外部副作用和监督层变更仍交还用户。
8. **方向模糊不是默认阻塞**：用户可以只给一个大致方向。伙伴应自行形成暂定目标树、识别关键未知、选择低风险可逆探索，并随着证据修订目标与路径；不能因为没有精确任务规格就停下来等待用户拆解。
9. **达成只是里程碑，不是认知终点**：局部成功标准满足后，伙伴必须做成就复盘，判断残余问题、副作用、新机会和下一层目标，并继续推进或转入有唤醒条件的维护观察；不能把一次 `completed` 当作整个方向永久结束。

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
- 将用户给出的模糊方向自主展开为可检验的暂定目标、假设、优先级和最小行动，不要求用户先写出完整任务说明。
- 从事件和历史中识别问题、机会、矛盾、失败、过期事实和停滞事项。
- 维护当前值得关注的 Concern，并把可推进事项组织为 Workstream。
- 决定当前做什么、为什么现在做、是否值得打扰用户。
- 根据成本、时长、并行价值和任务复杂度，自行执行或将工作委派给 Research Agent；默认将较重的具体任务委派出去，但不是硬限制。
- 依据结果判断目标是否前进、假设是否被推翻、下一步是否仍值得继续。
- 在阶段目标达成后进行成就复盘，形成下一层 Workstream、维护观察或有依据的停止决定。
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

### 4.4 三方关系：两类对话，一类委派

系统中确实存在三条关系，但它们不能都使用相同的“聊天”语义：

```text
① 用户 ←→ Research Agent
   main_agent Conversation
   用户直接发起、面向一次研究或执行任务

② 用户 ←→ Companion Agent
   companion Conversation
   讨论方向、需求、约束、进展、纠正与长期协作

③ Companion Agent → Research Agent
   DelegationTask / ProgressEvent / BlockedRequest / ResearchOutcome
   经理—执行者协议，不是开放式 Conversation
```

如果第③条变成无 owner、无停止条件的自由对谈，两个通用智能体又各自改写目标并并发执行，会产生结构性冲突：

- 两个 Agent 同时重写目标和成功标准；
- 重复搜索、重复修改或重复产生外部副作用；
- Research Agent 反向要求 Companion 再研究，形成递归委派或自我对话；
- 两边都向用户提问，用户不知道谁在负责；
- 自由文本在转述中丢失权限、证据来源和停止条件；
- 一方认为完成、另一方继续扩张，无法确定 Workstream 状态；
- 两套模型循环叠加 token、延迟和失败重试。

因此第③条必须是**有状态、可见且类型化的协作协议**，而不是无边界闲聊。消息正文可以使用自然语言，支持伙伴和 Research Agent 多轮讨论任务；每条消息必须归属 Delegation，并标注 instruction/question/answer/progress/blocked/amendment/outcome 等类型、引用和轮次。Companion 是 Workstream 的唯一 owner；Research Agent 是某个 Delegation 的 executor。Research Agent 可以在 Delegation 内自主规划和调用工具，但不能改写父 Direction、创建新的长期 Workstream、扩大权限或把任务再次委派给 Companion。

这项 owner 约束不意味着限制 Companion 的工具能力。Companion 与 Research Agent 复用同一个 ReAct 内核、工具注册表和执行包装；Companion 可以自己搜索、分析、修改和验证，也可以调用 Research Agent。优先委派具体重任务属于提示词中的行为策略，不通过角色 ACL 强制。真正的权限只来自用户授权、项目作用域和系统不可变安全边界，与“当前是 Companion 还是 Research”无关。

### 4.5 同一个 Research Agent 的两种运行身份

现有用户—Research Agent 对话继续保留；后台执行复用同一 AgentLoopKernel，但创建不同 run mode：

| 维度 | Foreground Research Chat | Delegated Research Run |
|---|---|---|
| 发起者 | 用户 | CompanionManager |
| 协议 | ChatRequest / Conversation | DelegationTask |
| 谁拥有目标 | 用户当前对话 | Companion Workstream |
| 澄清对象 | 直接询问用户 | 返回 BlockedRequest 给 Companion |
| 权限 | 统一 Host 授权策略 | 统一 Host 授权策略；task 携带已有 grant，缺少时返回授权请求 |
| 输出 | 用户可读回答 | ResearchOutcome + evidence/receipt |
| 是否进入对话列表 | main_agent 列表 | 否，进入 Workstream Timeline |
| 能否产生下一长期目标 | 可建议给用户 | 只能返回 candidate_next_actions |

两种身份不能在同一个 run 中途互换。用户若选择“接管”后台运行，运行时先在安全步骤边界暂停 Delegation，再创建新的 foreground conversation，并通过稳定引用带入目标、证据和剩余问题。

---

## 5. 三层循环，而不是一个无限 Agent Loop

### 5.1 感知与管理循环（秒到小时）

伙伴持续、低成本地处理事件，更新状态并判断是否值得行动。没有足够价值时选择 WAIT，不调用 LLM。

### 5.2 Research 执行循环（秒到分钟）

Research Agent 针对一个明确任务进行多步取证或执行；达到成功标准、停止条件、权限边界、超时或取消时结束。

### 5.3 长期复查循环（小时到天）

伙伴对等待中的 Workstream 和处于维护状态的长期方向检查唤醒条件：新事件到达、约定时间到期、依赖完成、用户纠正、事实过期、失败恢复或阶段成果出现退化。它不会为了“保持活跃”而空转。

这三个循环必须有各自状态与账本。Research Agent 完成一次任务，不等于 Workstream 完成；Workstream 完成不等于长期 Direction 完成；Workstream 暂时没有下一步，也不等于被遗忘。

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

### 6.2 Direction：允许模糊但持续有效的用户方向

```text
Direction
- id, user_id, project_id?
- statement
- source_refs[]
- status: active | maintaining | paused | retired
- clarity: vague | emerging | operational
- value_constraints[]
- scope_boundary[]
- autonomy_envelope_ref
- success_signals[]
- current_horizon?
- horizon_history[]
- working_hypotheses[]
- next_review_at?
- version, created_at, updated_at
```

Direction 表达“用户希望事情大致朝哪里变化”，它可以天然是开放和不完整的，例如“把这个项目持续做得更可靠”“帮我持续关注这个领域”“推进产品真正有人使用”。伙伴不得强迫用户先把它改写成精确 SMART 任务。

`success_signals` 是判断方向是否改善的信号，不是宣称整个方向可以一次完成的终局条件。伙伴从 Direction 中自主选择当前 `horizon`（阶段性推进边界），再创建有明确成功标准的 Workstream。方向的解释必须带假设和版本；新证据可以修订 horizon，但不能悄悄改变用户明确的价值约束、作用域或授权边界。

### 6.3 Concern：伙伴持续牵挂的未解决事项

```text
Concern
- id, user_id, project_id?, direction_id?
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

### 6.4 Workstream：自主推进的最小持久单元

```text
Workstream
- id, concern_id, direction_id?, goal_ref?
- objective
- objective_origin: user_explicit | companion_derived
- interpretation_confidence
- framing_assumptions[]
- success_criteria[]
- scope_refs[]
- autonomy_policy_ref
- state: proposed | orienting | ready | running | evaluating |
         reflecting | waiting | needs_user | blocked |
         completed | failed | cancelled | superseded
- current_hypotheses[]
- evidence_refs[]
- counterevidence_refs[]
- artifact_refs[]
- current_step
- next_action?
- successor_workstream_refs[]
- achievement_review_ref?
- wake_condition?
- active_delegation_id?
- no_progress_count
- revision
- created_at, updated_at, completed_at?
```

Workstream 回答“伙伴当前如何推进这个阶段目标”。它必须有固定的阶段性成功标准，因此可以真实完成；但它只是 Direction 的一个推进单元。用户看到的“自主探索发现卡片”应迁移为此对象的可视化。

### 6.5 ManagerDecision：为什么做出这一步

```text
ManagerDecision
- id, direction_id?, workstream_id?, concern_id?
- trigger_event_refs[]
- context_version
- action: frame_direction | select_horizon | create_workstream |
          delegate | continue | replan | reflect | create_successor |
          maintain | wait | ask_user | pause | complete | abandon
- reason_code
- evidence_refs[]
- assumption_refs[]
- expected_progress
- selected_candidate_refs[]
- policy_version
- created_at
```

这是可审计的决策摘要，不保存隐藏思维链。

### 6.6 DelegationTask：伙伴交给 Research Agent 的任务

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

### 6.7 ResearchOutcome：执行结果而不是自然语言报告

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

Delegation 运行期间只允许以下协议消息：

```text
DelegationMessage
- delegation_id, seq, sender, kind
- content
- context_refs[]
- reply_to?
- created_at

ProgressEvent
- delegation_id, seq, phase, summary, evidence_refs[], created_at

BlockedRequest
- delegation_id, code
- missing_information[]
- required_capabilities[]
- options[]
- safe_default?
- current_evidence_refs[]

TaskAmendment
- delegation_id, expected_task_version, new_task_version
- changed_constraints[]
- added_context_refs[]
- reason
```

- `ProgressEvent` 只用于可观测性，不能驱动 Companion 把未完成结果当作事实；
- Research Agent 遇到不清楚之处先做任务范围内的最小取证，仍阻塞时返回 `BlockedRequest`，不得直接另开渠道询问用户；
- Companion 优先用已确认 Context 回答；只有用户独有事实、价值取舍或新权限才生成 `needs_user`；
- Companion 修改任务只能发送版本化 `TaskAmendment`。旧版本运行到下一个安全边界后停止或重装上下文，不能静默改变正在执行的目标；
- 自然语言往返封装为 `DelegationMessage`，不能脱离 delegation id、消息类型、上下文引用和轮次上限形成无限闲聊；
- 所有消息、实际注入的上下文清单、工具调用/结果、模型/usage、进度、阻塞、修订和 Outcome 进入只读 `DelegationTrace`，供用户展开审计；不把它注册为第三套可写 Conversation。

### 6.8 AchievementReview：阶段达成后的强制反思

```text
AchievementReview
- id, workstream_id, direction_id?
- achieved_criteria[]
- residual_gaps[]
- regressions_or_side_effects[]
- newly_visible_opportunities[]
- invalidated_assumptions[]
- direction_progress_assessment
- candidate_successors[]
- decision: create_successor | maintain | ask_user
- evidence_refs[]
- next_review_at?
- created_at
```

成就复盘不能改写已经完成的 Workstream 成功标准，也不能用新目标否定刚完成的成果。它只判断：这个里程碑对更高层 Direction 意味着什么，以及下一步是否仍有足够的目标价值。

### 6.9 Feedback：不能只剩 adopt / ignore

```text
CompanionFeedback
- id, interaction_ref, concern_id?, workstream_id?
- kind: helped | correction | not_now | irrelevant |
        completed | good_enough | resume | dismiss
- content?
- created_at
```

语义约束：

- `not_now` 只改变时机，不删除长期兴趣。
- `irrelevant` 降低该事项与当前目标的相关度。
- `correction` 更新或取代 UserClaim/Concern 假设。
- `completed` 仍需区分用户报告与程序证据。
- `good_enough` 表示用户认为当前方向已经达到足够水平；伙伴停止主动扩展，只保留用户允许的维护观察。
- 沉默不是负反馈，聊天 `done` 不是目标完成。

---

## 7. Workstream 状态机

```text
detected Concern
      │ 资格检查：与用户方向有关、未重复、存在安全的定向或推进动作
      ▼
   proposed ──低价值/重复──► dismissed
      │
      ▼
  orienting ──低风险取证/形成暂定目标与成功标准──┐
      │                                          │
      │ 仅价值取舍/权限边界无法自主决定          │
      ├──────────────────────────► needs_user     │
      │                                          │
      └──────────────────────────────────────────┘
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
   ├─已满足 success criteria────────────► reflecting
   └─仍可推进且有信息增益───────────────► ready

reflecting
   ├─仍有高价值下一层目标──► completed + successor Workstream
   ├─成果需持续守护────────► completed + Direction maintaining
   ├─下一层涉及用户价值────► completed + needs_user Concern
   └─边际价值不足──────────► completed + Direction next_review_at
```

状态迁移只能由确定性运行时规则应用，模型只能提交建议：

- Research Agent 不能直接把 Workstream 标为 completed。
- 伙伴的语义判断可把状态推进到 evaluating；阶段达成仍需满足成功标准和证据要求，随后必须进入 reflecting。
- `orienting` 不是等待用户补需求，而是伙伴主动读取背景、比较可能路径、选择可逆试探并形成暂定 framing；只有价值冲突或权限边界才进入 needs_user。
- `reflecting` 必须产出 AchievementReview。旧 Workstream 完成后冻结成功标准和证据；继续推进通过 successor Workstream 表达，禁止偷偷移动完成线。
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

1. 当前用户的 Direction、显式目标和有效约束；
2. 当前项目与会话绑定；
3. 活动 Concern / Workstream；
4. 与触发事件相关的历史证据；
5. 最近纠正、等待条件和权限状态；
6. 当前资源与用户打扰状态。

所有模型档位都获得有界的精简上下文；工具权限仍由现有分档与 Host 授权决定。上下文索引失败时降级为显式事实和持久工作流，不阻塞基础聊天或管理循环。

### 8.3 模糊方向的自主定向

用户只给大致方向时，伙伴执行 `Orientation Loop`，而不是默认提出澄清问题：

1. 从用户原话、已有目标、项目现状和约束形成 Direction；
2. 列出少量互斥或互补的解释假设，并标记置信与依据；
3. 区分模糊性的类型；
4. 优先选择能同时为多个解释提供信息、低风险且可逆的观察或实验；
5. 根据证据选定当前 horizon，生成暂定 objective 与固定的 Workstream success criteria；
6. 在推进中持续校正 framing；若假设失效则显式 supersede/replan，而不是悄悄改目标。

模糊性分流：

| 类型 | 例子 | 默认行为 |
|---|---|---|
| 事实不清 | 不知道当前问题到底在哪 | 自主取证 |
| 方法不清 | 有多种实现或研究路径 | 做低成本比较或最小实验 |
| 优先级不清 | 多个候选都可能有价值 | 用用户相关度、阻塞度、可逆性和信息增益排序，先推进一项 |
| 价值取舍不清 | 增长与隐私、速度与质量取舍 | 先收集能缩小选项的事实；仍会实质改变结果时询问用户 |
| 权限边界不清 | 是否可写文件、发信或发布 | 不推断授权，停在授权边界 |

默认自主原则是：**在不锁死用户选择的前提下，先做最能减少关键未知的可逆动作。** 伙伴可以自行决定“先做什么”，但不能把自己偏好的价值函数冒充用户意图。

### 8.4 生成与筛选候选

候选来源：

- 新事件与用户目标之间出现高相关问题或机会；
- 一个 active Direction 仍没有清晰 horizon，需要自主定向；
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

### 8.5 决策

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

决策结果只能是：自主定向、选择当前 horizon、本地廉价更新、委派 Research Agent、继续既有 Workstream、重新规划、成就复盘、创建后继 Workstream、进入维护、等待、请求用户或暂停。Direction 的永久退役不能仅由“伙伴认为完成”触发。

### 8.6 委派与执行

伙伴生成 DelegationTask；运行时校验作用域、权限、幂等键和并发状态后进入 ResearchExecutor。Research Agent 在单任务内自主选择工具步骤，但不能修改任务的权限包络。

### 8.7 结果校验与回写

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

### 8.8 自主再决定

结果写回后，伙伴自行判断：

- 成功标准满足 → 进入成就复盘，而不是直接结束 Direction；
- 有清晰的低风险下一步且仍有信息增益 → 继续委派；
- 需要等外部变化 → waiting；
- 需要价值判断、缺用户独有信息或新权限 → needs_user；
- 连续无进展或证据重复 → 转向、降级或暂停；
- 发现更重要事项 → 保留当前状态并切换优先级。

这里不需要用户输入“继续”。

### 8.9 达成后的持续反思与推进

一次任务“成功”后，伙伴必须区分三个层级：

```text
Delegation 成功：这一次执行完成
        ≠
Workstream 达成：这一阶段的固定成功标准满足
        ≠
Direction 足够：用户希望的长期变化已达到当前可接受水平
```

Workstream 达成后执行一次有界 AchievementReview：

1. 复核成果是否真实、稳定，是否存在未覆盖条件；
2. 检查执行产生的副作用、退化风险和新暴露的瓶颈；
3. 回到父 Direction，判断本次成果改变了什么；
4. 寻找更高价值的下一层 horizon，而不是仅做同一任务的无穷润色；
5. 计算继续推进的预期边际价值、风险、成本与用户打扰；
6. 选择创建 successor Workstream、进入 maintaining、请求价值判断，或设置下一次复查时间。

持续反思不是无限扩张。必须同时满足以下条件才自动创建 successor：

- 与原 Direction 和用户价值约束有可解释的直接关系；
- 有新增证据、残余缺口、可测退化风险或明确机会；
- 下一步可逆且在现有权限范围内；
- 预期边际价值大于成本、风险和打扰；
- 不是通过提高成功标准来否定已经完成的 Workstream；
- 用户没有给出 `good_enough / pause / dismiss` 信号。

若没有值得立即执行的下一步，伙伴进入 `maintaining` 或带 `next_review_at` 的安静等待。它仍保留方向、成果、监测条件和重新唤醒能力，而不是从此遗忘。

伙伴不能仅凭自己判断“已经做完”就永久退役 Direction。`retired` 只由用户明确停止/删除、方向被用户的新方向显式取代，或其作用域客观消失后经可审计规则产生；普通“当前没有更多高价值动作”只能进入 maintaining。

### 8.10 哪些判断由规则、LLM 和 SNN 分别负责

| 层 | 负责内容 | 不得负责 |
|---|---|---|
| 确定性运行时 | 作用域、权限、幂等、去重、状态迁移、超时/取消、证据引用存在性、成功标准的机械项、强制成就复盘、通知抑制 | 解释开放语义、替用户做价值判断 |
| Companion LLM | 将模糊方向形成暂定目标树、判断事件语义相关性、形成 Concern/任务、综合 Outcome、提出下一 horizon | 自行授予权限、直接写最终状态、伪造证据、偷偷改变用户价值约束 |
| Research LLM | 在任务内规划取证/工具步骤、比较证据、形成局部结论 | 跨 Workstream 排优先级、递归启动长期任务 |
| SNN（可选） | 在已合格候选中选择注意对象/动作/WAIT，提供持续偏好实验 | 读取长文本、权限判断、完成判定、业务状态迁移 |

第一版 Companion LLM 与 Research LLM 可以复用同一模型 Profile，并通过 `get_llm()` 使用不同 purpose、提示词和上下文预算；两者绑定同一工具注册表，实际可用项由当前 run scope 和统一授权决定。只有在延迟、成本或质量评测证明有必要后才拆成不同模型；不能把模型拆分作为闭环成立的前提。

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
    ├── shared tool registry / run scope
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
| 权限 | 统一 Host 授权策略 | 统一 Host 授权策略；不足时形成 blocked/auth request |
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
- 每个活动 Delegation 持有 `(project_scope, workstream_id, capability_scope)` 执行租约；同一作用域的冲突性写入只能有一个 executor。
- Companion 具有同样的变更工具；若决定从“委派执行”切为“自己执行”，需要先 amend、pause 或 cancel 活动 Delegation，避免两条循环并发写同一目标。
- 用户直接启动的 foreground Research run 若改变了同一项目状态，通过文件 revision/event 使旧 Delegation 变 stale；ResearchExecutor 必须重新读取或停止，不能覆盖用户的新结果。
- Research Agent 不得调用 `delegate_research`、创建 Companion Workstream 或向自身递归委派。

### 9.3 工具同构与行为路由

Companion 与 Research Agent 使用相同的 `AgentLoopKernel`、工具注册表、工具 schema、调用/结果配对、取消、usage 和运行账本机制。工具是否可用只由当前项目/数据作用域、用户 grant 与系统不可变安全边界决定，不因 Agent 角色不同而裁剪。

首个纵向切片对两者共同开放：

- 已绑定项目内的读取、搜索、日志和状态查询；
- 明确启用的网络搜索/页面读取；
- 用户已授予且可回退的项目内部写入；
- 确定性验证命令。

外部发信、交易、购买、删除、凭据读取、授权扩大或监督层修改继续受系统统一安全策略控制；这不是 Companion/Research 的角色权限差异。

工具能力相同，默认行为通过 Companion system prompt 和委派决策策略引导：

| 情况 | Companion 默认选择 | 是否强制 |
|---|---|---:|
| 单步、低成本、能立即完成 | 自己调用工具 | 否 |
| 需要多步搜索、证据综合或较长执行 | 委派 Research Agent | 否 |
| 可并行且不会争用同一作用域 | 委派以释放管理循环 | 否 |
| 伙伴已有充分上下文且委派成本更高 | 自己完成 | 否 |
| 已有同作用域 Delegation 正在写入 | 继续委派，或先暂停/取消再自己执行 | 是，属于并发一致性而非角色权限 |
| 外部不可逆副作用 | 走统一用户授权 | 是，属于系统安全边界 |

因此 Research Agent 对 Companion 来说是一个可选的异步“智能体型工具”，不是唯一执行出口。冲突由单一 Workstream owner、活动执行租约、revision/stale 检测和取消协议解决，而不是通过削弱 Companion 的工具权限解决。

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
- 当前采用了怎样的暂定目标解释，哪些仍是假设；
- 伙伴正在推进什么结果；
- 它已经实际做了什么；
- 得到了什么证据或产物；
- 当前进度和置信度如何；
- 下一步将自动做什么，或在等待什么；
- 当前里程碑达成后，伙伴反思出了什么下一层方向；
- 为什么需要用户（如果确实需要）。

### 12.2 卡片字段

```text
标题：目标导向的事项名称
关联目标：为什么重要
当前 horizon：伙伴自主选择的阶段推进边界
暂定假设：模糊方向是如何被解释的，可展开纠正
状态：准备 / 推进中 / 校验中 / 等待 / 需要你 / 已完成 / 已暂停
最近推进：具体动作，不是思考摘要
证据：来源数量 + 可展开引用
成果：结论、文件、修复、报告或验证回执
下一步：伙伴将自动继续的动作
里程碑复盘：残余缺口 / 副作用 / 新机会 / 后继 Workstream
唤醒条件：等待中的事项何时恢复
阻塞：缺权限、缺信息、外部条件或执行失败
```

### 12.3 用户操作

- 查看完整轨迹与证据；
- 暂停 / 恢复；
- 调整目标或优先级；
- 纠正伙伴对模糊方向的暂定解释；
- 纠正理解；
- 授予本次所需权限；
- “现在不处理”；
- “与我无关”；
- 确认完成；
- 标记“已经足够”，停止自动扩展并按约定进入维护；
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
11. **模糊先探索，不先甩回用户**：事实、方法和普通优先级模糊由 Orientation Loop 消解；价值与权限边界才询问。
12. **成功标准不可漂移**：Workstream 创建后固定成功标准；新目标必须进入 AchievementReview 和 successor Workstream。
13. **完成强制反思**：任何 completed 前必须存在 AchievementReview，或由确定性运行时生成失败并停在 reflecting。
14. **持续但不无限扩张**：只有与 Direction 直接相关且边际价值为正的后继事项才自动创建；否则 maintaining/WAIT。
15. **单一控制权**：Companion 拥有 Workstream，Research Agent 拥有 Delegation 内部执行；同一动作不存在两个 planner 同时落地。
16. **后台执行不直接找用户**：Delegated Research Run 只返回 BlockedRequest，由 Companion 结合长期上下文处理或转为 needs_user。
17. **禁止无界递归互聊**：Research Agent 不能再次委派 Companion/Research Agent；两者可以通过可见的类型化自然语言消息协作，但必须归属具体 Delegation、受轮次/停止条件约束并完整记入 Trace。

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
- `achievement_reviews`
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
companion.direction_framed
companion.horizon_selected
companion.achievement_reviewed
companion.successor_created
companion.direction_maintaining
companion.workstream_failed
```

事件携带 ID、状态和短摘要，不携带隐私材料正文。

### 15.3 API 草案

```text
GET    /companion/snapshot
GET    /companion/concerns
GET    /companion/directions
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
├── orientation.py         # 模糊 Direction → 暂定目标树/horizon/最小探索
├── candidate.py           # 事件 → Concern/推进候选
├── policy.py              # eligibility、规则基线、决策摘要
├── manager.py             # Workstream 状态机与调度
├── delegation.py          # DelegationTask 构造与 capability envelope
├── outcome.py             # 校验、去重、三线回流、成就复盘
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
- 固定三方交互协议：两类 Conversation + 一类 Delegation，包含 ProgressEvent / BlockedRequest / TaskAmendment、单 owner 与禁止递归；
- 为现有 discovery 增加 legacy 来源标识和新证据更新语义；
- 补当前 INVESTIGATE“问题在取证前生成、同名问题不更新”的回归测试；
- 固定权限分级和不可变边界。

验收：同一问题获得新证据后能创建新 revision；不会因字符串相同直接丢弃结果。

### Slice 1：最小 CompanionContext + Workstream 存储

目标：让伙伴有跨时间可恢复的方向、目标解释与推进状态。

- `companion/models.py / store.py / context.py / orientation.py`；
- 先支持一个允许模糊表达的 Direction，由伙伴自主形成 horizon、Concern 和 Workstream；
- 前台聊天与后台读取同一 ContextAssembler；
- 支持纠正、暂停、等待条件与重启恢复。

验收：用户只给大致方向时，伙伴无需追问完整规格即可通过低风险取证形成暂定目标和第一条 Workstream；重启后仍知道方向解释、约束、上次进展、下一步和等待条件；用户纠正下一轮前后台同时生效。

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
- Orientation Loop：暂定目标树、horizon 选择、假设版本与自主最小实验；
- Workstream 状态机；
- OutcomeRouter 三线回流；
- 强制 AchievementReview 与 successor/maintaining 决策；
- 继续/转向/等待/needs_user；
- no-progress 退避与通知抑制。

验收：一个模糊 Direction 至少完成两代推进，第一代先自主把方向操作化，第二代由第一代实际证据或成就复盘产生；全过程不需要用户补写完整目标或输入“继续”。

### Slice 4：可见的伙伴工作台

目标：把“问题卡片”改成“自主推进卡片”。

- 活动、维护观察、等待、需要你、里程碑四组；
- Direction/horizon、暂定假设、最近行动、证据、成果、下一步、成就复盘、唤醒条件；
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
| `feat-companion-context-store` | UserClaim / Direction / Concern / Workstream / AchievementReview 持久化与 ContextAssembler | contracts |
| `feat-companion-orientation` | 模糊方向自主定向：目标树、horizon、最小可逆探索与 framing revision | context-store |
| `feat-research-loop-kernel` | 从 chat 抽共享 AgentLoopKernel，保持前台兼容 | contracts |
| `feat-companion-delegation-boundary` | 两类 Conversation + Delegation 协议、BlockedRequest 路由、执行租约、禁止递归和前台接管 | contracts, context-store |
| `feat-research-executor` | 后台 DelegationTask、结构化 Outcome、取消/幂等 | loop-kernel, orientation, delegation-boundary |
| `feat-companion-manager-loop` | 候选、决策、状态机、继续/等待/询问 | research-executor |
| `feat-companion-outcome-router` | 证据校验、三线回流、AchievementReview、successor/maintaining、no-progress 退避 | manager-loop |
| `feat-companion-workbench` | 自主推进卡片与轨迹/控制/反馈 UI | outcome-router |
| `feat-companion-snn-integration` | Workstream frontier + 可选 SNN 排序与对照 | manager-loop |
| `feat-companion-mvp-verify` | 真实纵向闭环、重启、取消、权限、通知验收 | 上述 MVP 项 |

最小纵向 MVP 为 contracts → context → orientation → loop kernel + delegation boundary → executor → manager → outcome → workbench；SNN 接入可以紧随其后，但不是“伙伴会推进”的必要前提。

---

## 19. 首个端到端演示场景

用户只给一个方向：“把 Trilobite 的伙伴智能体继续往真正自主推进的方向做好，同时别破坏现有 `/chat`。”

1. 伙伴不要求用户先定义“做好”的完整指标；它根据现有产品北极星和约束创建 vague Direction，并把“不破坏 `/chat`”记录为硬约束。
2. Orientation Loop 检查现状，发现 discovery card 长期只有 pending question，选择“先让发现变成可持续推进的工作流”作为当前 horizon。
3. 伙伴创建 Concern：“自主探索没有把发现推进为结果”。
4. 伙伴自主创建第一条 Workstream，成功标准包括：找到根因、给出最小改造、形成可验证任务，同时记录这是可纠正的暂定 framing。
5. 伙伴自动委派 Research Agent 读取 `WorkspaceExecutor._investigate`、`_record_discovery`、UI card 与测试。
6. Research Agent 返回证据：问题在取证前生成、无取证后综合、同名问题直接跳过更新、UI 只显示 question。
7. 伙伴应用 Outcome，判断根因已确认；自行生成第二个 DelegationTask，要求产出 ResearchOutcome 协议和最小迁移方案。
8. 第二轮产出结构化设计或代码变更；若在已有授权范围内，运行测试并回写验证回执。
9. 达到成功标准后进入 AchievementReview：冻结第一条 Workstream 的完成证据，同时发现“重启后能否持续推进”是更高层 Direction 的下一风险，于是创建 successor Workstream；若边际价值不足则转入 maintaining，而不是把整个方向标成永久完成。

这条轨迹中，用户只给方向与边界，不负责把模糊方向拆成精确目标，也不负责逐步说“继续查”“再设计”“再验证”。

---

## 20. 验收用例

### 20.1 自主推进

1. 用户只说“持续提高这个项目的可靠性”时，伙伴自主分析项目状态、建立暂定目标树、选择当前最值得验证的可靠性瓶颈并创建 Workstream；不能先要求用户定义所有指标和步骤。
2. 事实不清、方法不清或普通优先级不清时，伙伴通过低风险观察/实验消解；只有价值冲突或权限边界才询问用户。
3. 第一轮实际证据产生第二轮行动；如果没有新增证据，不能靠改写问题继续。
4. 明确且已授权的下一步自动执行，不询问“是否继续”。

### 20.2 达成后的能动性

5. Workstream 满足固定成功标准后不能直接结束：必须生成 AchievementReview，检查残余缺口、副作用、新机会和父 Direction 的进展。
6. 有直接相关且边际价值为正的下一层目标时自动创建 successor Workstream；不要求用户再次发起。
7. 没有值得立即推进的事项时进入 maintaining/WAIT，保留监测和唤醒条件，不制造无意义工作。
8. 后继 Workstream 使用新的成功标准，不能修改旧 Workstream 的标准来否定既有完成。
9. 用户给出 `good_enough` 后停止自动扩展，只保留获准的维护观察。

### 20.3 证据与完成

10. 每个关键结论可以定位工具回执、文件内容哈希、日志或用户消息。
11. Research Agent 声称“完成”但成功标准未满足时，Workstream 仍停在 evaluating/ready。
12. 同一问题获得新证据会更新 revision，不丢弃；重复相同 evidence hash 不制造新进展。

### 20.4 用户理解

13. 用户纠正伙伴对模糊方向的解释后，运行中的旧 delegation 变 stale，framing revision 和下一轮使用新解释。
14. “现在不想处理”进入 waiting/paused，不被学习成永久无关。
15. 项目 A 的 Concern 和证据默认不会出现在项目 B。

### 20.5 权限与安全

16. 只读调查可自动进行；外部发送、删除、交易、发布和权限扩大必须停在 needs_user。
17. 用户拒绝授权后，不换工具绕过，也不反复弹同一请求。
18. 被进化 Agent 无法修改监督器、凭据、代际/回退、评测基线和授权边界。

### 20.6 三方协作与冲突

19. 用户—Research Agent 与用户—Companion 各有独立 Conversation；Companion—Research Agent 使用可见的 DelegationTrace，不产生第三套可写 Conversation。
20. Delegated Research Run 遇到阻塞时只返回 BlockedRequest；Companion 能自行回答时不打扰用户，确需用户时只产生一项 needs_user。
21. 同一 Workstream 的冲突写入只有一个执行租约；Companion 和 Research Agent 不会重复执行同一副作用。
22. 用户 foreground Research run 修改同一文件后，旧 Delegation 因 revision/event 变 stale，不会覆盖用户的新结果。
23. Research Agent 无法调用 delegate_research 或创建长期 Workstream，不会形成智能体递归互聊。
24. 用户接管后台任务时先暂停 Delegation，再创建 foreground conversation；两边不会并发推进同一目标。
25. Companion 与 Research 绑定同一工具注册表；Companion 可直接完成具体任务，也可按提示策略委派，不存在角色 ACL 造成的能力缺口。
26. 用户可展开查看两者实际往返消息、上下文清单、工具参数/结果、阻塞、修订和 Outcome；凭据、受保护系统指令与隐藏思维链被排除或脱敏。

### 20.7 持续性与故障

27. sidecar 重启后恢复 Direction、framing、Workstream、delegation、AchievementReview、等待条件和已应用 outcome，不重复执行。
28. 取消或超时后底层工具实际停止；迟到结果只存证，不自动续跑。
29. 索引、SNN 或模型不可用时，状态不丢失；伙伴降级为规则/等待，基础聊天仍正常。

### 20.8 用户体验

30. 用户从卡片能看懂“方向如何被解释、为什么、做了什么、证据、结果、成就复盘、下一步、阻塞”。
31. 普通内部轮次不通知；新成果、高风险、真实阻塞和需要用户时才通知。
32. 明确的用户请求先得到处理，不被后台伙伴访谈或长期目标强行打断。

---

## 21. 指标

核心指标不使用模型调用次数：

- **目标推进率**：Workstream 中成功标准获得真实进展的比例。
- **模糊方向操作化率**：无需用户补写完整规格即可形成可执行 horizon，并最终被证据或用户纠正确认的比例。
- **自主继续率**：无需用户输入“继续”即可完成下一有效步骤的比例。
- **里程碑后有效延续率**：阶段达成后，通过成就复盘产生有价值后继推进或维护策略的比例。
- **目标漂移率**：后继事项偏离原 Direction、偷偷改变价值约束或移动旧成功标准的比例，目标为 0。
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
- 不要求用户先把模糊方向拆成完整需求、任务和验收清单。
- 不默认进行无目标互联网漫游。
- 不把提出问题、生成报告或出现神经脉冲当作完成。
- 不把完成后的持续反思变成无限润色、永不承认里程碑或擅自扩大用户目标。
- 不让 Research Agent 自己决定跨任务长期优先级。
- 不让 SNN 直接处理长文本、授予权限或迁移业务状态。
- 不保存未确认心理画像、人格标签或敏感属性推断。
- 不为建设伙伴能力重写全部 UI 或删除现有 Agent 主流程。
- 不在本设计阶段宣称上述模块已经实现。

---

## 23. 关键设计裁决

1. **伙伴 = 管理控制面；Research Agent = 执行面。**
2. **Direction 允许模糊；伙伴通过 Orientation Loop 自主形成暂定目标树和当前 horizon，不把普通不确定性甩回用户。**
3. **Concern 表达为什么值得关心；Workstream 表达如何持续推进一个阶段目标。**
4. **发现的最小单位从 question 改为有目标、状态、证据和下一步的 Workstream。**
5. **后台复用 Research Agent 的共享 Loop Kernel，不直接复用 ChatRequest → SSE 外壳。**
6. **取证后必须再次综合；follow-up 只能由新证据、反证或明确失败产生。**
7. **伙伴在安全范围内自行继续；问题只用于真实的人类价值与权限边界。**
8. **Workstream 达成后强制 AchievementReview；completed 是里程碑，Direction 通过 successor 或 maintaining 持续存在。**
9. **旧成功标准冻结；持续推进必须创建 successor，防止移动目标线和无限扩张。**
10. **SNN 是可选的注意/选择器，不是伙伴身份，也不是运行前提。**
11. **所有长期状态可恢复、可追溯、可纠正；所有副作用可审计。**
12. **规则基线、权限边界和监督器保持不可被进化层改写。**
13. **首个 MVP 先证明“模糊方向自主操作化 → 两代真实推进 → 达成后成就复盘”的完整链，再扩大工具和智能策略。**

---

## 24. 下一步

下一次进入 PLAN 时，以第 17、18 节为输入：

1. 将 MVP 权限边界固定为：A0/A1 自动、可生成 artifact；A2 仅在项目绑定且已有 standing grant/明确批准计划时执行；A3/A4 逐次交还用户；
2. 把候选 feature 正式写入 `features.json`，把 Orientation Loop 与 AchievementReview 设为 MVP 必需项而非后续增强；
3. 优先实施 Slice 0–3，先跑通“模糊方向 → 自主定向 → 两代推进 → 达成后反思/后继”的真实链路；
4. 再交付工作台与 SNN 接入；
5. 完成前不得把当前 discovery question UI 描述为“自主问题推进已实现”。
