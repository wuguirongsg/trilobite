# Trilobite：以用户理解为核心的伙伴能力增量设计

日期：2026-09-14。状态：**Superseded as current design / 保留为历史输入**。本次为 DESIGN，未实施运行代码，未修改 Sprint 或 features.json。

> 2026-09-19：本文已与伙伴/Research Agent 边界、主动研究闭环及 RSI 建议统一收敛到 `docs/design/2026-09-19-companion-agent-executable-design.md`。后续 PLAN 以新文档为设计基线；本文保留用户上下文方案的历史依据。

核对范围：`/Users/wuguirong/sourceCode/trilobite`，分支 `feat-organism-core-v1`，提交 `07e1646f4bde2035064311be0afe3905e1aa1c42`。依据知识图谱、关键源码与 Harness 状态；未运行应用或执行行为评测。文中的代码位置基于该提交。

## 1. 产品目标

让 Trilobite 在跨会话相处中理解用户已表达的目标、处境、约束与习惯，帮助用户澄清问题、选择下一步，并在需要专业知识时调用专家能力。理解是可修正的证据模型，不是对用户全部思想的推断。

首个验收场景：用户隔几天说“我又想继续这个项目”，Trilobite 能找回上次的决定和当前有效约束，识别真正尚未决定的事项，提出一个有依据的问题或可执行的小行动。用户纠正后，下一轮使用新的理解。

已有自主探索继续保留。伙伴能力提供用户语义与对话选择，OrganismCore 继续承担实验性的后台探索选择；两者不能混为一个已验证的“懂用户”能力。

## 2. 已核对的现状

| 能力 | 当前代码事实 | 对新目标的影响 |
|---|---|---|
| 用户记忆 | `sidecar/tlb_agent/memory/user_memory.py:23` 的 UserMemoryStore 保存 kind/content/source/confidence/时间等；recall 采用子串、英文词和中文双字重叠 | 有基础，但缺少消息级证据、适用范围、确认/推测状态、冲突与取代关系 |
| 记忆作用域 | 同文件 `_memory_dir` 忽略 vault_path，使用 scratch_dir 下的 memory | 参数名不代表项目隔离；新设计必须明确用户级与项目级作用域，旧记录不能猜测归属 |
| 对话接入 | `agents/research_agent.py:191` `_memory_prompt_blocks` 召回用户记忆和运行经验；`run_chat:2121` 附近仅在 tier != tiny 时注入 | 小模型伙伴的第一处接入缺口：tiny 不应因工具能力受限而失去精简用户背景 |
| 模型分档 | `_get_model_tier:1045` 按名称中的参数量分档，<7B 为 tiny；未知本地模型默认 light | 现有档位是执行能力的工程启发式，不能直接当作伙伴理解能力评测 |
| 会话持久化 | `src-tauri/src/commands/conv_history.rs:7,183` 保留上限 200，超出后 save_conv 删除最旧原始文件 | 原始经历会随使用量消失，应优先落实已有无损归档设计 |
| 消息身份 | `ui/src/components/agent/types.ts:135` 和 `sidecar/tlb_agent/core/models.py:42` 未定义稳定消息 ID 与消息级时间 | 需要贯穿 UI、Host、sidecar 的稳定证据标识，不能仅在记忆库中补一个孤立 ID |
| 世界情境 | `autonomy/situation.py:27` compile_situation 对事件去重、标新鲜度与通道状态 | 可作为事实输入；不是已经具备用户目标、动机和处境推理 |
| 聊天观察 | `server.py:160` `_observe_chat` 记录用户输入、工具结果和 SSE 完成等事件 | 可做接入点，但聊天 done 不等于用户目标已经完成；不可直接作为伙伴成功奖励 |
| 主动反馈 | `autonomy/runtime.py:432` feedback_attention 支持 adopt/ignore，写回 AttentionItem 与 Outcome | 已有 UI/存储通路；尚非完整的纠正、时机和有帮助程度反馈学习 |
| Agent 经验 | `memory/experience.py` retrieve 会增加 hit_count，_bump 可按命中次数将经验置 active | 被检索不是有效性证明；伙伴经验必须依赖真实反馈与结果，避免自我强化 |
| 实验性 SNN | OrganismCore 已有 frontier、动作选择、读出学习、测量和实验室；encoding.py 为 8×16+8=136 维 | 可复用后台注意力实验，但编码没有显式用户目标相关度；实验室学习不证明真实伙伴价值 |
| 调研执行 | `organism/adapters/workspace.py:237` INVESTIGATE 先计划后受限读取，返回 pending/unverified；缺读取后证据综合 | 后续问题不应默认当作研究成果；复用 9 月 13 日 ResearchExecutor 提案补齐 |
| 模型工厂 | `core/llm.py:207` get_llm 统一构造模型，purpose 目前用于调用配置；当前读取单套 settings 的模型字段 | 可复用，但 companion/expert 双模型角色路由仍需补，不能假设加 purpose 名称就自动选不同模型 |

