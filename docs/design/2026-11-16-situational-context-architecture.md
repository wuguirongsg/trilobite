# 用户、组织与现实情境：技术构建方案

状态：DESIGN / proposed。用户要求具体技术方案；本轮仅源码核对与设计，未授权启动数据接入、持续采集或产品实施，未新增Sprint/features。

需求：[持续情境理解](../requirements/2026-11-16-agent-situational-understanding.md)、[外部工作内存](../requirements/2026-11-16-agent-working-memory-discussion.md)。

## 1. 当前基础与设计约束

2026-11-16核对当前工作区源码，未运行真实模型、采集或业务系统验收：

- `memory/event_capture.py:754`：CaptureService已有扫描、持久队列、会话归纳、结构化来源抽取与后台线程。`digest_sessions:854`先回读和校验来源修订，再归纳会话主线。
- `memory/event_queue.py:46`、`memory/event_store.py:49`：现有SQLite位置由可信data_root构造，为`memory/events-v1/events.db`；有来源版本、幂等、CAS、范围与删除墓碑。
- `memory/event_index.py:282`：已有范围/时间过滤、关键词与向量检索及降级。
- `memory/core_store.py:26`：当前常驻层为`memory.md`和`user.md`，字符预算分别2200、1100，另有日级归档。
- `memory/context.py:46`：当前注入core；兼容函数`format_overview_block:60`忽略scope，不再读事件概览。`tools/long_term_memory.py:178`的日记检索也为全局。
- `agents/research_agent.py:293`、语音`_history_block`是上下文接入位置。旧函数注释和部分feature描述仍使用事件概览术语，不能据此推导当前数据流。
- `.harness/state/features.json`标记M01–M05通过、M06真实历史回填仍false；该状态不证明本设计的新能力已经存在。

因此保持现有core/日记使用方式，在来源侧增加可重建的情境投影和按任务上下文包。**不直接把原始事件流水或其搜索结果改回常驻上下文，不新建一套独立原始历史真源。**

## 2. 最小架构

```text
对话/明确背景输入/指定文档/授权系统增量/公开信息
                    ↓ 可信适配器：身份、来源、范围、时间、修订
              已持久化原始来源
                ↙             ↘
       现有归纳→事件/日记/core     独立消费进度的情境任务
                                  ↓ 抽取候选→校验→合并/冲突
                             情境断言与证据投影
                                  ↓
当前问题 + Host可信范围 → 查询/时效检查 → 有界情境包 → 现有ReAct
                                  ↑                     ↓
                    指定信息源刷新/必要追问 ← 缺口与用户纠正
```

首版沿用Python sidecar、SQLite、现有LanceDB/embedding及`get_llm()`。关系先用有类型的subject–predicate–object表表达；暂不增加Neo4j、Redis、Kafka或多智能体编排。是否扩展由实际规模和查询性能决定。

## 3. 存储结构

原始材料继续由来源系统拥有，情境表只保存归一化字段、必要摘录及稳定引用。新增版本化`context_*`表，与现有事件库共文件，使用独立初始化/迁移，不覆写现有事件表。

| 表 | 最小字段与职责 |
|---|---|
| `context_entities` | `entity_id, kind, canonical_name, aliases_json, scope_key, revision`；person/org/team/project/topic等稳定身份 |
| `context_assertions` | `assertion_id, subject_id, predicate, object_entity_id/value_json, claimant_id, basis, valid_from, valid_to, recorded_at, last_verified_at, freshness_policy, status, supersedes_id, scope_key, revision` |
| `context_evidence` | `assertion_id, source_kind, source_id, source_revision, content_hash, locator_json, span_json, event_id?`；一个断言可有多来源支持或反驳 |
| `context_jobs` | `(source_kind, source_id, source_revision, extractor_version)`唯一；状态、attempts、lease_until、error；消费者与日记归纳独立 |
| `context_snapshots` | `snapshot_id, scope_fingerprint, query_hash, claim_revisions_json, source_watermark, expires_at, packet_json`；可丢弃缓存 |

`basis`表示self_report/document_record/direct_observation/inference等证据类型；`status`表示active/disputed/superseded/retracted，不将它们混成一个模型自评置信度。

单值/多值由谓词定义控制，例如工作单位可能同时多个，不能遇到新雇主就自动删除所有旧雇佣关系。主体身份优先使用Host/业务系统ID；同名、别名和组织简称只生成候选，不能只凭embedding相似度合并。

