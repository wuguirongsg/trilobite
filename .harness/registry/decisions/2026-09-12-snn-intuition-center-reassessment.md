# ADR：直觉中心采用可插拔 ReflexCore，SNN 先做影子评测

- 日期：2026-09-12
- 状态：Proposed
- 关联能力：PerceptEvent、规则反射引擎、兴趣门控、OutcomeEvent、动作授权边界

## 背景

用户提出：大模型更像慢速“思考中心”，Trilobite 还需要一个持续在线、对感觉输入进行时序积累并触发反射动作的“直觉中心”，SNN 可能适合承担这一角色。

现有架构已经把自主循环分成毫秒～秒级 Reflex Loop 与秒～分钟级 Cognitive Loop，并用衰减、阈值、冷却、习惯化和驱动竞争实现规则反射。原 SNN 决策认为 Generation 0 不应把 SNN 设为必要依赖，待真实时序轨迹和标签积累后再与常规模型对照。

截至 2026-09，SNN 开源生态已足以训练和验证原型：snnTorch、Norse、SpikingJelly 提供 PyTorch 风格训练，Rockpool 提供面向 SynSense 神经形态硬件的部署路径，NIR 开始提供框架间交换。但生态仍以研究、事件传感器和专用硬件为主；Intel Lava 已归档并等待下一代 SDK，不能视为稳定的新产品基础。

## 决策

### 1. 保留“直觉中心”，不把它等同于 SNN

定义可插拔 `ReflexCore`：输入规范化事件、驱动状态和廉价语义特征，输出 `wake_score`、`inhibit_score`、`priority`、`reflex_class`、`ttl` 与可审计证据。

首个生产后端仍是规则引擎。SNN、普通时序模型或 bandit 都只能作为该接口的实现，避免产品架构被某一种学习算法绑定。

### 2. SNN 的职责范围

SNN 只学习规则难以稳定表达的时间结构：

- 多源事件在短时间窗内的巧合与顺序；
- 重复刺激的习惯化、异常 burst 和逐步升级；
- 不同时间尺度的累积、泄漏、抑制和不应期；
- 是否唤醒认知循环及候选优先级。

文本主题和目标相关度由词表、embedding 或小型语义分类器先编码为数值特征。SNN 不直接理解原始文本，不生成自然语言目标，不决定 generation 晋升，也不绕过 Supervisor/动作授权边界。

### 3. 影子运行后再决定是否晋升

当事件存储和 Outcome 反馈能形成可回放数据后，增加可选实验后端：

1. 用同一训练/时间切分，比较规则、线性或树模型、GRU/TCN 与小型 recurrent LIF/ALIF SNN；
2. SNN 先做 shadow inference，只记录预测，不改变生产唤醒与动作；
3. 以漏掉重要事件、无效唤醒次数/天、提前量、校准、p95 延迟、常驻内存、CPU 唤醒与真实能耗为指标；
4. 只有在时序质量或配套硬件能耗上稳定超过更简单基线，才进入可切换生产后端。

首个实验优先使用 MIT 许可、PyTorch 集成和 NIR 支持较好的 snnTorch。PyTorch 不进入默认发布包；实验依赖放在可选 research/eval 环境。若未来明确采用 SynSense Xylo，再评估 Rockpool 及其 AGPL/商业许可。

### 4. 反射动作仍由确定性策略约束

`ReflexCore` 的输出首先进入确定性 `ReflexPolicy`。允许直接触发的动作仅限低风险、可逆、可去重的 L0 操作，例如记录事件、排队候选、调整下次观察时间、抑制重复任务或提示用户。消息发送、交易、删除、权限和自我修改等高风险动作仍需既有类型化动作协议和授权。

## 结果

这项修订接受“独立直觉中心”作为长期架构方向，但不推翻 Generation 0 暂不上 SNN 的工程结论。近期最有价值的准备工作不是安装 SNN 框架，而是稳定 `ReflexCore` 输入输出、保存高质量时序轨迹和反馈标签，并建立同集离线回放基线。

## 参考

- snnTorch：<https://snntorch.readthedocs.io/en/latest/>
- SpikingJelly：<https://github.com/fangwei123456/spikingjelly>
- Rockpool：<https://rockpool.ai/>
- Intel Lava 归档说明：<https://github.com/lava-nc/lava/blob/main/README.md>
- NeuroBench：<https://www.nature.com/articles/s41467-025-56739-4>
