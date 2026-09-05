# 版本化自我进化

## 1. 立场

Trilobite 采用相对激进的实验策略：不要求每次修改都由用户逐项批准，允许 Agent 自动提出、实现和试验变体。控制重点不是阻止变化，而是让变化可比较、可观测、可回退。

但“有 Git 就足够”只对代码和配置成立。Git 无法撤回已发送消息、已删除外部数据、交易或其他不可逆副作用。因此需要一个很小的监督边界，而不是大量审批流程。

## 2. 两个运行体

```text
Supervisor（不可自改）
- 启动与健康检查
- 凭据边界
- generation 指针
- Git 工作树管理
- 固定评测集与晋升规则
- 自动回退

Organism（可进化）
- system prompt
- skills
- tool implementation
- tool routing
- memory policy
- planning / autonomy policy
- Agent orchestration code
```

被评测者不能同时改试卷、裁判和回退按钮。

## 3. 一次进化的生命周期

1. **Observe**：从真实失败、低效率、能力缺口或长期指标下降中形成问题。
2. **Hypothesize**：说明为什么某项改变可能改善哪一个指标。
3. **Fork**：从当前稳定代际创建隔离工作树。
4. **Mutate**：修改一个尽量小、可归因的基因集合。
5. **Evaluate**：运行 smoke、固定回归集和针对该假设的专项评测。
6. **Compare**：与父代比较质量、成本、延迟和失败模式。
7. **Promote**：通过最低健康线且目标指标有净提升时移动 generation 指针。
8. **Monitor**：真实运行出现关键回归时自动切回父代。
9. **Learn**：保存成功与失败经验；失败变体不删除证据。

## 4. Generation Manifest

每个变体必须包含：

```yaml
generation_id: g0007
parent: g0006
hypothesis: 减少重复网页搜索能降低成本且不损失证据覆盖
mutable_surfaces:
  - sidecar/inknote_agent/tools/search.py
  - sidecar/inknote_agent/agents/research_agent.py
evaluation:
  baseline: evals/core-v1
  targeted: evals/search-dedup-v1
result:
  status: candidate
rollback_to: g0006
```

Generation 0 仍使用过渡包名 `inknote_agent`，这不代表产品边界；命名迁移要在主流程稳定后单独进行。

## 5. 晋升规则

初期只保留最低限度的硬门槛：

- 应用和 sidecar 能启动。
- 核心聊天 smoke test 通过。
- 不能降低关键安全不变量。
- 目标专项评测优于或等于父代。
- 不出现明显成本爆炸或无限循环。

其余差异由综合分数决定。允许探索性代际在影子模式运行，不要求所有指标都单调上升。

## 6. 自动回退

Supervisor 维护当前稳定代际和上一个健康代际。出现以下任一条件时自动回退：

- 连续启动失败。
- 核心健康检查失败。
- 同一任务出现循环或资源预算失控。
- 固定关键评测严重回归。
- 变体无法恢复自身工作状态。

回退只切换代码/策略代际；任务状态和事件日志独立持久化，避免代码回退时丢失“为什么失败”。

## 7. 自动开发新工具

能力缺口不直接等于“立即写工具”。系统先判断：

1. 现有工具是否只是没有被正确路由。
2. 能否通过技能或组合现有工具解决。
3. 缺口是否重复出现。
4. 新工具是否有稳定输入输出契约和可构造测试。
5. 依赖体积、权限和长期维护成本是否合理。

满足条件后，Agent 在隔离代际中生成工具、契约测试、注册表变更和文档，再进入同一评测/晋升流程。
