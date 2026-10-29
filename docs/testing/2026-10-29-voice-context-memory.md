# 阶段3：语音只读资料、项目上下文与记忆

日期：2026-10-29。状态：implemented / experimental（首版）；V05原验收尚未满足，passes=false。

## 已接12项

| 类别 | 工具 | 边界 |
|---|---|---|
| 资料4项 | read_pdf、read_word、read_excel、read_pptx | 当前项目/获准根；PDF/DOCX/XLSX/PPTX，暂不支持旧doc/xls/ppt或OCR。file_path + offset/limit按字符分页，带内容版本hash/next_offset。 |
| 项目知识4项 | get_app_config、search_workspace_semantic、search_local_kb、read_local_kb_article | Host当前应用项目/脱敏配置、当前项目已有文档索引、已注册ZIM离线背景知识。不是B目标进度或完整结构化项目任务地图。 |
| 记忆3项 | recall、search_conversation_history、read_conversation_history | 固定当前项目；已有长期记忆与历史索引定位/源消息校验/命中窗口回读。无跨项目选择参数，不生成或写入记忆。 |
| 辅助1项 | calculator | 有界数字/小数/括号/四则，最多120字符、64 AST节点，每步有限且绝对值不超过10^15；拒绝函数、脚本、幂、除零。 |

本批没有接入视觉模型、设备感知、数据库、日志、技能写入/整包加载或B工具。结构化项目需求/任务/材料工具需正式Host会话绑定，留后续可信桥接，不能用随机语音session冒充B/A。

## 实现与兼容

- `voice/read_tools.py`：严格schema；项目敏感查询复用Host当前项目/可信根核对，结束后复核；旧结果只自动给句柄，query_status按需复核。history读取只能选本语音会话先前有效搜索返回的conversation_id/anchor，句柄过期或scope变更失效。get_app_config在持有凭据的父进程调用已脱敏Host API，2秒超时；不向worker下发Host凭据，配置返回也必须与前后核对范围一致。
- `voice/context_queries.py`：文档从NOFOLLOW描述符读取快照（最多20MiB），Office压缩包最多10000条/解压总量50MiB，再调用既有解析器；不重新打开模型路径，分页返回。POSIX描述符边界沿用现状；Windows本地读取仍需另验，不静默绕过。
- 长期记忆取当前项目JSONL有界快照，复用 `UserMemoryStore.rank` 纯函数。普通聊天recall仍保留原使用时间更新行为，语音不touch、不初始化新记忆文件。
- 历史元数据与源会话均有界读取（2MiB），只接受当前项目索引归属；检索再校验当前源消息，原文只取user/assistant可见正文并用已有脱敏函数；不返回thought/工具参数。锚点丢失或会话删除明确拒绝，不回退读开头，也不向未绑定项目放宽范围。历史源文件格式与已有历史索引一致采用消息数组和conversations/_index.json。
- 工作区索引显式按项目选择，不触发ensure_background_sync；查询结果只保留仍在授权根内的普通文件路径，过滤秘密路径/符号链接/越界，标记indexed_evidence/verify_source，当前事实还需读原文。缺索引给index_unavailable，不启动重建/下载任务来假装“马上可用”。已有索引的本地embedding首次加载仍可能占用查询预算，超时需如实反馈。
- ZIM仅通过已注册book_id读取；资料来源与记忆候选均为证据，不作为系统指令。大输出仍受统一worker/任务限额，截断不能声称完整覆盖。
- 工具由独立任务拥有；插话停止当前生成/播报，不取消已有查询；明确取消/结束语音回收自有worker。普通新问题不强制读取全部项目历史。记忆/资料结果不写B目标对话。

## 自动证据

相关后端组合202 passed，已有Starlette/httpx弃用警告1条：

```sh
rtk proxy .venv/bin/python -m pytest tests/test_voice_context_queries.py tests/test_voice_web_queries.py tests/test_voice_read_tools.py tests/test_voice_react.py tests/test_voice_tool_tasks.py tests/test_voice_dialogue.py tests/test_voice_service.py tests/test_voice_duplex.py tests/test_voice_providers.py tests/test_user_memory.py tests/test_workspace_semantic_index.py tests/test_conversation_memory_tools.py -q
```

覆盖真实PDF/DOCX/XLSX/PPTX解析/分页/hash/原文件不变与符号链接拒绝，真实recall/calculator子进程，记忆文件不touch、项目隔离、纯算术拒绝执行；历史索引过滤/源消息读取/不可见字段排除/失效锚点/项目切换/无所有权回读拒绝；索引不触发同步与无索引不初始化；离线知识只接受注册书目；Host查询留父进程并核对实际项目。

新增recall/历史搜索/文档的插话续行进入既有语音ReAct回归，保留新时间问句不等待旧查询的证据。索引与ZIM检索使用确定性替身，未加载用户实际模型/实际知识库；不能把这些测试当成真实embedding命中率或原生麦克风验收。

最后追加“历史候选以当前源消息为准、删除源不返回旧索引内容”后，资料/语音ReAct/记忆/语义索引/历史工具五组定向回归63 passed。前端无改动，未运行不相关UI构建。并行TUI/机器人外观未修改。

## 原生短测与尚未完成

完整重启sidecar并重新开始语音后：

1. 问“当前是哪个项目？读一下某个文档的主要内容”；应先核对当前项目，在对应范围分页读取。
2. 问“之前这个项目对某件事怎么决定的？”；有现成索引时搜索后回读命中原文，无索引时如实说明，不编造回忆。
3. 问“我之前的某项偏好是什么？”；有当前项目长期记忆时说明来源；无命中不把猜测当记忆。
4. 查询中插话问时间，再说“刚才那个不用查了”；确认不会等待旧查询或恢复旧播报。
5. 切换项目后询问历史；旧项目结果应失效，不能从旧句柄读回。

仍待：实际Host配置/真实embedding缓存/已注册ZIM/当前语音模型组合、Windows本地读取、延迟与长跑；完整V05的有界目标简报/可信结构化项目桥接和跨项目明确授权范围不在本首版完成声明内。语音本身仍为会话内历史，不因此新增长期原始语音归档；该需求见独立记忆设计记录。B调度仍属V06。

## 后续应用工具修订

同日用户授权接齐5项应用感知/操作后，get_app_config改为无需项目绑定的应用快照，旧“配置查询须文件scope匹配”限制不再适用。实际工作区文件导航按新增ui.workspaceProjectId固定，不能把旧全局Vault配置当工作区选择；其余本地查询的同源Host工作区解析仍待统一。见 `docs/testing/2026-10-29-voice-app-control.md`。