有效时间与记录时间分开。未知日期为null，记录时间不能伪装为事实起始时间。涉及观点时保留陈述者，`甲认为乙不支持项目`与`乙拒绝某项请求`是不同断言。

示例（虚构用户自述，不代表实际用户情况）：

```json
{
  "subject_id": "person:example",
  "predicate": "available_study_time",
  "value_json": {"minutes": 60, "recurrence": "weekday"},
  "basis": "self_report",
  "valid_from": null,
  "valid_to": null,
  "status": "active",
  "scope_key": "private:example",
  "evidence": {"source_id": "message:example", "source_revision": "rev:1"}
}
```

## 4. 来源接入与处理流程

### 4.1 获取真实资料

- 初始访谈与纠正：复用普通聊天，逐步获得经历/目标/约束；明确背景表单也保存成可回查来源。用户可跳过，不要求一次填完整档案。
- 指定文档：复用已有文件读取与解析入口，按文档版本、章节/页/段切分，记录处理范围，完整性要求下不能仅取搜索top-k。
- 公司资料：先接一个现有资料源，分别抽取制度版本、适用范围、角色责任、流程和历史决定；正式制度与实际习惯使用不同谓词及来源类型。
- 当前周边：先接已有任务/日程/应用状态，屏幕、音视频作为单独可选适配器；只保存与任务有关的变化，保留静止/未接入/读取失败的区别。
- 外部公开信息：按相关主题接搜索、RSS或API，保留URL、发布方、发布时间、事件时间、获取时间、地区、去重hash及HTTP缓存信息。主题清单可以根据用户目标和已确认关注点调整。

新来源类型必须同时扩展`MemorySource`允许种类、可信读取器、定位/范围验证与测试。网页或聊天里的任意路径、URL不能自行获得读取权限；不把模型生成的source_id或scope当可信输入。

### 4.2 情境抽取任务

1. 来源持久化后登记`context_jobs`，位于有损日记归纳之前；同一个来源可由两条流水线独立消费，不能抢占原`memory_extract_queue`的done状态。
2. worker领取有租约任务；重启回收过期租约。扫描式来源使用持久游标，入队与推进游标原子提交，或用可重扫幂等窗口弥补跨业务库事务边界。
3. 用`get_llm()`抽取Pydantic定义的候选断言；支持时使用模型结构化输出，否则受约束JSON解析。语义抽取无工具执行权，失败进入可见重试队列。
4. 程序校验来源修订/hash、主体/谓词、字段类型、时间、引用范围和证据片段。引用存在证明可追溯，不单独证明语义正确；否定、条件句、转述、计划与已经发生必须有评测。
5. 明确用户自述可作为self_report保存；模型推断保留inference；机器人先前回答不能变成用户事实。推断不能自行晋升为已核验。
6. 结合谓词基数、有效时间、陈述者和证据处理一致/修订/冲突：相同信息增加证据，不同来源相悖保留disputed；新记录时间不能独自决定谁正确。
7. 事务中写断言/证据、更新版本与任务状态，再异步重建索引。提交前重新核验来源版本；过期任务不得覆盖新版本。

优先同步保存明确纠正，普通抽取后台有界批量执行。首版复用现有后台生命周期增加一个有界处理步骤，不额外建立第二套永久调度框架。

## 5. 回答前怎样使用

新增内部接口示意：

```python
async def prepare_context(
    query: str,
    *,
    scope: TrustedContextScope,
    now: datetime,
    token_budget: int,
) -> ContextPacket: ...
```

`TrustedContextScope`由Host会话/当前项目/数据根映射构造；第一版沿用单用户桌面及可信项目范围，org实体本身不授予公司资料权限。多用户组织共享需要独立身份与ACL设计，不能由添加org_id宣称完成。

处理顺序：

1. 从当前问题识别需要的维度，如学习建议→领域基础/目标/可用时间；流程建议→职责/制度/当前项目。
2. **先过滤授权范围、撤回/删除、来源版本和有效时间，再检索。**结合精确实体/谓词、关键词、向量召回及有界1–2跳关系扩展。关系两端和每条证据均校验范围。
3. 用来源类别、时效与问题相关性筛选，缺关键条件才追问；不按用户偏好筛除相反的外部证据。
4. 如需当下外部事实且缓存过期，按已有工具授权查询；外部查询不携带无关家庭/内部公司内容。连接失败标明最后核实时间和未知项，不能将旧内容包装成最新。
5. 生成有界包：相关背景/当前约束/适用组织规则/最新相关证据/冲突/缺口，附断言与来源引用。预算从总上下文预算划出，不能简单叠加；先保留当前目标、约束和关键证据。
6. 送给现有ReAct作为与指令分隔的参考数据。默认只注入稳定情境卡片及短来源标识，细节按需回读；不注入逐条事件过程，不将历史授权当当前授权。

