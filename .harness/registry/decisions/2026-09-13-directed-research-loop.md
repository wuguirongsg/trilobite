# 面向用户主题的 SNN 主动研究闭环

- 日期：2026-09-13
- 状态：Superseded as current design / 已于 2026-09-19 合并进统一设计；本次仅代码核对与设计，不代表已实现或已排期。
- 来源：用户反馈当前探索止于提问，建议 INVESTIGATE 调用 research_agent，结果再次进入候选池，由 SNN 决定是否继续。
- 关联：`docs/design/2026-09-12-organism-core-v1.md`；当前 Sprint 的 MVP 修订继续有效。

> 当前基线：`docs/design/2026-09-19-companion-agent-executable-design.md`。本文保留研究闭环问题诊断与接口提案的历史依据。

## 判断

方向成立。目标不是增加 LLM 调用，而是使新证据改变认识、未解决问题与后续选择。保留两个尺度：Research Agent 在一次调查中决定如何取证；SNN 在多次调查之间决定关注什么、何时继续/转向/等待。SNN 不直接理解报告文本，也不由 research_agent 递归启动下一次研究。

这是可验证的自主研究行为，不是对意识、生命或 SNN 独有自主性的证明。

## implemented：当前代码事实

1. `sidecar/tlb_agent/autonomy/organism/adapters/workspace.py:237`：INVESTIGATE 先调用 planner，随后实际执行最多 3 次受限读取。因此不是纯提问，但没有读取后的证据综合；follow_up_questions 在新证据到来前已生成，receipt 固定 `pending` / `unverified`。
2. `sidecar/tlb_agent/autonomy/organism/service.py:711`：主题和后续问题写回当前 frontier；有 discovery/supersedes。相同 question 已存在则提前返回，不更新该问题的新证据和状态。不是研究结果驱动的议题分支管理。
3. `service.py:790`：已有测量、动机反馈与读出更新。`service.py:151` 的真实模式 target 会把存在 question/evidence 映射为 1，不能用它证明研究结论正确或问题已解决。当前学习验收仍限实验室。
4. `sidecar/tlb_agent/autonomy/organism/encoding.py`：当前输入有未解决问题比例、学习进展等统计，没有显式用户主题相关度。OrganismConfigRequest 只有 enabled/scope；自动生成的 theme 不等于用户持久研究意图。
5. `sidecar/tlb_agent/agents/research_agent.py:1971`：现有入口 run_chat 是 ChatRequest → SSE 的聊天 ReAct 循环；工具构建还涉及计划、动态工具包、会话授权和 Deep Analysis，不是可直接赋予后台探索的纯研究函数。

结论：已有行为学习反馈闭环；尚缺完整的认知研究闭环。

## planned：最小架构增量

### 1. 用户主题是方向，不是逐步脚本

增加持久化 ResearchTopic：`id / description / priority / status / version / scope_refs`。用户定义“长期关注什么、为什么重要”，无需预写每一个问题；可暂停、修改、归档。

主题参与三个位置：候选生成/相关度筛选、SNN 数值特征、ResearchJob 上下文。相关度是偏置而非完全锁死，允许与主题有解释得通联系的旁支。工具授权范围与主题相关度分开：对某事感兴趣不等于允许读取私人数据或执行外部写入。

由语义侧计算相关度和证据状态，再编码给 SNN；不要直接将整篇研究报告塞入 136 维输入。特征语义改变须升 encoder/checkpoint 版本，不能默默复用旧权重；首版不强求增加 reservoir 规模。

### 2. INVESTIGATE 交给实际研究执行器

引入 ResearchExecutor，逐步抽取/复用 research_agent 的模型与工具执行循环；保留 run_chat 的 SSE 外壳，不把自主任务伪装成用户聊天消息。

建议接口：

```text
ResearchJob:
  job_id, episode_id, frontier_id, topic_id, topic_version
  question, prior_findings, evidence_refs, unknowns, allowed_capabilities

ResearchOutcome:
  job_id, episode_id, question_id, status
  findings[{claim, evidence_refs, counterevidence_refs, confidence}]
  observations[{source_ref, content_hash, observed_at, tool_receipt}]
  unresolved_questions[{question, reason, parent_question_id, evidence_refs}]
  candidate_leads[{target_ref, question, relation, evidence_refs}]
  stop_reason
```

