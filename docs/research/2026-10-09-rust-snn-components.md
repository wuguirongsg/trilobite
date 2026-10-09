# Rust SNN 组件调查

- 日期：2026-10-09
- 状态：调查与隔离验证 implemented；Trilobite 接入 planned / Proposed，未安装到产品、未改变 Sprint/features。
- 目标：轻量 CPU 常驻、连续观察下推进状态、教师示范与反馈更新、多步技能、可保存/恢复。仅有放电仿真或权重变化不视为学会技能。
- 结论：**oxicuda-snn 0.5.5 优先做技能学习原型；irithyll-core 1.0.0 为定点/嵌入式备选；没有已验证可直接交付肌肉记忆的成品。** 修正前次只根据文档优先关注 irithyll 上层 SpikeNet 的初步判断。

## 1. 调查方法与证据范围

从 crates.io API 取版本、许可、最低 Rust 和发布时间，下载对应 `.crate`，检查发布包 Cargo.toml 与实际学习/推理源码。另查询 GitHub 仓库状态。搜索结果的 latest 版本和缓存内容存在差异，以下以实际下载的发布包为准。

只在 `/tmp/trilobite-rust-snn-research` 解包与编译。隔离依赖消费者使用原包 path dependency；单元测试使用单独 manifest 指向原始 lib.rs、保留普通依赖并排除 benchmark/GPU 开发依赖，不修改上游源码。保留本项目新增探针于 `rust-snn-probe/`。

测试机器工具链：`rustc 1.94.0 (4a4ef493e 2026-03-02)`。仅当前 macOS；未覆盖 Windows/Linux，也未测包体、RSS、能耗、真实技能成功率。

## 2. 发布包比较

| 组件 | 普通依赖/特点 | 实际学习与接入限制 | 判断 |
|---|---|---|---|
| oxicuda-snn 0.5.5 | 仅 thiserror；Apache-2.0；无默认 CUDA 链接要求 | f32 循环层、代理梯度和在线学习原语；需要自行组合策略/反馈/检查点 | 首选原型底座 |
| irithyll-core 1.0.0 | 必需 libm；serde/rayon 等可选；MIT OR Apache-2.0；no_std + alloc 路径 | 完整循环 SNN 与在线更新，但固定 Q1.14、状态/权重管理接口不足 | 备选，需补接口 |
| irithyll 10.0.1 | tokio、tracing、parking_lot、serde、core 等；MIT OR Apache-2.0 | 上层 predict 使用缓存脉冲 + RLS；不随观察推进 SNN | 不直接作为控制器 |
| neuromod 0.7.0 | rand、serde；MIT OR Apache-2.0 | 已接 R-STDP；内置调制/幅值处理较强；要求 Rust 1.98.1，高于本机 1.94 | 可塑性研究备选 |
| spiking_neural_networks 0.24.0 | ndarray、rayon、rustfft、rand 等；默认 gpu→opencl3；Apache-2.0 | 仿真、STDP 与奖励调制；GPU 可关闭，但接策略训练需较多工作 | 不优先 |
| omega-snn 1.1.0 | tokio full、chrono、uuid、parking_lot 等；MIT | 仿真与 STDP；依赖/锁/对象模型不适合本次最小策略内核 | 不优先 |

以上为直接普通依赖，不是完整传递依赖数量；源码压缩包大小不等于二进制大小。neuromod 的工具链约束未绕过，未将“没编译”当成组件实现失败。

## 3. 关键源码发现

### oxicuda-snn