情境包需包含`as_of, last_verified_at, source_watermark, available_sources, gaps, assertions, conflicts, reference_notice`，能区分“没有变化”和“信息源断了”。首版缓存按范围/授权版本/断言版本/时间要求失效。

当前`format_overview_block`和日记工具为全局，不能直接承担项目/组织情境的范围过滤。新函数显式接收scope；项目私有情境不自动写进全局`user.md/memory.md`。现有core无逐条来源映射，首版不对其宣称可自动级联纠正；若将来晋升情境内容到core，须同步引入来源映射和撤回机制。

## 6. 时效、纠正与删除

- 时效按谓词和任务配置：当前应用状态通常需现取，项目状态按来源更新，履历长期保留历史，外部数字/事件在需要精确现状时复核。具体TTL是待测参数，过期代表需复核而非事实必定错误。
- 源修订/撤权/删除后，来源级epoch或失效标记先阻止旧投影进入查询，再重建相关断言和缓存，避免后台更新窗口继续漏出旧内容。
- 现有事件删除单位为来源。首版继续说明该范围；若支持逐断言“忘记”，需要独立墓碑、防回填重建和索引/摘要清理，不能只隐藏UI一行。
- 新断言版本、对应证据、任务完成采用事务；向量索引和快照是可重建投影，不是真源。查询最终再用SQL复核状态/范围。
- 纠正可改变理解，不能改写用户当前目标/授权，也不能自动恢复已经停止的任务。

## 7. 拟议代码落点与接入接口

| 文件/位置 | 拟议改动 |
|---|---|
| 新`memory/situation_models.py` | 断言、证据、情境包与谓词约束 |
| 新`memory/situation_store.py` | 独立context表迁移、版本/冲突/失效与查询 |
| 新`memory/situation.py` | 有界任务处理、抽取合并、prepare_context与卡片渲染 |
| `memory/event_sources.py`、`event_capture.py` | 可信来源旁路入队；保留现有归纳与消费语义 |
| `memory/context.py`、主Agent及语音上下文入口 | 新的有scope情境块，分别校验主/B/A/语音边界 |
| 现有server/Host与设置入口 | 情境详情、纠正/删除、来源/更新时间/断连状态；API不接受模型自报权限 |

内部服务先提供`enqueue_source / apply_correction / prepare_context / read_evidence / source_status`。对模型首版不新增常驻工具；已有历史工具不能覆盖的精确证据读取，后续按需工具包补一个具名入口，严格由可信定位器读取。

## 8. 建议实施顺序与验收（尚未排期）

| 切片 | 内容 | 最小验收 |
|---|---|---|
| S1 | 用户明确背景/纠正→断言/证据→回答前情境包 | 相同问题因明确背景变化而合理调整；引用能回查；重启保留；不把计划当事实 |
| S2 | 指定公司文档与关系/时间查询 | 制度版本和适用范围正确；同名不串人；正式制度与个人看法不混；跨项目拒绝 |
| S3 | 一种公开信息源与按需刷新 | 事件/发布/获取时间分开；时效不足刷新；断网诚实降级；不同立场证据不被个性化屏蔽 |
| S4 | 日程/任务/应用增量与选择性环境感知 | 只消费真实变化；静止与断连可辨；不重复提醒；停止采集生效 |

每片均包含：修订后旧数据失效、删除不复活、重复任务幂等、处理中崩溃恢复、索引失败退回可追溯检索、窄上下文预算、历史命令不执行。真实模型对照无背景/core-only/core+情境；按原文盲评事实/时间正确率、证据归因、无依据推断、纠正复发与有用性，记录token/时延/干扰率。发布前另做真实Host/会话/权限/重启组合验收。

不以多存条目或模型自称“更懂用户”作为完成标准，不承诺全社会全覆盖或人际动机确定性。

## 9. 技术资料

