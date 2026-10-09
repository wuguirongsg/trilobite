# ADR：SNN 程序性记忆复议

- 日期：2026-10-09
- 状态：Proposed / planned，未实施，未切换 Sprint。

用户重申通过 SNN 持续学习，让智能体在熟悉场景具备无需调用大模型的行动能力。历史 HabitCore 有相近需求，后续 OrganismCore 的探索偏好学习未证明稳定行为收益，且旧模块已退役。

建议独立建设循环 SNN 多步策略、类型化技能、教师蒸馏、持续经验采集与回放巩固。必须验证整个任务零 LLM、学习收益、旧技能保持与环境漂移让渡；不能把权重变化或第一步工具预测当作肌肉记忆。复用现有执行账本和权限边界，不恢复旧探索模块。

详细方案：[`docs/design/2026-10-09-snn-procedural-memory.md`](../../../docs/design/2026-10-09-snn-procedural-memory.md)。本次只交付需求与技术方案，`features.json` 与当前 Sprint 不变。