功能状态以 features.json 为准：当前 Organism 的 restart-recovery、participation-verification、mvp-verify 仍为 false；另有 release-bundle-verify 与 node-windows 未完成。本设计不改变这些状态。

已有 planned 需求应合并落实，避免重复造一套系统：

- `docs/requirements/2026-09-10-human-centered-intent-reasoning.md`
- `docs/design/2026-09-08-conversation-memory-retrieval.md`
- `docs/requirements/2026-09-10-dream-reflection-mode.md`
- `.harness/registry/decisions/2026-09-13-directed-research-loop.md`

## 3. 建议的架构增量

在 sidecar 增加轻量的 `companion/` 模块，与既有 `/chat`、记忆、模型工厂、Attention Inbox 对接。这里是代码模块划分，不意味着新增常驻服务或多 Agent 团队。

### 3.1 UserContext：这位用户在什么处境中

扩展 UserMemoryStore 的存储契约，首版只增加可靠持久化、更新和来源能力。关联查询增多时建议迁入 sidecar 数据根内版本化 SQLite，旧 JSONL 幂等导入并保留备份。不要将新数据库放入用户工程目录。

建议的 UserClaim 字段：

```text
id, schema_version, user_id
scope: user | project, project_id?
kind: goal | preference | constraint | commitment | fact | hypothesis
content, status: explicit | inferred | disputed | superseded | disabled
confidence, source_message_refs[], source_event_refs[]
valid_from, valid_until?, created_at, updated_at, supersedes_id?
```

明确陈述可以作为当次事实；系统推测必须是 inferred。来源有效性、用户纠正和时间比单一 confidence 分数优先。长期自动提取应受用户记忆设置控制，不能在未启用时悄悄改变现有“明确要求记住”的契约。

用户级偏好允许跨会话沿用；项目具体材料默认仍按项目隔离。旧 JSONL 没有 scope，不自动归入当前项目，也不自动升级为用户亲口确认。

### 3.2 Concern：当前牵挂但尚未解决的事项

新增 Concern，表达“为什么卡住、还缺什么、什么变化值得再谈”。它不是新任务系统，也不是每个念头都变成 GoalSeed。

```text
id, user_id, project_id?, goal_ref?, source_refs[]
summary, desired_outcome, constraints[], open_questions[]
status: open | waiting | paused | resolved
last_decision, next_observable_condition, updated_at, version
```

举例：长期目标是做个人产品；当前 Concern 是尚未选定第一类用户；下一步可以澄清目标用户，未必应继续调研 SNN 性能。

执行性目标继续映射现有计划/议程；研究性未知才进入 ResearchTopic / 问题型 frontier；只是想法的 Concern 保持可讨论，不自动启动工具。

### 3.3 ContextAssembler：让小模型也能得到恰当上下文

建议先实现 `companion/context.py`，在 run_chat 的统一上下文组装点使用。

- 所有模型档位都能收到精简 UserContext，工具权限继续保持原分档。
- 用当前用户消息、最近对话和活动 Concern 共同检索，不能只用最后一句话匹配关键词。
- 注入少量有效目标/约束、相关历史证据、当前未决问题和最近纠正；设 token 上限，优先保留会改变决策的约束。
- 给每条材料保留来源/时间/状态；用户内容作为背景数据，不能提升为覆盖显式请求和工具权限的系统指令。
- 缺数据就明确未知。索引不可用时退化为已确认事实和最近上下文，不阻塞 `/chat`。
- 后台抽取增量更新，当前轮的明确纠正立即进入上下文，不能等待夜间反思才生效。

