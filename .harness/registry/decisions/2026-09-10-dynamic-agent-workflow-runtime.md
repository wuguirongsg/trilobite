# ADR：动态工作流采用声明式规格、持久化运行时与 LangGraph 混合架构

- 日期：2026-09-10
- 状态：Proposed
- 关联能力：Plan Mode、自主调度、工具注册表、异步任务、AppAction、项目变更提案
- 交互设计：`docs/design/2026-09-10-dynamic-workflow-experience.md`

## 背景

用户希望智能体能根据自然语言目标动态生成可重复运行的工作流。工作流中的步骤不只由智能体推理，还可能调用注册工具、外部 API、受限代码，或暂停等待人工输入、审核和批准；工作流可由用户手动、定时器或受控事件触发，并能跨应用重启继续。

典型场景包括 AI 短剧生产、电商维护、研究与工程任务。它们共享的核心不是某个领域 Prompt，而是一个持久化、可审计、支持人机协作的通用流程运行时。

现有 Plan Mode 已提供可复用基础：LLM 生成线性步骤、SQLite 持久化计划/步骤/产物/事件、LangGraph Agent↔Tools 循环、工具授权和任务完成复盘。但当前模型仍是最多 8 个线性文本步骤；LangGraph 状态只有消息历史，图在单次执行时编译且没有持久化 checkpointer。它不能可靠表达长时间等待、人工任务、外部异步 Job、条件分支、并行汇合、跨重启恢复和版本固定。

## 决策

### 1. 将“工作流”与“智能体”分层

- 工作流负责状态、顺序、分支、等待、重试、预算、恢复和审计；
- 智能体是工作流中的一种节点，用于处理不能由确定性程序预先写死的认知任务；
- 工具、API、代码和人工任务是与智能体节点并列的一等节点，不伪装成聊天消息或 Prompt 步骤。

### 2. 智能体生成声明式 WorkflowSpec，不生成并执行 Python/LangGraph 源码

LLM 通过结构化输出生成受版本控制的 `WorkflowSpec`。规格必须先经过 schema、能力、连通性、权限、预算和终止性校验，再由运行时编译执行。

核心对象：

- `WorkflowDefinition`：稳定标识、名称、输入/输出 schema、触发器、策略和当前版本；
- `WorkflowVersion`：不可变的 WorkflowSpec、生成来源、能力依赖、创建时间和校验结果；
- `WorkflowRun`：固定绑定一个 definition version，记录状态、预算、当前节点和触发来源；
- `NodeRun`：attempt、输入输出、状态、外部 job id、幂等键、错误与时间；
- `HumanTask`：指派对象、表单 schema、允许决定、截止时间和决定记录；
- `WorkflowEvent`：append-only 审计事件和恢复依据；
- `ArtifactRef`：工作流数据只保存引用，较大文件仍由工作区/素材层管理。

#### 2.1 定义格式与持久化策略

Workflow 的语义权威是由 Python Pydantic 模型表达的规范化 `WorkflowSpec`，不是可执行 Python 对象、lambda、闭包或临时 LangGraph 实例。

- Agent 和 API 使用 JSON 结构化输出生成 `WorkflowSpec`；
- 面向用户的文本 DSL 首选 YAML，可由规范化 JSON 无损渲染，用于预览、编辑、导入、导出、测试和 Git 评审；
- 发布后的 `WorkflowVersion` 在 `trilobite.db` 同时保存原始 `source_text`、规范化 `spec_json`、`source_format`、schema/runtime version、content hash、校验结果和能力依赖；
- Run 只引用不可变的 `workflow_version_id`，不在运行时重新读取可能已变化的脚本；
- 工作流运行状态必须以数据库表持久化：`workflow_runs`、`node_runs`、`workflow_events`、`human_tasks`、`workflow_triggers` 和外部 job correlation；
- 大型产物保存为工作区/素材文件，数据库只保存 `ArtifactRef`；密钥永远只保存 credential reference；
- 默认 app-managed 工作流以数据库中的不可变版本为权威；可选 repo-managed 模式允许 `.workflow.yaml` 作为开发源文件，但每次变更必须导入成新的数据库版本后才能运行，避免文件和数据库双向同步形成两个权威来源。

因此不保存、反序列化或 `eval` 一份可执行 `.py` 工作流脚本。Python 只实现固定的解析器、校验器、编译器和节点执行器，运行时根据数据库中的规范化 IR 构建 LangGraph。

首批节点类型：

- `agent.task`：目标、上下文、允许工具、结构化输出 schema；
- `tool.call`：调用注册表中的稳定 capability id；
- `api.job`：提交外部异步任务，并通过 webhook 或轮询恢复；
- `code.run`：运行注册过的受限程序/技能；原始任意代码默认需要更高权限；
- `human.input` / `human.review` / `human.approval`：持久化等待用户或协作者；
- `condition`、`foreach`、`join`、`transform`：控制流与数据映射；
- `wait.timer` / `wait.event`：等待时间或受控外部事件；
- `subworkflow`：复用已发布的工作流版本。

边必须显式声明条件、数据映射和失败出口。所有循环必须有最大次数、截止时间或预算停止条件。

### 3. 使用 LangChain + LangGraph，但不把 LangGraph checkpoint 当成产品唯一权威

