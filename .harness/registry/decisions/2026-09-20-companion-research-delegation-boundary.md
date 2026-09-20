# ADR：伙伴与 Research Agent 采用经理—执行者委派边界

- 日期：2026-09-20
- 状态：Accepted as architecture baseline / 工具权限与可见性由 `2026-09-20-companion-tool-parity-visible-trace.md` 修订 / 未实现、未排期
- 详细设计：`../../../docs/design/2026-09-19-companion-agent-executable-design.md`
- UI 设计：`../../../docs/design/2026-09-20-companion-ui-and-window-system.md`

## 背景

系统同时存在用户—Research Agent、用户—Companion Agent、Companion Agent—Research Agent 三条关系。Companion 与 Research 都可以调用模型和工具；如果第三条关系也采用两个平级通用智能体自由对话、自由改写目标和自由执行的模式，会出现重复执行、递归委派、双重提问、权限漂移、完成判断冲突和并发覆盖。

## 决策

1. 用户—Research Agent 使用 `main_agent` Conversation，用户—Companion 使用独立 `companion` Conversation；两者分别保留自己的对话列表、历史和所有权。
2. Companion—Research 不建立第三套 Conversation，只通过 `DelegationTask`、类型化自然语言 `DelegationMessage`、`ProgressEvent`、`BlockedRequest`、`TaskAmendment` 与 `ResearchOutcome` 协作；完整过程进入只读 Trace。
3. Companion 是 Direction/Workstream 的唯一 owner，负责解释长期方向、拆分任务、授权装配、验收结果以及决定继续、转向、等待或询问用户。
4. Research Agent 是单个 Delegation 的唯一 executor，可以在任务边界内自主规划、调用模型和工具，但不能改写父 Direction、创建长期 Workstream、扩大授权或再次委派 Companion/Research Agent。
5. 后台 Research 遇到阻塞时先做范围内的最小取证，再返回 `BlockedRequest`；Companion 优先用长期上下文自行解决，只有用户独有事实、价值取舍或新增权限才生成一个 `needs_user`。
6. 同一冲突性作用域只允许一个活动执行租约。用户在前台修改同一项目会使后台 Delegation 变 stale；用户选择接管时必须先在安全边界暂停后台 run，再创建新的前台 Research Conversation。
7. Companion 与 Research 使用同构 ReAct 内核和工具注册表；Companion 可自行完成具体任务，也可委派 Research。优先委派是提示策略而非角色 ACL，同一作用域的并发一致性与系统统一安全边界仍由运行时保证。

## 结果

- 两个智能体都能保留独立推理与工具能力，但不会争夺同一 Workstream 的控制权。
- UI 只呈现两套用户对话；后台 Research 以委派卡、进度、阻塞、证据和 Outcome 出现在 Workstream Timeline。
- 下一次 PLAN 应先实现 `feat-companion-delegation-boundary`，再接入 ResearchExecutor 和 CompanionManager；首版必须验证阻塞路由、执行租约、stale 检测、禁止递归与前台接管。
- 本次为设计决策，不修改 `features.json`。
