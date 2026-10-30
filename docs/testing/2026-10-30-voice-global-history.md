# 语音历史默认全项目（含未绑定）修复

日期：2026-10-30。状态：implemented / experimental；本轮BUILD/FIX，features passes保持原值。

## 用户纠正与最终行为

用户明确指出：机器人语音会话没有“当前项目”，历史对话应查全部项目，包括未绑定对话。此要求覆盖此前语音V05“历史只查当前项目、切换项目失效”的临时限制。

- search_conversation_history/read_conversation_history独立为GLOBAL_HISTORY_TOOLS，不依赖Host、当前项目、工作区根或B窗口身份。worker不传项目ID/根，向基础索引明确传project_scope=None。
- 元数据允许已登记的各项目、未绑定、归档对话；安全会话ID接受字母数字/下划线/横线/冒号，不接受文件路径段。结果带scope=all_projects、会话/项目/owner/时间来源，未绑定project_id=null；索引旧project标签不作为排除条件，项目来源以当前元数据为准。
- 原文仍需本语音会话有效搜索返回的conversation_id/anchor句柄；句柄受当前会话所有权/TTL约束。项目切换不撤销全局历史结果，其他会话不能借用句柄；注销/停止语音仍清理自有查询。
- 继续核对当前源文件与消息锚点，删除/变化不靠旧摘要冒充原文，只返回脱敏的可见user/assistant正文。全局历史不是任意文件读取权限。

## 实测发现并一并修复的空结果原因

正常索引窗口通过chunk_conversation将user与assistant合并，speaker="mixed"。旧语音层只接受单一角色标签，误删正常对话候选。真实索引测试的5个候选中，4个有可读源和有效可见锚点却因mixed被过滤；另1个超过旧2MiB源文件上限。

已允许mixed窗口，仍以实际可见源锚点核验。历史正文快照单独提高至16MiB（元数据仍2MiB），解决含大型工具记录的正常历史被拒；输出窗口/任务预算保持有界，不返回内部工具字段。超过上限/原文不可用/锚点变化等跳过计入partial和skipped_candidates，不能再把跳过或空结果表述成“用户没有历史”。

这不改普通聊天的按项目检索API，也不声称修复该API中“全库top-k后项目过滤”的一般问题；语音全局路径已不再做该项目过滤。

## 验证

后端203 passed，已有Starlette/httpx弃用警告1条：

```sh
rtk proxy .venv/bin/python -m pytest tests/test_voice_context_queries.py tests/test_voice_react.py tests/test_voice_read_tools.py tests/test_voice_tool_tasks.py tests/test_voice_web_queries.py tests/test_voice_app_tools.py tests/test_voice_dialogue.py tests/test_voice_service.py tests/test_voice_duplex.py tests/test_voice_providers.py tests/test_conversation_memory_tools.py -q
```

覆盖无Host/无项目查询、不同项目和未绑定的搜索/回读及来源、项目切换后句柄可用、其他语音会话/未命中/过期句柄拒绝、真实chunk_conversation生成mixed窗口兼容、超过2MiB含工具消息正文仍只回可见消息、超过16MiB明确标记partial、现有文件权限与应用操作回归。

真实开发数据根只读冒烟，使用已缓存本地embedding、worker禁用HF联网，不重建或同步索引，不修改历史：

- 修前查询“你好”：ok=true但hits=0。
- 修后同一查询：ok=true，scope=all_projects，hits=5，unbound_hits=1，distinct_project_sources=3（两个绑定项目加未绑定），partial=false。
- 从返回候选选一个实际锚点回读：成功返回2条可见user/assistant消息。工具输出仅记录聚合计数，不输出用户正文或完整会话ID。

运行中的应用仍需重启sidecar并重新开始语音，让新schema/提示生效；真实语音模型是否按指代正确召回仍需短测。本轮未改Host/UI，无需为此重新编译它们。

## 范围没有扩大的部分

目录/文件/项目资料/受限Shell仍遵守原可信范围；recall长期偏好存储仍是独立按项目工具，不能用其无范围/无命中代替全局历史搜索。B新版独立账本仍未接入，当前“全项目”指已有conversations JSON历史及其索引，不能宣称全部B内部运行记录已覆盖；实时语音长期自动归档仍后续。未动并行上下文用量/模型目录/机器人外观修改。
