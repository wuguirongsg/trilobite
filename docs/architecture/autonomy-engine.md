# 自主探索引擎

## 1. 总体模型

自主探索不是一个永远运行的 prompt，而是三个不同时间尺度的闭环：

```text
毫秒～秒：Reflex Loop
事件归一化 → 驱动更新 → 阈值/冷却/习惯化 → 是否唤醒

秒～分钟：Cognitive Loop
形成目标 → 选择观察 → 调用工具 → 更新假设 → 产出或暂停

小时～天：Evolution Loop
聚合失败 → 诊断能力缺口 → 生成变体 → 隔离评测 → 晋升/回退
```

低成本反射层持续在线，LLM 只在候选目标通过阈值后运行。

## 2. 统一事件

所有输入先变成 `PerceptEvent`，而不是直接塞进 LLM：

```text
PerceptEvent
- id
- source: user | filesystem | process | scheduler | web | tool | self
- kind
- observed_at
- payload_ref
- salience
- novelty
- confidence
- related_goal_ids
- dedupe_key
```

事件内容可以很大，但事件总线只携带摘要和引用。原始内容由认知层按需读取。

## 3. 持续外部输入从哪里来

持续输入由可插拔感知器产生：

- 用户消息、确认和纠错。
- Agent 工具执行结果、异常、超时和重复失败。
- 文件系统或代码仓库变更。
- 进程健康、日志、测试和性能指标。
- 明确订阅主题的网页、RSS、API 或仓库更新。
- 定时到期的未决任务和“下次检查时间”。
- 已知事实的时效到期。
- 长期目标的进展差异。

默认不允许“因为空闲所以随机搜索”。主动获取输入必须从 `ObservationIntent` 开始：

```text
ObservationIntent
- 它服务于哪个目标或驱动？
- 想减少哪一项不确定性？
- 最便宜的可信来源是什么？
- 预期信息增益是多少？
- 时间、请求和 token 预算是多少？
- 何时停止？
```

## 4. 驱动状态

Generation 0 维护六类驱动，数值范围为 0～1：

- `uncertainty`：重要问题存在未知。
- `contradiction`：观察与记忆、目标或其他来源冲突。
- `staleness`：依赖时间敏感事实且已过检查期限。
- `unfinished`：已有目标长期没有进展。
- `failure`：工具、计划或实现反复失败。
- `opportunity`：出现低成本、高潜在收益的新线索。

驱动会随时间衰减；相同事件反复出现会习惯化；已处理主题进入冷却期。这样系统既不会一次触发后永远兴奋，也不会因轮询产生无限重复目标。

## 5. 规则反射引擎

第一阶段采用可解释公式：

`activation = relevance × salience × novelty × confidence + drive_pressure - cost - risk`

只有满足以下条件才形成 `ExplorationCandidate`：

- `activation >= threshold`
- 不在主题冷却期
- 没有等价的活动目标
- 有可执行的下一观察
- 预算足够

候选再按价值排序：

`utility = expected_information_gain + goal_progress + urgency - cost - interruption`

规则参数必须记录在运行轨迹中，后续可以由 bandit 或学习模型调参，但不能让选择过程变成无法审计的黑箱。

## 6. 认知循环

认知 Agent 接收的不是“随便探索”，而是一个结构化任务：

1. 当前长期目标和候选目标。
2. 触发该候选的原始事件引用。
3. 已知事实、矛盾和缺口。
4. 可用工具与预算。
5. 明确停止条件。

每轮行动后产生 `OutcomeEvent`：

- 获得了什么新证据？
- 不确定性下降多少？
- 是否推进目标？
- 结论置信度是否改变？
- 下一次观察是什么时候？
- 是否暴露技能或工具缺口？

## 7. 主动感知策略

为了避免盲目搜索，观察选择遵循以下顺序：

1. 读取已经到达的高可信事件。
2. 查询本地运行轨迹和已有证据。
3. 请求最低成本的外部来源。
4. 仅在来源冲突或信息不足时扩大搜索。
5. 达到停止条件后结束，不为“更全面”无限扩展。

可用停止条件包括：置信度达到阈值、边际信息增益过低、预算耗尽、来源开始重复、需要用户决策或外部条件尚未发生。

## 8. 与现有聊天 Agent 的关系

Generation 0 采用旁路接入：

```text
现有 /chat ───────────────► 现有 Agent 主流程
     │                              │
     └── user_input event           └── outcome/tool/failure event
                    │
                    ▼
              Autonomy Engine
```

反射引擎可以观察现有主流程，但不会在初期改变其工具路由或自动执行任务。等事件模型、去重、预算和恢复经过真实使用验证后，再开放后台调度器。
