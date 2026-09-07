# 自主探索闭环与控制中心设计

**状态**：experimental（Iteration 1 已完成）  
**日期**：2026-09-05  
**范围**：在不阻塞现有 `/chat` 的前提下，把 Generation 0 的反射旁路逐步扩展为可感知、可解释、可暂停、可恢复的最小自主探索闭环。

## 目标

用户不需要持续向 Agent 下指令。Trilobite 能从真实事件中形成有边界的目标，执行最小观察，评价结果并跨时间继续；前台只展示有意义的状态、成果和待决事项，原始事件保留为可下钻的审计记录。

第一条验收场景使用“重复测试失败”：

1. 测试结果传感器写入真实失败事件。
2. 反射引擎累积 `failure` / `uncertainty` 驱动。
3. 候选越过阈值后形成带预算和停止条件的目标。
4. 调度器在后台恢复目标，并只读取日志、相关 diff 和运行一次目标测试。
5. 结果形成 `OutcomeEvent`，更新目标状态、驱动和下一检查时间。
6. 用户在 Runtime 右侧面板看到原因、进度、证据、成本和需要自己的决定。

## 产品原则

- **后台安静，前台可解释**：普通事件不进入聊天，只在控制中心聚合。
- **状态不是思维链**：展示事件、决策摘要、工具动作、证据和结果，不展示模型原始推理文本。
- **真实状态优先**：尚未实现的预算、调度和自动执行不得在 UI 中伪造成正在运行。
- **最小观察**：每次外部行动必须归属于结构化 `ObservationIntent`，并受预算与停止条件约束。
- **用户可打断**：目标可暂停、忽略或继续；高权限及不可逆动作仍走现有授权边界。
- **旁路迁移**：现有聊天 Agent、工具和旧产品域保持可运行，自主能力从侧路逐步接入。

## 信息架构

### 常驻状态

底部状态栏作为全局、低打扰入口，不再显示含义模糊的 `AUTONOMY: LEVEL 2`，而显示：

- `OFFLINE`：sidecar 或自主状态不可用。
- `OBSERVING`：观察模式在线，没有待处理候选。
- `CANDIDATES N`：有 N 个尚未晋升的探索候选。
- `EXPLORING N`：后续迭代中有 N 个正在执行的目标。
- `WAITING`：有目标等待时间或外部条件。
- `NEEDS ATTENTION N`：需要用户批准或选择。
- `PAUSED`：用户暂停了自主调度。

点击状态栏入口打开右侧 Agent 面板并切换到“自主”。

### Runtime 右侧面板

现有 `TRILOBITE RUNTIME` 保留为统一容器，非全页模式增加：

```text
TRILOBITE RUNTIME                  [对话] [自主]
```

“自主”包含三个逐步开放的层级：

1. **总览**：运行模式、目标/候选数量、主导驱动、预算摘要、下一唤醒。
2. **目标与活动**：需要用户决定、正在探索、等待观察、最近成果。
3. **审计详情**：用户可读时间线，以及开发者模式下的原始事件和评分数据。

Generation 0 首版只展示真实存在的 `observe_only`、六类驱动、候选和最近事件；不显示执行中、预算或下一唤醒。

### 聊天消息

只有以下信息进入聊天：

- 形成可行动的高价值结论；
- 需要用户授权或做选择；
- 发现高风险、紧急问题。

普通刺激、阈值变化和低价值候选只留在自主面板。

## 数据模型

### 已实现：`PerceptEvent`

沿用当前事件模型。事件是不可变观察，模型输出只能作为 `source=self` 的假设，不能冒充外部事实。

### 已实现：`GoalSeed`

```text
GoalSeed
- id / parent_candidate_ids
- reason / evidence_refs
- expected_value / urgency / estimated_cost
- related_long_term_goal_ids
- stop_conditions
- status: proposed | queued | active | waiting | blocked | completed | dismissed
- created_at / updated_at / next_check_at
```

### 下一步：`ObservationIntent`

```text
ObservationIntent
- question
- belief_to_update
- acceptable_sources
- expected_information_gain
- budget: time / tokens / tool_calls / network_requests
- allowed_actions
- stop_conditions
```

### 下一步：`OutcomeEvent`

```text
OutcomeEvent
- goal_id / intent_id
- evidence_refs
- uncertainty_before / uncertainty_after
- goal_progress
- result: useful | inconclusive | blocked | failed
- capability_gaps
- next_check_at
- user_attention_required
```

### 前台快照契约

`GET /autonomy/state` 是控制中心的只读聚合接口。契约按兼容方式扩展：

```text
mode / automatic_execution
drives / candidates / recent_events
goals / outcomes / attention_items       # 后续加入
budget / next_wake_at / paused            # 后续加入
```

Iteration 1 已加入 `goals`：候选越过阈值后按 dedupe key 形成或合并为结构化目标，包含证据引用、价值、紧迫度、成本、预算、停止条件与生命周期状态。用户可暂停、继续或忽略；状态与候选一起持久化并跨重启恢复。Scheduler、自动执行、预算消耗和 `next_wake_at` 仍未实现。

## 后台闭环

```text
Sensor → PerceptEvent → Rule Reflex → ExplorationCandidate
                                          ↓
                                  Agenda / GoalSeed
                                          ↓
                              ObservationIntent + Budget
                                          ↓
                                 Cognitive Agent / Tools
                                          ↓
                                      OutcomeEvent
                                          ↓
                              Memory / Drives / Next Check
```

调度器只负责廉价 tick、到期检查和有限唤醒。LLM 不常驻推理。

## 安全与噪声控制

- G1 默认只允许只读本地观察和显式白名单命令。
- 自动修改文件、网络写操作及不可逆动作不因“自主模式”获得额外权限。
- 同一 dedupe key 的活动目标必须合并；冷却和习惯化不能替代目标级去重。
- 每个目标必须有硬预算和至少一个停止条件。
- 状态损坏不得静默清空；保留损坏文件并生成健康告警。
- `seen_counts`、冷却记录、事件日志和已完成目标必须有保留/压缩策略。

## 成功标准

- 用户能从底部状态一键打开自主控制中心。
- 控制中心只展示后端真实状态，sidecar 不可用时明确显示离线。
- 一个真实测试失败场景能在无人发送聊天消息时完成“检测—成目标—有限调查—结果写回”。
- 重启后恢复同一目标，不产生重复目标或重复通知。
- 达到停止条件或预算后不再调用工具。
- 每次用户可见结论都能追溯到事件和证据。
- 核心聊天路径行为和性能不发生明显回归。

## 非目标

- Generation 1 不实现开放式互联网漫游。
- 不展示模型原始 chain-of-thought。
- 不在本轮加入 SNN、RNN 或 learned reflex。
- 不自动修改监督器、凭据、评测基线和授权边界。
- 不因控制中心建设重写现有工作区或删除旧 InkNote 模块。
