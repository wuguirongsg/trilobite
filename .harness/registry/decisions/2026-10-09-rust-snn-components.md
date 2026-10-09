# ADR：Rust SNN 原型组件选型

- 日期：2026-10-09
- 状态：Proposed；完成调查，产品接入 planned。

比较 6 个发布包并检查学习/预测源码。优先用 oxicuda-snn 0.5.5 做轻量 CPU 技能学习原型；irithyll-core 1.0.0 为定点备选。修正此前只根据介绍优先关注 irithyll 上层 SpikeNet 的判断：其 predict 不推进脉冲状态，core 还缺保知识的短态 reset 和完整检查点接口。

本机原包依赖编译通过；隔离 manifest 运行 oxicuda-snn CPU 833 项、irithyll-core SNN 60 项上游测试及 2 项独立契约探针通过。尚未证明多步工具技能、持续学习保留或真实性能。neuromod 0.7.0 最低 Rust 1.98.1 超过本机 1.94，未升级工具链。

详见 [调查报告](../../../docs/research/2026-10-09-rust-snn-components.md)。不安装产品依赖，不恢复退役模块，不切 Sprint，不改 features。