执行顺序为“提出/细化问题 → 搜索/读取 → 根据结果追加取证 → 综合证据 → 输出结论及剩余未知”。后续问题必须能指出本轮什么新证据或什么取证失败导致它，而不是研究前提前编好。

初版可复用已授权的本地检索/读取和明确启用的网络搜索/页面读取。网络能力须显式接入，现有 WorkspaceExecutor 的 world event 读取不是主动联网。任意 shell、文件修改、发信等能力不随聊天工具集自动继承；新增实验能力另按既有授权边界接入。

一次研究解决一个局部问题，允许多次工具调用；跨问题的长期继续权仍在 SNN。调用失败、证据不足、假设被反驳分别记录，不能把“猜错”一律视为无价值。

### 3. 回流分成认识、议程和学习三条线

ResearchOutcome 先校验/去重，再分别：

- 更新原问题的证据和状态，保存有来源的认识；LLM 判断与工具确实取得的观察分层保存，不以模型说 verified 充当核验。
- 将值得追问的未知/矛盾/线索变成 research-question 类型 frontier，记录 topic、父问题、来源证据和版本。已经回答的结论进入记忆，不默认成为新的待研究任务。
- 按证据增量、重复率、可核对的进展等产生反馈，结算原 episode 一次，更新原选择对应的读出与动机统计。

派生 frontier 进入候选池，经过资格检查、去重和槽位调度后才能占用 8 个槽位；不能直接覆盖正在使用的槽位。SNN 下一轮可以追问、观察其他事物或 WAIT，而不是接到结果就必定再次 INVESTIGATE。

当前 executor 依赖 frontier_id → source_ref 的扫描映射，需要新增问题型目标解析；`service.py:909` 会退休不在本轮扫描结果中的 frontier，必须按来源区分扫描型与研究派生型，避免新问题下一次扫描就被清除。

### 4. 让闭环可以持续，而非无限自我刺激

- 对源内容/工具观察做去重，报告措辞改变不算外部新事实。报告自述不直接作为新颖性奖励。
- 父子问题保留因果链接；相同问题更新证据，不靠改写标题生成无限“发现”。
- 证据不足可暂停等待新事件；持续无进展降低关注，保留重新开启条件，不要求每轮都产出成果。
- 控制线程保持非阻塞，研究 job 在工作执行侧运行。当前 `_run_job` 的 thread.join 超时不会终止底层线程；接入长研究前需实现协作取消/工具调用超时和迟到结果去重，不能仅将 episode 标为 timeout 后继续启动重叠研究。
- topic 修改/暂停、进程重启和取消须有明确状态；迟到结果保留来源但不得自动恢复过期主题，恢复不得重复训练。
- 继续遵守 MVP 不启用全局时间/token 预算门控的决定；防重复、取消和单次调用存活性控制不等于重新启用成本预算。

## 第一版可见验收

示例主题：“这个项目为什么难以持续推进自主探索？”

1. 用户只提交方向，不提交具体调查步骤；SNN 选中一个相关候选并触发 INVESTIGATE。
2. 实际研究获得工具证据，回答局部问题，例如“后续问题在读取前生成”，而不是只输出一个问题。
3. 基于结果提出可追溯的新问题，例如“同一问题获得新证据后能否更新状态？”，以独立 frontier 持久化。
4. 后续由 SNN 再次选择该问题或其他候选；过程页可查看选择、工具记录、发现、父子关系及选择分布变化。
5. 同样的观察重放不制造额外新颖性收益；没有进展时能转向/等待；取消研究不留下继续执行工具的后台任务。

用可控 fixture + 固定种子测试展示至少两代、第二代由第一代实际证据产生的问题链，同时保留未继续的合法结果。SNN 参与用关闭/固定策略对照验证；“闭环跑通”“真实模式研究价值”“学习优于基线”分开报告，不用一次漂亮轨迹证明统计优越性。

## 实施顺序建议

先做 ResearchExecutor 与证据综合 → ResearchOutcome 更新原问题并生成派生 frontier → 用户主题贯穿候选/编码/研究 → 取消恢复与链路可视化验收。主题与接口在第一步就预留，而非最后才加提示词。

本次不改生产代码、Sprint 或 features.json；后续获准实施时再拆功能项。
