# 伙伴型智能体与 INVESTIGATE 的职责边界

- 日期：2026-09-14
- 状态：Superseded as current design / 已于 2026-09-19 合并进统一设计
- 关联：`2026-09-14-user-companion-context.md`、`2026-09-13-directed-research-loop.md`
- 本次范围：设计评审；未改运行代码、Sprint 或 features.json

> 当前基线：`docs/design/2026-09-19-companion-agent-executable-design.md`。本文保留职责边界裁决的历史依据。

## 判断

用户提出的方向适合成为伙伴能力的核心纵向用例：SNN/OrganismCore 决定何时关注哪个候选，INVESTIGATE 唤醒基于 `research_agent` 执行内核改造的伙伴研究器，使其结合用户确定的目标、实际处境和可追溯记忆，完成实际取证、判断、局部决策与可逆推进，再将结果回流候选池。

但伙伴能力不能只是一段 INVESTIGATE 提示词。用户理解必须是跨 `/chat` 与后台探索共享、可纠正、带版本和证据来源的长期上下文；INVESTIGATE 是伙伴的一种主动认知动作，不是伙伴全部身份。

## 建议分层

1. `CompanionContext`：持久化用户目标、约束、偏好、当前 Concern、最近决定及来源；聊天与自主调查共用。
2. `OrganismCore/SNN`：根据新奇、未解决张力、学习进展和用户目标相关度选择 frontier/action/WAIT；不直接理解长文本。
3. `CompanionInvestigator`：从 `research_agent` 抽取工具执行循环，以后台任务契约运行；在一次 INVESTIGATE 内搜索、读取、比较、综合证据，必要时执行已授权、低风险、可逆的内部动作。
4. `Outcome/Frontier`：保存已确认进展、被反驳假设、未决问题和候选下一步；由 SNN 再决定继续、转向或等待。
5. `Attention Inbox`：遇到价值取舍、缺少关键信息或需要新权限时请求用户决定，不伪装成已经理解用户偏好。

## 不应只改提示词的原因

- 当前 `research_agent` 是 ChatRequest → SSE 的交互入口，系统提示明确为交互对话模式。
- 当前记忆召回依赖最后一条用户文本，后台 INVESTIGATE 没有等价输入；仅改角色描述会导致召回错位或无上下文。
- 当前聊天工具集包含计划、动态工具包和可能有副作用的能力，不能整体继承给后台探索。
- 自由文本报告无法可靠驱动问题状态、证据去重和 SNN 学习归因。

因此应抽取共享 `AgentLoopKernel/ResearchExecutor`，分别由 chat 与 companion-investigate 入口传入不同 prompt、上下文、工具策略和结构化输出契约。

## INVESTIGATE 输入/输出建议

输入 `CompanionInvestigation` 至少包含：goal/concern/topic 及版本、frontier、当前处境摘要、适用用户记忆及来源、已有证据、未决问题、允许的能力和本轮需要推进的结果。

输出 `CompanionOutcome` 至少包含：本轮取得的事实与证据、推断及置信、被否定内容、对用户目标的实际推进、完成的可逆动作及 receipt、仍需研究的线索、需要用户决定的事项、停止原因。

提示词的核心不是“表现得像朋友”，而是：服务用户明确目标；结合真实处境降低用户负担；区分事实/推断/未知；能推进就推进；价值取舍和越权动作交还用户；不把自己的报告当作新证据或奖励。

## 建议调整主设计的重点

- 保留 UserContext、Concern、证据来源、纠正反馈和作用域设计。
- 将当前以 `/chat` 为中心的 DialogueDecision 降为伙伴的交互出口之一。
- 将 ResearchExecutor/用户目标引导探索从实施顺序 E 前移，做成第一条可见纵向闭环。
- 首版不必先完成完整历史记忆平台；可先用用户显式设定的一个 Goal/Concern 和已有可靠记忆验证闭环，但接口必须支持后续证据化记忆。
- 聊天仍共享同一 CompanionContext，保证前台说过的目标能被后台使用，后台发现也能在下次对话自然延续。

## 首版验收轨迹

用户设定一个目标方向并提供真实约束；环境出现相关候选；SNN 选择 INVESTIGATE；伙伴研究器基于目标和记忆实际取证并形成局部结论或完成低风险内部推进；结果产生有来源的新问题；下一轮 SNN 可继续、转向或 WAIT；需要用户价值判断时进入 Attention Inbox。全链路展示“为什么与用户有关、做了什么、获得什么证据、为什么继续/停止”。

这能验证“目标导向的主动陪伴与推进”，不能单凭一条轨迹证明意识、人格或 SNN 的统计优越性。