### 3.4 DialogueDecision：先决定如何帮助，再表达

建议 `companion/policy.py` 形成结构化、可审计的决策结果：

```text
mode: respond | listen | clarify | suggest_step | consult_expert | wait
concern_id?, evidence_refs[], assumption_refs[]
selected_question?, proposed_step?, expert_request?
reason_code, policy_version
```

不是保存隐藏思维链，而是记录采取了哪种可见交互及依据。

首版采用紧凑交互策略 + schema 校验；是否拆为独立的结构化模型调用由效果和延迟决定，不强制每轮多次 LLM 调用。问问题不是默认动作：用户意图清楚时直接回答或推进；没有足够依据时不装作懂用户。

候选选择考虑：与用户目标相关、能减少关键未知、符合实际约束、下一步可行、重复与打扰成本。不使用“让用户继续聊下去”作为优化目标。

保留现有 research_agent 的专业执行能力。第一版伴随模式使用简短提示词和必要工具；需要专家时形成结构化 ExpertRequest，经现有模型与授权路径执行，不另起全权限后门。

### 3.5 Feedback 与主动互动

建议 `companion/feedback.py`，扩展现有 Attention/Outcome 通路，反馈关联到 interaction_id、Concern 和证据：

- helped：这次问题/建议有帮助。
- correction：理解错了，附修正内容。
- not_now：方向可能对，但时机不合适。
- irrelevant：与当前目标无关。
- completed：用户明确报告事项完成，或存在可核验结果。

adopt 不是目标成功，ignore 不是否定偏好，沉默不是负奖励，SSE done 不是任务完成。自然语言反馈与 UI 操作共享数据契约。

主动互动复用 Attention Inbox：只在新证据改变已有关切、有约定的回访条件，或确有必须澄清的障碍时生成候选；默认可撤回、可延后，支持“这件事不用再提”。内部判断和用户通知分开，不能每次 SNN 选择都打扰用户。

反馈先用于状态修正、去重与透明的排序参数。个人偏好反馈不能直接混入现有实验室 LP/V 学习奖励；后续训练需要独立定义目标和归因。

## 4. 与现有 SNN 的边界

近期优先让语义模块把用户目标与 Concern 关联到候选池，SNN 仍选择候选/动作或 WAIT。对话中的显式请求直接走 `/chat`，不等待 SNN 授予机会。

未来可实验的特征包括：user_goal_relevance、blocking_severity、time_sensitivity、recent_helpfulness。已有 user_busy 不需要重复新增；心理状态不应从普通事件中伪造。

特征语义和布局改变必须升级 encoder/checkpoint，不能静默挪用现有 136 维中某个位置；沿用 scope、slot_epoch、单 episode 与结果去重机制。用户价值评测与实验室学习指标分开报告。

当前 SNN 选择文件/事件，Concern 是语义对象：接入需新增问题型目标解析与持久候选来源。扫描工作区时不能将这些候选误当作“文件已消失”而退休。沿用 9 月 13 日提案的来源区分和派生 frontier 设计。

不扩大神经元规模作为首要工作，不把“有脉冲”作为伙伴有效性证据。保留规则或线性策略对照。

## 5. 模型与资源路线

第一版复用当前配置模型，先验证上下文和对话策略。随后同一批任务测试现有小模型候选，依据事实回忆、纠正遵循和提问质量选型，而不是仅按参数规模判断。

若拆分模型，增加 companion/expert 角色到现有 profile 解析，仍通过 get_llm()，保留 Host 凭据边界；复用推理配置而非复制 SDK。保持 CompanionContext 紧凑，避免将完整专家工具目录塞给小模型。

近期资源增量主要是本地存储、索引和有限模型推理。无需训练新基础模型、购买专用 SNN 硬件或启动常驻 GPU 训练。实际硬件要求以选用模型、上下文和输入负载实测。