- `src/layer/recurrent.rs::SpikingRecurrent` 显式持有 `w_in / w_rec / state / last_spikes`，`forward_step` 推进状态；权重可由外部训练器更新。
- `src/training/eprop.rs` 分离 eligibility、学习信号、权重增量和更新，可组合教师误差/奖励反馈；这是简化局部学习原语，尚未验证其与 Bellec e-prop 在完整循环任务上的等价性。
- `bptt_unroll` 训练单个 dense LIF 层，不是现成的任意多层循环策略训练器；不能把“有 BPTT”理解为能直接端到端训练我们的全模型。
- 循环 forward 与若干学习函数逐步分配 Vec；桌面小网络可先验证，再按实测优化。不宣称零分配或已满足实时延迟。
- 核心状态未直接提供本方案需要的完整 serde 检查点；需要应用侧 DTO，包含参数、膜电位、上一脉冲、trace、RNG 与版本。
- 上游 recurrent 单测存在只检查输出长度的例子；BPTT 的有限差分测试在参考差分为零时仅检查梯度有限。测试数量不能替代时序能力或梯度正确性验证。

### irithyll / irithyll-core

- 上层 `src/snn/spikenet.rs::predict` 只读 `last_spike_state` 和当前特征，由 RLS 输出。推进内核发生在 `train_one`；直接连续调用 predict 不形成新的脉冲时间状态。需独立 observe/step 接口或直接使用 core。
- core `network_fixed.rs::train_step` 确实调用输入、循环和输出权重更新；不是只有读出层在动。
- `Precision::Float` 目前只是配置意图，源码明确仍用 Q1.14。小梯度可能量化为零，须验证长期学习。
- `reset` 会重新初始化权重；没有公开的“仅清除短时状态、保留知识”入口。`SpikeNetFixed` 私有权重/trace 与无完整序列化接口增加跨任务/重启成本。
- core 推理 forward 不更新 eligibility；如需奖励晚到后归因，不能只 forward 若干步再假定 trace 已记录全部经历。

### neuromod

- 发布版 0.7.0 的 R-STDP 已接入实际 step，不能沿用旧版“仅有独立工具函数”的判断。
- `integrate_lif_bank` 将刺激转换为 abs/clamp 幅值，更新路径带内置 surprise、调制、抑制和 L1 归一。不能直接输入有正负语义的 embedding，需另行编码。
- 其输入通道→神经元权重与侧向抑制不是通用可训练循环矩阵接口，需额外构造多步策略和有符号任务反馈。
- 冻结步进、serde 和 seeded RNG 是优点；但不能因此认定其已解决用户技能的连续学习。

## 4. 本机实测

| 检查 | 结果 | 证明范围 |
|---|---|---|
| 原发布包作为 path dependency 编译（oxicuda-snn + irithyll-core/std） | 通过 | 当前 Mac/Rust 可集成，不要求 CUDA/PyTorch |
| oxicuda-snn CPU lib tests（隔离 manifest，无 benchmark/GPU feature） | 833 passed / 0 failed | 上游 CPU 测试可运行 |
| irithyll-core SNN 子集测试（隔离 manifest，std） | 60 passed / 0 failed，988 filtered | SNN 子集可运行；有上游未声明 cfg 名称警告 |
| 独立 recurrent 消融探针 | 通过 | 同一输入脉冲后，保留 w_rec 的下一步放电、去掉 w_rec 的不放电；无学习时权重未改 |
| 独立延迟 eligibility + 更新方向探针 | 通过 | 5 步后仍有 trace；正负信号改变相应权重方向，零信号且关闭正则时不改权重 |

保存的独立探针随后也对 crates.io 固定发布版运行通过（2 passed），Cargo.lock 随研究产物保留。

未证明：学会真实工具选择、持续学习后旧技能保持、任务级零 LLM、SNN 优于线性/GRU，以及所有学习算法正确。未运行 neuromod/spiking_neural_networks/omega-snn 全量测试。

## 5. 维护与成熟度

GitHub 调查快照（2026-10-09）：所查仓库均未归档。irithyll 最近 push 2026-05-11，neuromod 2026-10-09，oxicuda 主仓库 2026-09-16，spiking-neural-networks 2026-04-20，ExoGenesis-Omega 2026-05-10。主仓库活跃不等于 SNN 子模块活跃。

