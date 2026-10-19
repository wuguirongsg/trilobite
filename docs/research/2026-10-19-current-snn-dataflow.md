# 当前工具 SNN 的输入、学习和执行链

状态：implemented / experimental 代码核查说明；2026-10-19，未运行真实任务、未训练或更改运行实现。

## 输入

`snn_prefetch.Candidates.observe` 生成 `task/feedback/evidence/remaining/candidates`：当前任务、上一工具结果摘录、累积证据摘录、预算及候选动作。应用层 lexical 将英文单词及中文单字/双字片段去重，每段最多64个词元。它没有接收屏幕、音频、完整对话或完整文件语义向量。

候选由宿主程序创建：项目目录列表、任务中标识符的搜索、显式文件路径、当前项目训练后保存的动作库；真实 list/search 结果继续生成文件候选。上限32个工具动作，加 ready/defer。路径、行范围及查询参数在候选中已指定，SNN不能任意生成参数或新增工具。

Rust `features` 为每个“观察+候选”构造256维哈希词法/关系特征：工具、任务/反馈/证据/描述词元交叉，以及任务与参数词汇重叠、已观测程度、证据长度与预算；非预训练语义编码。

## 神经计算与输出

`Policy.encode` 从同一短时状态分别模拟每个候选，经64个递归LIF神经元运行6个内部时间步，计算发放率；`choose` 用读出权重打分，选最高分候选并保留所选分支状态。worker仅返回candidate_id和generation。6个内部时间步不对应现实六次事件或长时间感知。新任务重置膜电位与上次脉冲，保留学习参数。

## 执行

研究Agent首次正式推理前调用prefetch；宿主将ID映射回动作，复用现有权限和工具入口执行，向UI发source=snn，结果再进入下一步Observation。ready/defer交回大模型；当前宿主最多执行2次，失败即交回。自主阶段候选评分不请求LLM。

当前止损门要求同项目+完全相同的去首尾空格任务文字所对应的审核前缀；每步动作必须匹配。多轮/附件等复杂上下文不允许自主执行；未知场景仅预测。该边界属于外层程序，不是SNN学会语义泛化或停止的证据。执行结果另有LLM相关性筛选，只有有效摘录进入主分析。

## 学习

大模型正常完成任务后的合格只读前缀，由教师审核相关/必要/可重复/结果支持及逐步引用；编成逐步Observation→候选ID，并以defer结束。后台从现有checkpoint增量训练，softmax监督误差更新读出权重；输入和递归连接按eligibility-trace局部近似更新，代码明确不声称精确e-prop/BPTT。训练混合旧回放，新轨迹匹配且旧回放未退化才晋升，并保存动作库、审核前缀和checkpoint。

SNN已执行的任务结束后有独立结果复盘：+1/-1/0反馈经校验后更新读出权重候选，再验证方向和旧回放；负面场景还有持久暂缓。反馈判断使用LLM；并非每次推理或每次成功调用都会训练，更不证明训练后必然更有效。

## 代码定位

- `sidecar/tlb_agent/core/snn_prefetch.py`：Candidates、lexical、执行门与工具桥。
- `experiments/snn-evidence/src/lib.rs`：features、encode、choose、learn、reinforce。
- `experiments/snn-evidence/src/bin/act.rs`：请求/返回协议。
- `sidecar/tlb_agent/core/snn_teacher.py`：示范审核与编译。
- `sidecar/tlb_agent/core/snn_learning.py`：增量训练、回放和晋升。
- `sidecar/tlb_agent/agents/research_agent.py`：主流程接入、分析及结果复盘。

本轮只核查源码，不证明当前运行进程已加载最新版或日常场景有效；features/Sprint 不变。
