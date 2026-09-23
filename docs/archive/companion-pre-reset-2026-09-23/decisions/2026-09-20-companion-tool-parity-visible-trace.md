# ADR：伙伴工具能力与 Research 同构，智能体协作轨迹对用户可见

- 日期：2026-09-20
- 状态：Accepted as architecture baseline / 未实现、未排期
- 修订：`2026-09-20-companion-research-delegation-boundary.md` 中 Companion 工具分层与过程可见性
- 详细设计：`../../../docs/design/2026-09-19-companion-agent-executable-design.md`
- UI 设计：`../../../docs/design/2026-09-20-companion-ui-and-window-system.md`

## 背景

此前方案为避免两个 Agent 争夺控制权，倾向于把 Companion 的工具面限制为感知、工作流管理和低成本只读操作，并要求重任务必须委派。用户进一步明确：Companion 本身也是完整自主智能体，不应通过角色权限削弱其执行能力；它应与现有 Research Agent 复用同一 ReAct 核心和工具机制，只在提示层面优先委派具体重任务。同时，用户需要能够查看两个智能体之间实际交换了什么上下文、如何调用工具以及如何形成结果。

## 决策

1. Companion 与 Research Agent 复用同一个 `AgentLoopKernel`、工具注册表、schema、调用/结果配对、取消、usage 和运行账本。
2. 工具可用性由项目/数据作用域、用户 grant 和不可变系统安全边界决定，不因 `companion` 或 `research` 角色不同而裁剪。
3. Companion 可以直接搜索、分析、修改、生成产物和验证，也可以把任务委派给 Research Agent；“重任务优先委派”写入 Companion 行为提示和路由启发式，不作为硬权限。
4. Research Agent 对 Companion 是可选的异步智能体型工具，不是 Companion 执行具体任务的唯一出口。
5. 同一作用域的执行租约、revision/stale 检测、幂等与暂停/取消仍是确定性运行时约束；它们用于避免并发覆盖，不是角色权限分级。
6. Companion 与 Research 的自然语言往返使用类型化 `DelegationMessage`，并与 Task、上下文引用、工具事件、Progress、Blocked、Amendment 和 Outcome 一起持久化为只读 `DelegationTrace`。
7. 用户可以从 Workstream/Delegation 卡展开完整持久化交互：实际 Agent 消息、注入上下文清单、工具参数和脱敏结果、证据、模型/usage 与状态变化。
8. `DelegationTrace` 不进入第三套对话列表，也不能直接发送消息。用户通过伙伴对话产生 TaskAmendment，或暂停后台任务后在主工作台接管。
9. “完整可见”不包含模型供应商不返回的隐藏思维链、凭据、访问令牌和受保护监督指令；这些内容必须省略或脱敏并标明原因。

## 结果

- Companion 保持完整自主执行能力，不会因为管理角色退化为只会派单的路由器。
- 是否自行完成或委派 Research 成为模型可学习、可演化的行为策略。
- 用户既能看到伙伴综合后的简洁进展，也能按需审计两个 Agent 的实际协作过程。
- 下一次 PLAN 需要在 `feat-companion-delegation-boundary` 中加入共享工具注册表验证、actor 标记、DelegationTrace 存储和 Trace Viewer。