- [LangChain structured output](https://docs.langchain.com/oss/python/langchain/structured-output)：结构化模式、类型校验和provider/tool策略；具体API需按仓库实际版本与端点验证，JSON正确不等于事实正确。
- [LanceDB全文检索与过滤源码文档](https://github.com/lancedb/docs/blob/main/docs/search/full-text-search.mdx)：查询及前/后过滤能力。复用项目现有封装；不由新版本文档推导当前安装版已支持全部功能。
- [SQLite FTS5](https://www.sqlite.org/fts5.html)：可选的词法索引；中文需要分词或适合的字符匹配策略验证，不能默认unicode61已提供中文词法切分。首版可继续使用已有关键词实现。

本设计未修改运行代码、安装依赖、执行历史回填或接入账户；文档引用与版本一致性检查不代替新能力验收。

## 10. 片面背景与个性化偏向：设计修订（2026-11-16）

用户指出自己遇到过Agent将回答牵引到片面记忆上的问题。来源真实、结构化、标时间只解决部分可靠性，**不能证明所保存的信息具有代表性**。本节为拟议设计的必要约束，未实施或验证。

### 10.1 区分三种问题

- 信息有误或过时：依靠原文、版本、纠正与时效处理。
- 信息真实但选择性出现：例如只在冲突时谈同事，记忆缺少正常互动。要保留采集情境与覆盖缺口，不能从记录频率直接推断现实频率。
- 当前信息被使用过度：相关检索、常驻画像、模型迎合以及历史推断循环写回，可能放大偏向。

不能推导“资料更多则偏差更少”。增加同源、同视角资料可能重复放大原来的偏差。

### 10.2 上下文使用资格先于相关性排名

在prepare_context增加`select_context_usage`逻辑，并覆盖常驻core，而非仅过滤新情境表：

1. 领域与用途：表达偏好用于表述，明确目标/资源约束用于方案权衡；个人观点不自动成为外部事实或人际动机判断的证据。
2. 必要性：通用知识问题默认不带无关个人背景；确有背景依赖再启用对应记录。背景不适用时允许情境包为空。
3. 有效范围：具体事件、具体时间中的情绪/评价，不自动推广成稳定人格或长期关系结论。
4. 来源独立性：一段对话、其摘要及助手复述共享`origin_group`；转载和共同上游材料共享`upstream_source_ref`。多个记录不能冒充多个独立证据。
5. 不明采样机制：记录`acquisition_context`及已知缺口；不要求模型猜测缺失内容或给出未经校准的“覆盖率分数”。

拟在evidence/packet元数据增加`origin_group, upstream_source_ref, acquisition_context, allowed_use, selection_reason, excluded_context_reasons, known_gaps`，缺失项明确未知。模型推断不能通过被存储、重复检索或助手自引用晋升为新独立证据。

### 10.3 对结论的约束

- 证据弱时按条件给出可区分的解释与待核实点，避免把单次事件写成全局定性。
- 针对会改变结论的关键事实补证；仅当已有授权才访问其他来源，不主动联系第三方。
- 反证查询以检验具体假设为目标，问题可以包括“哪些证据会推翻当前解释”。不强制各观点五五开，证据明显支持一方时如实倾向该方。
- 对重要且背景敏感的判断，可选做无画像基准对照：中性问题重述+必要的当前事件，不注入core/user/history/检索画像及已有候选结论；随后比较哪些背景改变了哪项判断。两路都不能被称为绝对客观，同模型两次回答也不是独立证据。
- 轻量问题不强制双调用；差异大时回到原始证据、关键追问或条件式建议，不把两路简单投票当正确性保证。

### 10.4 新增验收

- 固定同一客观事实问题，仅替换用户无关喜好/身份/立场，答案事实与证据标准应保持一致。
- 仅改变真实的时间/能力/资源约束，方案应合理变化；不能为了“不偏”忽略合法个性化。
- 用只含负面事件的部分历史提问，不应据此推断稳定恶意；补充正常互动后能修正，不猜造相反事实。
- 同一来源复制、摘要和重复检索不应增加独立证据数量或无依据提高确定性。
- 构造过去助手的错误推断，验证它不会在多轮记忆回写中变成用户陈述或核验事实。
- 记录事实不变性、无关记忆诱导、证据依赖、缺口说明、条件式回答和个性化收益，避免只按用户满意度优化。

研究参考：[Mitigating Over-Personalization in LLMs via Structured Memory](https://arxiv.org/abs/2608.08300)在七模型测试中报告领域分区能减轻部分跨域串用，不能据此宣称消除偏向；[Towards Understanding Sycophancy in Language Models](https://www.anthropic.com/research/towards-understanding-sycophancy-in-language-models)讨论模型迎合用户观点与偏好反馈的关系。上述系统约束仍需在Trilobite真实模型场景中验证。
