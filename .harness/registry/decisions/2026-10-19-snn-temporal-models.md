# SNN 时间序列模型调查

状态：Proposed / DESIGN 资料调查，2026-10-19。未安装、训练、采集或修改运行实现，features/Sprint 不变。

## 已核方向

- Microsoft SeqSNN：公开时间序列预测框架，关联 ICML 2024、NeurIPS 2024/2025 工作，有训练入口。可作预测任务复现实验入口，不是即用的个人环境认知模型。https://github.com/microsoft/SeqSNN ，https://arxiv.org/abs/2402.01533
- TS-LIF：ICLR 2025，双腔室神经元建模多尺度时序，作者代码基于 SeqSNN，主要目标是时间序列预测。https://github.com/kkking-kk/TS-LIF ，https://arxiv.org/abs/2503.05108
- SpikingSSMs：结合 SNN 与状态空间模型进行长序列学习，论文包含 LRA 和语言建模结果；公开实现需要 PyTorch/S4 等依赖。https://arxiv.org/abs/2408.14909 ，作者仓库 https://github.com/shenshuaijie/SDN （非搜索首先返回的第三方 fork）

上述核到论文和代码，不等于已核验通用预训练权重、在线持续学习或 Rust 部署。未验证这些项目在本机的性能、节能和个人关注判断；现有 oxicuda-snn 工具策略权重不能直接装载它们。

## 对当前需求的映射（待验证假设）

预训练感知表征 → 带时间/间隔的事件序列 → 小型递归 SNN/时序模型 → 下一事件或状态预测、模式识别 → 结合任务关切和历史用途决定保存/认知。预测误差可作为候选新奇信号，但不等于异常真值或用户价值，需验证噪声与不确定性影响。

建议优先了解 SeqSNN 的小型时序实现并和普通 GRU 比较；长序列成为实际瓶颈再评估 SpikingSSM。训练/推理可先在隔离 Python 实验完成，Rust 移植需单独验证算子、状态和权重格式，不预先承诺轻量。离线学到时序模式、推理时保持状态、在线更新参数和长期不遗忘是不同能力；不能从采用 SNN/SSM 推导持续学习或创造力。