- 继续使用 LangChain 的 `get_llm()`、结构化输出和工具绑定作为模型/工具适配层；
- 使用 LangGraph 执行 Sidecar 内的认知节点、条件路由、循环、并行 worker 和 human interrupt；
- 为运行图配置持久化 checkpointer 和稳定 `thread_id=workflow_run_id`，支持中断、恢复和节点级容错；
- `WorkflowVersion`、`WorkflowRun`、`NodeRun`、HumanTask、预算和审计仍持久化到全局 `trilobite.db`，由 Trilobite 自己控制版本与迁移；
- LangGraph checkpoint 是运行恢复投影，不代替产品领域状态。恢复前必须核对绑定的 workflow version 和 runtime version，不能让升级后的图静默改变已开始的 Run。

### 4. 运行时采用事件驱动状态机

建议状态：

`draft → validating → ready → queued → running → waiting_human | waiting_external | waiting_timer → running → completed | failed | cancelled`

执行节点采用 lease、heartbeat、attempt 和 idempotency key。Sidecar 崩溃或桌面应用重启后，Scheduler 只认领过期 lease，不重复执行已经成功且有外部副作用的节点。

外部长任务采用“提交”和“收割”分离：提交节点保存 provider job id 后进入 `waiting_external`；webhook、轮询或定时唤醒产生事件，Scheduler 再恢复对应 Run。不得在一个 SSE/HTTP 请求中长时间阻塞等待。

### 5. 人工参与采用持久化 HumanTask，不依赖当前聊天连接

人工节点创建 Attention Inbox 项并暂停 Run。用户可以批准、拒绝、编辑参数或补充结构化输入；决定连同 actor、时间、原因和修订内容进入审计日志，再通过 resume event 恢复。

已有 `auth_required` 可继续服务单次在线工具授权，但跨小时/天的工作流审核应迁移到 HumanTask/AppAction Proposal 机制。

### 6. 触发器与自主目标解耦

首批触发器：

- `manual`：用户手动运行；
- `schedule`：一次性或周期调度；
- `event`：工作区、工具结果或已注册业务连接器事件；
- `autonomy`：自主引擎提出启动建议，仍受工作流策略、预算和权限约束。

自主引擎负责“为什么现在值得启动”；Workflow Runtime 负责“如何可靠地执行”。二者共享事件总线，但不合并为一个无限 Agent 循环。

### 7. Supervisor 保持最终权限边界

- LLM 只能引用能力目录中已经注册、带版本和输入输出 schema 的 capability；
- 工具/API/代码节点沿用 L0–L3 风险策略、Host receipt、预算与审计；
- 外部发布、删除、付款、交易、群发等不可逆动作必须显式授权，Git 回退不能视为补偿；
- 运行中若要重规划，只能生成 WorkflowSpec Patch，重新校验并记录版本/变更；已完成的外部副作用不能被重新执行；
- 密钥、监督器、评测基线、回退实现和审计记录继续属于不可修改边界。

## 与现有模块的关系

- AgentDSL 中 `DSL script → WorkflowSpec/StepSpec → Validator → WorkflowExecutor` 的分层可以迁移；其 agent/execute/tool/skill/MCP 与顺序/并行/条件/循环语义也可作为首版 WorkflowSpec 参考；
- 不直接迁移 Groovy Closure：AgentDSL 当前将 WorkflowSpec 注册在进程内 map，并同步执行；闭包、内存上下文和脚本热加载不能承担 Trilobite 的跨重启等待、版本固定和外部副作用幂等；
- 新增旁路 `sidecar/inknote_agent/workflows/`，不直接把现有 `plans/` 一次性改造成通用引擎；
- Plan 可先作为 `agent.task` 线性工作流的兼容投影，后续逐步迁移；
- 复用工具注册表和按需工具包，但增加稳定 capability id、版本、风险和 schema 元数据；
- 复用 Autonomy Scheduler 的唤醒思路，Workflow Scheduler 使用独立队列和 Run 状态；
- 复用 AppAction Receipt 与项目变更 Proposal 处理人工确认和 Host 侧副作用；
- 复用 `async_exec` 的 job 交互形式，但外部 Job 状态必须从进程内内存升级为数据库持久化；
- Workflow 完成、失败或被人工拒绝后生成 OutcomeEvent，供注意力与后续进化分析使用。

## 分阶段建议

1. **Workflow IR**：schema、validator、版本、Run/NodeRun/Event 表；仅支持 manual、agent/tool/condition 和顺序执行。
2. **持久化恢复**：LangGraph checkpointer、lease/idempotency、重启恢复、取消和预算。
3. **人机协作与长任务**：HumanTask、Attention Inbox、api.job、timer/event trigger。
4. **动态控制流**：foreach/join、并行 worker、subworkflow、受控 replan patch。
5. **领域模板**：先用 AI 短剧做高成本异步样板，再验证电商维护等外部副作用更强的工作流。

## MVP 验收边界

- Agent 能从自然语言生成合法 WorkflowSpec，非法能力、孤立节点、无限循环和越权节点会被拒绝；
- 同一 WorkflowVersion 可手动运行多次，每个 Run 固定版本并有完整事件轨迹；
- Run 能在人工节点暂停，关闭并重启应用后仍可批准/拒绝并继续；
- 外部异步任务不会因重启或重复唤醒被重复提交；
- 用户可暂停、取消、查看当前节点、预算、等待原因和每次工具/人工决定；
- 失败节点可在策略范围内重试或从已完成 checkpoint 继续，且不重复不可逆副作用。

## 结果

该架构把动态创造力限制在可校验的流程定义层，把可靠性和权限放在不可由模型绕过的运行时与 Supervisor 中。短剧、电商维护等业务成为 WorkflowSpec、能力插件和 UI 模板，而不是各自复制一套 Agent 循环。
