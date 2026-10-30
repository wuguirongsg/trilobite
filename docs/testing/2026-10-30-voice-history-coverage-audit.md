# 语音历史搜索覆盖核对

日期：2026-10-30 09:58（Asia/Shanghai）。阶段：VERIFY / 只读排查；未改运行代码、实际索引或features。

## 用户问题

机器人历史对话搜索没有结果；确认是否包含主Agent历史，还是只查伙伴B。

## 当前实现事实

1. 语音history→ConversationSemanticIndex的数据源是实际数据根的conversations/_index.json和conversations/{id}.json；包括主Agent历史，并非仅B。owner不作为这个索引的排除条件；按元数据projectBinding.projectId固定当前项目过滤。语音还要求conversation_id为字母数字下划线/横线，带冒号的伙伴ID不在当前回读入口内。
2. 新B正文在独立sidecar账本中，主conversations索引只存部分B元数据。语音搜索未接B账本，不等于用户与B、B与A及自主推进全流已覆盖。旧JSON格式B记录可被基础索引加载，但语音项目和ID校验仍会过滤，不能宣称已完整支持B历史。
3. 实时语音本身仍是会话内消息，未因接入历史读取而自动进入长期历史索引。不能声称当前语音聊天都已归档。

## 实际本机元数据（未输出或修改正文）

.trilobite-dev/conversations/_index.json有188条：main_agent179、companion9。

- 主Agent179条均有正文文件，且索引manifest均有正数chunks；其中130条绑定项目、49条未绑定项目。
- 伙伴9条均未绑定项目，只有1条旧JSON正文；8条没有该目录下正文文件。结合新B独立账本设计，不能把没有JSON正文说成对话丢失。
- 全部180条现存JSON正文均登记于历史索引manifest，合计436 chunks；因此不是本机没有建立历史索引。manifest不证明源内容从未变化或本次问题必然命中。
- 采样最近4MiB sidecar日志有3次search_conversation_history，均queued→running→succeeded；未见这些查询failed/expired。但日志不记录query/results，不能由succeeded证明有命中，更不能确定用户问的是哪个主题。
- ~/.trilobite没有同位置的conversations/_index.json。本轮仅按既有开发数据根核对，没有改动真实数据根或调用索引构建。

## 已确认的限制与待修问题

- 当前项目过滤排除全部未绑定项目历史；在当前语音入口不能跨项目或搜索“所有主Agent历史”。49条主Agent未绑定旧历史即使有索引也不会被检索到。
- V03/V05项目scope仍来自旧Host app/config全局Vault，与UI实际工作区可不同（上一轮已登记）。本轮没有读取活进程Host凭据/快照，尚未证明这3次查询的实际project_id是否不匹配；不能直接断言此次空结果唯一原因就是此项。
- ConversationSemanticIndex.search先对全库取max(k*4,k)候选，再按project_scope过滤，而不是先限制项目后取top-k；可导致当前项目有匹配但全库候选里未入围，出现空结果/少结果。
- B账本与现有语音长期经历尚未进入统一索引；这属于覆盖缺口，不能混同网络超时或ASR没听见。

建议先修可信工作区来源和项目过滤前置，随后显式设计主Agent历史的“当前项目/未绑定/跨项目”范围及只读B账本检索。不能为绕开空结果直接取消项目边界或把所有B内部流注入语音上下文。本轮仅调查和登记，尚未实施这些修复。

核对源码：voice/context_queries.py:_history_meta/history，voice/read_tools.py:resolve_scope，rag/conversation_index.py:load_conversation_records/search，src-tauri/src/commands/conv_history.rs:ConvMetaEntry及新B正文说明。