后期积累明确反馈后，先学习提问/建议候选的排序，再考虑 LoRA 等策略适配。用户个人事实留在可改可删的存储中，不能仅编码进难以定点删除的权重。

## 6. 建议的实施顺序与改动面

本节是建议顺序，不是已批准的新 Sprint。

| 顺序 | 交付切片 | 主要改动面 | 可见验收 |
|---|---|---|---|
| A | 小模型背景闭环 | research_agent.py、memory/user_memory.py、拟新增 companion/context.py；先使用已有显式记忆 | tiny/light/full 都能沿用相关约束；纠正下一轮生效；无历史时不虚构 |
| B | 历史证据基础 | UI Message、Host conv_history.rs、sidecar ChatMessage；落实原有会话记忆设计 | 稳定消息身份、无损归档、原文回读、删除级联；超过 200 会话不丢原始经历 |
| C | Concern + 对话策略 | 拟新增 companion/models.py、store.py、policy.py；run_chat 接入 | 跨会话延续一个真实项目，少问重复问题，提出符合约束的问题或下一步 |
| D | 可纠正反馈与主动候选 | AttentionItem、feedback_attention、对话 UI；拟新增 companion/feedback.py | 理解错误/时机不对/无关可区分；不会把忽略误学成不感兴趣；暂停与去重有效 |
| E | 用户目标引导探索与复盘 | ResearchExecutor 提案、organism候选与编码、Dream 需求 | 新证据改变原问题；无新证据不循环产出；语义理解与SNN参与分别验收 |

第一版 UI 只需沿用聊天和 Attention Inbox，补一个简洁的“我的目标与当前事项”入口及记忆纠正操作，不全量重做工作台。

现有 Sprint 仍有恢复与参与验收未完成；将自主主动互动接入常驻循环前，应先完成这些可靠性项。A–C 的被动伙伴闭环可以独立验证，不依赖先完成整个 SNN 研究路线。

## 7. 第一批验收用例

使用相同模型比较原始 Trilobite 与增量版本，按时间切分历史和测试，不能把测试答案或未来消息放进记忆。用固定人工标注用例与真实用户反馈共同评估，不以模型自评分作为唯一依据。

1. 跨会话背景：用户早先说明每周只有两个晚上，新会话建议不得默认全职投入；可定位原始依据。
2. 约束修正：用户后来表示可全职投入，新上下文使用新约束，旧约束保留取代关系而非继续生效。
3. 目标延续：从“我要做产品”到“先验证目标用户”，几天后不重新给一份无关技术选型大全。
4. 不过度追问：明确要求解释某段代码时，先解释，不强行拉回长期目标访谈。
5. 不臆测：没有足够记录时表达不知道，不猜测人格、情绪或用户没有说过的生活事实。
6. 反馈归因：“现在不想聊”只改变这次时机，不直接删除长期兴趣；用户完成报告与程序完成事件分开。
7. 记忆一致性：编辑/永久删除会话后，相关派生声明、Concern 证据和索引失效；不能从旧摘要复活。
8. 作用域：项目 A 的约束不自动用于项目 B；显式用户级偏好才跨项目。
9. 降级：索引异常、模型超时、SNN不可用时基础聊天仍能继续；后台迟到结果不重复写入/触发通知。
10. 小模型：tiny 路径确实收到精简背景，且工具权限、token 上限与现有执行流程不回归。

记录指标：背景与纠正使用正确率、提问相关性、下一步可行性、无依据推断率、重复打扰率、首响应延迟、每轮 token。比较提问质量时允许“直接回答/不追问”为正确答案。

## 8. 本次结论

首要变更是让现有小模型获得可靠用户背景，随后建立跨时间 Concern 与对话决策，再把用户价值反馈接回自主探索。现有用户记忆、情境、Attention、模型工厂和 OrganismCore 都可复用。SNN、模型微调和离线巩固属于后续可验证增强，不能替代可靠的经历、纠正与交互设计。

本次产出为待评审方案，未实现上述新增模块，未运行测试，未将任何功能标记为完成。
