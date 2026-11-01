# DeepSeek Super-agent 原型参考调查

2026-11-01 DESIGN / 调查。状态：公开资料核实与 proposed 借鉴方向；未授权迁移、安装、实施新功能或切换Sprint，不改真实目标和features。

## 已核实的外部事实

- DeepSeek官方GitHub组织下有公开仓库 `deepseek-ai/dsh-superagent-prototype`，LICENSE为MIT，版权主体DeepSeek Harness Team。
- README将其定义为基于DeepSeek Harness的单GitHub仓库主动编码智能体bundle，可接GitHub及可选飞书。明确为研究参考原型，不是正式DeepSeek产品，不保证生产可用。
- 公开代码经过发布适配，与内部实现及《Exploring Super-agent Design》文章所述不完全相同；部分设计尚未实现。不能以二手报道的文章设想证明仓库已有全部能力。
- 通用底座为另一个公开项目DeepSeek Harness；Super-agent是其上的具体编排/工作流原型，二者不混称。

## 从仓库文档可借鉴的机制

1. Source/Trigger → 独立Eval → Ticket/Mandate → Assignment/Executor。事件先经确定性gate与模型assessment，再决定是否接新工作，避免每次轮询都进入完整业务执行。
2. 工作身份Ticket与执行实例Assignment独立；一个任务可跨多次执行和恢复，不能把某次会话终态当成任务成功。
3. 订阅Thread可把后续消息直接送给负责的执行会话；上下文关联不自动赋予授权，显式任务归属优先于语义相似。协调会话不必反复转述完整执行历史。
4. Engine在事务中变更领域状态并登记effect；Outbox登记消息回执及待发送effect，提交后执行外部动作。可参考恢复/重试/幂等边界，但不宣称网络外部动作因此实现绝对exactly-once。
5. 提示词按共享规则、角色、团队约定、交接、环境/权限等分段组装；保存覆盖所基于的默认版本，升级后提示差异。提示词修改不能替代程序的授权和工具检查。
6. 关注用户注意力：健康进度留在任务内，结果、真实阻塞和需要决定时才通知。与现有抑制重复等待公告方向相符。

## 与 Trilobite 的关系（判断 / proposed）

刚实施的独立复审与交接和其评估/执行分离具有相近目标，但不能说架构相同。其主会话按文档只做路由、不做技术决定；Trilobite用户已要求B承担产品/项目经理与技术决策并保留完整工具，不能据此擅自剥离B职责。

建议先对照事件路由/订阅、task与run的恢复不变量、持久回执/Outbox，以及提示词版本组装，复用现有目标/阶段/消息/任务存储；不照搬单仓库产品域或整体替换Tauri/Python架构。独立Host监督仍是本项目待验/待实现事项，不能根据文章转述推定该原型已提供可复用的外部Watchdog。

本轮只阅读官方README、LICENSE和领域/执行/提示词/架构文档，未克隆运行、逐函数审查或做性能实测；不引用二手宣传中的加速比例。

## 官方来源

- https://github.com/deepseek-ai/dsh-superagent-prototype
- https://github.com/deepseek-ai/dsh-superagent-prototype/blob/main/LICENSE
- https://github.com/deepseek-ai/deepseek-harness
- https://github.com/deepseek-ai/dsh-superagent-prototype/blob/main/docs/001-domain.md
- https://github.com/deepseek-ai/dsh-superagent-prototype/blob/main/docs/003-execution.md
- https://github.com/deepseek-ai/dsh-superagent-prototype/blob/main/docs/004-prompts.md
- https://github.com/deepseek-ai/dsh-superagent-prototype/blob/main/docs/007-architecture.md
