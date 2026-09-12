# ADR：直觉系统分离固定反射、习惯学习与慢思考

- 日期：2026-09-12
- 状态：Proposed
- 关联能力：PerceptEvent、规则反射引擎、兴趣门控、OutcomeEvent、动作授权边界

## 背景

用户提出：大模型更像慢速“思考中心”，Trilobite 还需要一个持续在线、对感觉输入进行时序积累并触发反射动作的“直觉中心”，SNN 可能适合承担这一角色。

用户进一步澄清，目标不只是判断是否唤醒大模型，而是让 Agent 从很多次输入、动作和结果中学习：最初由大模型思考完成的行为，在稳定重复成功后，被固化为无需重新推理的自动动作。例如“准备吃饭→拿起筷子”属于学习形成的程序性习惯，而不是单纯的先天刺激反射。

现有架构已经把自主循环分成毫秒～秒级 Reflex Loop 与秒～分钟级 Cognitive Loop，并用衰减、阈值、冷却、习惯化和驱动竞争实现规则反射。原 SNN 决策认为 Generation 0 不应把 SNN 设为必要依赖，待真实时序轨迹和标签积累后再与常规模型对照。

截至 2026-09，SNN 开源生态已足以训练和验证原型：snnTorch、Norse、SpikingJelly 提供 PyTorch 风格训练，Rockpool 提供面向 SynSense 神经形态硬件的部署路径，NIR 开始提供框架间交换。但生态仍以研究、事件传感器和专用硬件为主；Intel Lava 已归档并等待下一代 SDK，不能视为稳定的新产品基础。

## 决策

### 1. 直觉系统包含三种不同控制机制

- `ReflexRules`：不可学习或缓慢配置的固定反射，包括超时、去重、冷却、预算、风险抑制和 Supervisor 安全规则；
- `HabitCore`：从重复成功经验中形成“情境→技能”的快速程序性策略，并学习适用边界、终止条件和失败时的让渡条件；
- `CognitiveCore`：由 LLM 承担陌生情境、冲突消解、计划、解释和新技能发现。

`ReflexRules` 与 `HabitCore` 不合并：安全反射不能被在线学习覆盖。SNN、普通时序模型、检索策略或 bandit 都只能作为 `HabitCore` 的实现，避免产品架构被某一种学习算法绑定。

### 2. 习惯不是单个动作，而是带边界的程序性技能

每个习惯表示为一个可审计的 `HabitOption`：

- `initiation`: 哪些情境允许启动；
- `policy`: 执行哪个类型化动作，或如何执行一段动作序列；
- `termination`: 什么状态表示完成、失败或需要停下；
- `expected_outcome`: 预期环境变化；
- `confidence`、`support_count`、`failure_count`、`last_validated_at`；
- `risk_class` 与确定性 action mask。

这对应层次强化学习中的 option/skill：把多步动作压缩成可由上层一次选择的动作块。习惯输出应是稳定的技能或类型化动作 ID，不能学习鼠标坐标、任意脚本或未经注册的工具调用。

### 3. 从慢思考向快习惯蒸馏

学习闭环为：

1. 新情境由 LLM 规划并通过既有工具执行；
2. 保存 `state_before → chosen_action/skill → state_after → outcome → user_feedback`；
3. 相似轨迹多次成功后，离线形成或扩展 `HabitOption` 候选；
4. 候选先回放评测和 shadow inference，再只对低风险动作开放自动执行；
5. 遇到新颖、冲突、低置信、环境漂移或失败时，立即停止并把控制权交回 LLM；
6. 失败和用户纠正会缩小 initiation 边界、降低置信度或退役该习惯。

因此 `HabitCore` 不必通过危险的随机探索学习；第一阶段主要模仿已批准且成功的 LLM 轨迹，再用 Outcome 奖励修正。这相当于让昂贵慢系统成为快速策略的教师。

### 4. SNN 的职责范围

SNN 若进入 `HabitCore`，可学习规则难以稳定表达的时间结构和情境—动作关联：

- 多源事件在短时间窗内的巧合与顺序；
- 重复刺激的习惯化、异常 burst 和逐步升级；
- 不同时间尺度的累积、泄漏、抑制和不应期；
- 某个已注册技能是否应被激活，或是否应让渡给认知循环；
- 通过 reward-modulated STDP/eligibility trace，把延迟 Outcome 反馈归因到此前活跃的情境—动作连接。

文本、页面和工作区状态必须先由稳定编码器变成概念/实体/目标相似度等数值特征。SNN 不直接理解原始文本，不生成自然语言目标，不决定 generation 晋升，也不绕过 Supervisor/动作授权边界。输出空间必须包含显式的 `defer_to_cognitive`，避免被迫在不熟悉的动作中选一个。

### 5. 影子运行后再决定是否晋升

当事件存储和 Outcome 反馈能形成可回放数据后，增加可选实验后端：

1. 用同一训练/时间切分，比较规则、情境检索、线性或树模型、GRU/TCN 与小型 recurrent LIF/ALIF SNN；
2. SNN 先做 shadow inference，只记录预测，不改变生产唤醒与动作；
3. 以漏掉重要事件、无效唤醒次数/天、提前量、校准、p95 延迟、常驻内存、CPU 唤醒与真实能耗为指标；
4. 只有在时序质量或配套硬件能耗上稳定超过更简单基线，才进入可切换生产后端。

首个实验优先使用 MIT 许可、PyTorch 集成和 NIR 支持较好的 snnTorch。PyTorch 不进入默认发布包；实验依赖放在可选 research/eval 环境。若未来明确采用 SynSense Xylo，再评估 Rockpool 及其 AGPL/商业许可。

### 6. 自动动作仍由确定性策略约束

`HabitCore` 的输出首先进入确定性 `ReflexPolicy`。允许直接触发的动作仅限低风险、可逆、可去重的 L0 操作，例如记录事件、排队候选、调整下次观察时间、抑制重复任务、打开已知视图或调用已注册的只读技能。消息发送、交易、删除、权限和自我修改等高风险动作仍需既有类型化动作协议和授权。

## 结果

这项修订把“直觉中心”从唤醒门扩展为独立的程序性学习系统，但不推翻 Generation 0 暂不上 SNN 的工程结论。近期最有价值的准备工作不是安装 SNN 框架，而是定义 `HabitOption`、保存高质量状态—动作—结果轨迹、建立慢系统向快系统蒸馏和失效让渡机制，并准备同集离线回放基线。

## 参考

- snnTorch：<https://snntorch.readthedocs.io/en/latest/>
- SpikingJelly：<https://github.com/fangwei123456/spikingjelly>
- Rockpool：<https://rockpool.ai/>
- Intel Lava 归档说明：<https://github.com/lava-nc/lava/blob/main/README.md>
- NeuroBench：<https://www.nature.com/articles/s41467-025-56739-4>
- 基底神经节与习惯形成：<https://www.nature.com/articles/nrn1919>
- Reward-modulated STDP 与 eligibility trace：<https://pubmed.ncbi.nlm.nih.gov/17444757/>
- Hierarchical RL options：<https://cs.brown.edu/people/gdk/pubs/skillchain-tech.pdf>