crates.io 总下载快照：irithyll 2291、core 1224、neuromod 2240、oxicuda-snn 156、spiking_neural_networks 29380、omega-snn 231。数据仅用于识别生态规模，不是质量/安全/效果指标；尤其 oxicuda-snn 尚缺广泛采用证据。

不因 README 中的“生产使用”“完整 e-prop”“神经调制”等表述直接作产品承诺。建议 pin 版本并通过薄适配层接入，避免上游变化扩散。

## 6. 推荐与下一步

推荐 **oxicuda-snn 作为实验原语库**：优先 f32、CPU、无 PyTorch，保留我们对策略、参数和结果契约的控制。先组合 recurrent + action readout + 教师监督/局部更新，不引入整套神经调制生态。

接入仍由 Python 负责经验库与任务编排，Rust worker 负责状态推进与训练更新，现有执行器负责工具与授权。自研范围：动作候选评分、多步 episode、教师信号、轨迹回放、检查点、漂移检测和评测；不是从头重造神经元库。

进入真实应用前必须先通过：

1. 带延迟提示与分支的序列任务，学习后优于冻结/去循环策略，排除只记当前输入。
2. 教师模仿后闭环执行，陌生状态能让渡，教师纠正提高后续成功率。
3. 新任务训练后的旧任务保留与跨重启继续，短态 reset 不清空知识。
4. 校验循环学习连接/索引/复位时序，锁定所采用算法的数值参考，不能只确认权重变动。
5. 实测发布二进制、RSS、端到端延迟；同预算与简单时序模型对比。

irithyll-core 若要晋为首选，需先补齐状态重置、完整检查点、反馈时序，并证明定点更新精度适合此任务。暂不切换 Sprint，不安装产品依赖。

## 7. 固定来源

- [oxicuda-snn 0.5.5 发布包](https://docs.rs/crate/oxicuda-snn/0.5.5) · [循环层源码](https://docs.rs/crate/oxicuda-snn/0.5.5/source/src/layer/recurrent.rs) · [学习源码](https://docs.rs/crate/oxicuda-snn/0.5.5/source/src/training/eprop.rs)
- [irithyll 10.0.1](https://docs.rs/crate/irithyll/10.0.1) · [上层预测源码](https://docs.rs/crate/irithyll/10.0.1/source/src/snn/spikenet.rs)
- [irithyll-core 1.0.0](https://docs.rs/crate/irithyll-core/1.0.0) · [内核源码](https://docs.rs/crate/irithyll-core/1.0.0/source/src/snn/network_fixed.rs)
- [neuromod 0.7.0](https://docs.rs/crate/neuromod/0.7.0) · [engine 源码](https://docs.rs/crate/neuromod/0.7.0/source/src/engine.rs)
- [spiking_neural_networks 0.24.0](https://docs.rs/crate/spiking_neural_networks/0.24.0)
- [omega-snn 1.1.0](https://docs.rs/crate/omega-snn/1.1.0)

下载归档 SHA-256：

```text
oxicuda-snn-0.5.5 4b660e9211691821e0ca93ecdd964528ac5899df138092681b04aa3c85ba60ef
irithyll-core-1.0.0 19474bf443d5ac7f3e7b600f4fbf08340fac738da1eb91cc694e46ff11621e37
irithyll-10.0.1 b8e08c54bf12e1b78d22c2ad49e54cbbf253f4fa3a93be6e8386c291b9ef8b51
neuromod-0.7.0 24e8c6418345bd055f33bfb45d90cdb98f3caad2fd16c62b43fca6d91c1182d0
spiking_neural_networks-0.24.0 a0af552628b38fe048beb8142e211a708fe14ef2761cb5bc1810b112e83a1a1f
omega-snn-1.1.0 0c1fa71fc406a4df9e963a1369563ac04fd25ccf1249f5a19de6b73875500a48
```
