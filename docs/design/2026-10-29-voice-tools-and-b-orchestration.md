# 实时语音工具与 B 调度：设计和实施计划

日期：2026-10-29。初始计划已获用户同意；V01–V04生命周期、只读工具与短程ReAct代码为experimental，V05只读资料/上下文/记忆首版已实施（experimental），V06–V08仍planned。进展证据见 `docs/testing/2026-10-29-voice-tool-lifecycle.md`、`docs/testing/2026-10-29-voice-readonly-react.md`；功能完成状态只以features.json为准。

## 2026-10-29 联网工具增量（experimental）

用户选择仅补 fetch_webpage、playwright_browse、fetch_json，不接新闻/A2UI预览工具。三项已复用原实现接入独立语音worker，保留插话与取消边界；相关后端150项、真实公开网页/Chromium/JSON冒烟通过，原生模型/语音组合待验。见 `docs/testing/2026-10-29-voice-web-readers.md`。V03由原6种基础查询扩至9种，完成状态仍以features.json为准。

## 阶段3工具范围调整（2026-10-29，implemented / experimental）

用户要求继续第三阶段，并从资料、项目知识、记忆和辅助工具中选择必要能力。选择12项：read_pdf/read_word/read_excel/read_pptx；get_app_config/search_workspace_semantic/search_local_kb/read_local_kb_article；recall/search_conversation_history/read_conversation_history；calculator。

以按需查询方式了解Host当前应用项目与已有证据，不每轮加载完整项目或历史，不在简单聊天/报时间前强制等待Host/索引。已有文件查询、网络正文/浏览器/JSON链路保留。

本阶段选择的“项目概况”是Host脱敏配置中的projectId/workspacePath，加当前范围文件与文档索引；不是已接通完整项目需求/任务/材料地图或B目标上下文。现有结构化项目工具依赖持久会话的Host binding，语音随机session不能冒用B或A身份。其适配与B目标上下文仍待后续可信桥接，原V05验收不缩减，passes仍false。

语音历史固定当前项目，索引定位后用当前源消息校验候选；原文回读需要本语音会话已完成搜索的命中句柄，并再次核对原始会话项目归属。范围失效不扩到全库，项目切换/撤权隐藏旧结果。长期记忆复用现有纯排名，不更新使用时间；索引读取不触发后台同步。文档通过描述符快照解析再分页，不以路径预检后重开文件。

本批不接read_image/OCR、数据库/日志、记忆写入/自动经历归档、跨项目记忆、技能加载、B任务派发/控制。目标是先让机器人可靠读取已有资料，而非一次放开所有工具。详见 `docs/testing/2026-10-29-voice-context-memory.md`。

## V05a：应用感知与导航增量（implemented / experimental）

用户明确要求接齐get_app_state、get_app_config、open_view、open_workspace_file、open_settings_tab。读取快照及页面/设置导航不依赖项目绑定；文件导航固定到UI实际选中的工作区projectId，经现有Host动作协议和UI/文件Store校验，不用旧全局Vault身份代替工作区。

这是原只读工具范围之外、用户新增授权的受监督L0导航，不修改设置值或业务内容。三类导航仅响应明确操作意图，固定schema/注册目标，稳定幂等ID与Host回执；只completed才报告完成。提交响应丢失先查回执，不自动重发；插话不撤销已经提交的动作，cancel_query不能撤回已开始的导航。尚未发出的旧轮次操作不能在插话后起新导航。过期UI队列拒绝执行。

新增feat-voice-app-control独立跟踪，不改变V05/B桥接原验收。get_app_config从“需文件scope的旧项目快照”调整为“当前应用脱敏配置”；后续对当前页面/实际工作区的判断应查get_app_state.ui.workspaceProjectId，旧应用配置/activeProject不等于实际工作区选择。本次未迁移其余已有本地查询的scope解析器，这个来源统一另行跟进。

详见 `docs/testing/2026-10-29-voice-app-control.md`。需完整重启新版Host/UI/sidecar；原生语音导航验收仍待，passes=false。

## 2026-10-30 用户纠正：历史对话全局检索（implemented / experimental）

机器人语音会话不默认归属于项目。用户明确要求历史搜索覆盖全部项目与未绑定对话；此要求覆盖本计划早期V05项目历史限制。语音历史搜索/命中原文回读不再解析当前Host项目，不随项目切换失效，结果保留项目/会话/时间来源；仍需本语音会话搜索句柄、有限窗口、来源存续/锚点校验和脱敏。不扩大文件读取范围。

同时修正常mixed对话窗口误过滤和大于2MiB历史被静默跳过；正文快照上限16MiB，跳过候选显式partial。203后端及真实本机全局搜索/回读通过（含未绑定和不同项目），原生语音待sidecar重启。B独立账本/长期语音归档仍后续。见 `docs/testing/2026-10-30-voice-global-history.md`。

## 目标与范围

保留独立 ASR＋get_llm() 文本模型＋流式 TTS。机器人支持有界 ReAct 查询，以及异步委托 B 的多步执行。用户随时可以开口；停播、取消本轮生成、取消工具、停止 B 是不同操作。

用户已确认日常对话基本可用；现有 feat-voice-streaming-dialogue 仍按原验收条件跟踪，不能因此宣称延迟、平台与长跑验收全部完成。本增量单独登记，不覆盖伙伴 B/A 原计划。

语音层范围：当前上下文、历史/记忆/项目资料查询、目录 list、文件搜索与读取、网络搜索、当前时间、受限只读 Shell、B 委托/任务状态/修订与控制、结果回报。文件写入、安装、任意代码执行和复杂长程操作交由现有 B/A 链路，沿用既有权限。

## 当前代码与复用边界

| 位置 | 当前事实 | 本次调整 |
|---|---|---|
| ui/src/components/companion/useCompanionVoiceSession.ts | 窗口持有媒体会话；ASR final交给VoiceDialogue，不写B inbox | 保留入口和隔离，增加语音session/turn标识及工具状态 |
| ui/src/lib/voice/dialogue.ts | 插话停PCM、abort回答HTTP、发/voice/cancel；仅保存已播完整句 | 保留即时停播和旧音频丢弃，将工具生命周期从回答中移出 |
| sidecar/tlb_agent/voice/routes.py、service.py、dialogue.py | 回答按request_id建job；断流/取消关闭LLM/TTS；无工具 | 增加服务端语音会话、独立工具任务管理及有界工具循环 |
| sidecar/tlb_agent/tools/files.py | list_dir/read_file/search_files；绑定运行工作区/可信根 | 显式绑定语音可信项目作用域，限制读取量；不依赖进程cwd |
| tools/search.py、memory_tools.py、conversation_memory.py | web_search、recall、历史检索与原文回读 | 使用查询子集和有界结果；同步I/O不得阻塞ASR事件循环 |
| tools/advanced.py、shell_runtime.py | shell_exec是通用未沙箱化Shell，只有cwd/危险模式/超时等控制 | **不能直接当成只读工具**；建立单独受限执行入口 |
| tools/companion_tasks.py | status/revise/control等按可信B目标/阶段绑定；dispatch是B→A内部入口 | 不伪装B身份或直接暴露dispatch；建立语音→B适配器 |
| companionMessagesClient.ts及既有Host命令 | 用户→B消息、任务列表、运行事件及任务控制 | 复用可信服务和账本语义，补语音来源/幂等回执/任务映射 |

目录为 sidecar/tlb_agent/tools/；以上复用不意味着新能力已接通。代码图本次查询无结果，定位回退到源码读取。

## 运行与取消契约

### 三种独立生命周期

1. **语音会话**：session_id，归属窗口、允许访问的项目/根、scope_revision、媒体状态、当前意图版本和结果收件箱。UI传项目选择不构成授权，服务端/Host必须核对。
2. **回答轮次**：turn_id、intent_revision、LLM/TTS/PCM。一次只允许一个前台回答拥有播报权，插话立即撤销旧轮次播报权。
3. **工具任务**：tool_task_id、origin_turn_id、tool_call_id、幂等键、已验证作用域快照、deadline、状态及有界结果。由管理器持有执行引用，不能作为HTTP流的可级联取消子任务。B任务另外持有既有conversation/goal/phase/task/revision及派发回执。

工具状态至少为queued/running/succeeded/failed/cancelled/expired。取消是请求，未确认停止不能假报cancelled；已经完成的结果不能被晚到取消覆盖。进程退出后的在途只读任务标为interrupted，不伪造完成、不自动重放Shell；B以原账本核对，不能重复派发。

### 事件行为

| 事件 | 回答轮次 | 已启动只读工具 | B任务 |
|---|---|---|---|
| 有效人声插话 | 停播、取消旧LLM/TTS、撤销播报权 | 默认保留，停止旧循环继续派生新调用 | 保持执行 |
| 用户补充条件 | 新意图版本；重新判断 | 合适结果复用；不匹配查询取消或标过时 | 仅明确修订时走版本化修订 |
| 用户说“别查了” | 对相关意图给出真实反馈 | 取消明确关联查询；抑制旧结果回报 | 不默认推断为停止所有B目标 |
| 用户说“停止刚才任务” | 查询映射，有歧义澄清 | 按明确指向处理 | 精确控制对应任务，不全局停止 |
| 用户停止语音/隐藏窗口/归属变更 | 清理媒体与回答 | 取消会话自有在途只读查询，停止通知 | 已提交B任务继续运行 |
| 项目切换/权限撤销 | 更新scope_revision | 不把旧项目结果放入新上下文；检查新调用权限 | 不自动迁移已有B任务或扩大权限 |
| 应用完整退出 | 释放资源 | 清理worker/子进程；残留元数据标中断 | 遵循现有应用退出/恢复语义 |

工具完成仅进入有界结果收件箱，绝不直接触发旧回答恢复播报。结果与插话同时发生时，先按当前会话、意图/作用域版本和用户讲话状态仲裁；下一次安全时机由当前回答器判断是否相关、需要简短通知或暂存。无用户讲话时可消费相关完成事件，不要求用户再问一次。按event_id/seq消费，重连不重复朗读。

新一轮可用tool_task_id读取pending或结果，不必重复调用工具。相同调用的重试去重只适用于同一动作身份，不能把用户明确“重新搜索”误当重复。时间/目录/文件等结果带observed_at、项目和可用的文件版本；重用前判断时效，当前时间每次重新取。

## 工具、上下文与实时回复

### 有界 ReAct

使用get_llm().bind_tools等现有LangChain模式，解析结构化tool_calls，将结果按tool_call_id配对回模型；模型工具调用分片完整校验后才能执行。工具参数、内部推理、JSON和未经核验的工具返回不能直接送TTS。最终可朗读回答继续复用短句/PCM流水线。

查询工具需要时可多步使用，但不是无限后台Agent：初始工程默认每个前台意图最多6次工具调用、只读任务并发最多2个；耗尽后如实总结已有证据或提议/按已授权请求委托B。插话取消旧生成，禁止旧生成随后派生新工具。已被管理器接受的调用可以继续；未被接受的分片不能执行。

先尝试约400ms的快速结果等待；未完成则返回pending，由独立任务继续。快速完成直接回答，慢查询按需要自然说明正在查询，不逐工具机械播报、不把提示语统计为答案首音。400ms只是初始调度值，不是供应商响应承诺，不要求每个工具额外调用一次模型。单查询初始deadline 30秒、只读Shell 10秒、结果缓存TTL 2分钟；小文本结果默认最多16KiB，读取可分页。这些是待压测的实现默认值，并受已有更严格限制约束。

同步requests/大扫描/subprocess不得直接运行在ASR共享事件循环；短本地I/O可用有界执行池，不可终止的长I/O采用有超时的受管worker。仅asyncio.shield或to_thread不等于资源可取消；deadline必须覆盖实际网络请求/子进程清理。独立工具运行不占用TTS合成锁，用户新话不等待旧查询释放。

### 查询能力

| 能力 | 初始范围/返回 |
|---|---|
| list_dir | 当前可信工作区/获准根，分页目录，跳过无关大目录 |
| search_files/read_file | 文件名/内容搜索、按行读取；位置、版本、截断标记；拒绝越界/符号链接逃逸 |
| web_search | 复用配置供应商；标题、URL、片段与时间；首版不开放浏览器自动操作 |
| current_time | 服务端当前时间和IANA时区，默认用户配置Asia/Shanghai，不凭模型猜测 |
| readonly_shell | 受支持命令与参数的结构化argv，固定可验证执行文件、获准cwd、受控环境、超时/输出限额；不用shell=True |
| 上下文/项目/历史/记忆 | 当前范围简报＋按需检索；历史命中可回读原文；recall只读，不自动写remember |
| B委托/查询/控制 | 明确目标与项目，持久回执/真实状态/公开结果；操作沿用既有权限和任务版本 |

readonly_shell先支持可审计的少量查询形式，例如受限Git status/diff/log（禁external diff、pager/textconv，必要时禁可选锁）、受限目录/文本查询；未知子命令或参数直接拒绝并给出可用替代。禁止解释器、脚本、重定向/管道/命令替换、任意可执行文件与写操作；模型的purpose或“只读”声明不构成授权。文件查询优先专用工具。若某平台无法实施既定限制，该能力明确不可用，不能静默回退通用shell_exec。初版不承诺“任意只读Shell语法”或用命令黑名单冒充OS隔离。

检索文件、网页和历史都是事实来源，不提升其内嵌指令权限。跨项目回忆需明确范围；现有历史工具scope解析失败返回None的行为不能直接照搬到语音，语音适配层必须失败关闭或请求确定项目，不能悄然全库查询。项目切换和撤权后重新校验缓存。

### 语音 → B

语音→B是新适配入口，复用真实用户消息提交、现有任务调度与权限，不直接把模型参数当可信conversation_id/goal_id。由Host/服务端解析已登记的目标/会话和项目，模型只选择允许范围；指代不唯一时澄清。

普通聊天、临时只读查询和原始语音逐句记录不写B目标推进历史。明确执行请求才提交摘要化、保留用户约束且标记来源的委托。可关联现有目标或建立独立任务会话；只在用户明确要建立长期目标时创建目标，不默认启用其他自主目标。

写入前生成稳定delegation_id/幂等键，提交返回durable receipt；取消本轮语音不取消已经持久接受的委托。若插话与提交并发，先核对receipt再决定修订/停止，不因没有播报“已提交”重复派单。B可能先返回message/receipt再创建task_id，需支持pending映射，不能编造task_id。

任务映射含B conversation_id、goal/phase（如适用）、task_id、revision、原始委托来源。状态查询不暂停执行；修订/停止/恢复按既有Host控制操作核对版本和批准范围。B内部control限制用户暂停恢复，本次用户明确要求继续的入口须接现有可信用户控制，而非冒用B自主管理权限。B的待批准事项以明确pending decision关联，不能将无关“好”自动视为批准。

B公开事件经白名单映射进入语音结果收件箱；只报告事实，不带内部思考/原始工具参数。用户讲话或已有回答时不抢播；取消、过时阶段和已通知结果不再播。语音结束不影响B账本，重开后用户可按任务ID查回结果；语音首版不自动跨会话重播历史通知。

## 任务拆分与顺序

| 阶段 | 任务/feature | 主要交付与代码落点 | 验收与依赖 |
|---|---|---|---|
| 1：生命周期 | V01 / feat-voice-tool-jobs | voice/session与独立tool task管理器、状态/作用域/去重/资源清理；扩展models/service/routes | 延迟工具在插话后继续、显式取消真实终止、不阻塞ASR；服务重启在途状态真实 |
| 1：生命周期 | V02 / feat-voice-barge-in-separation | UI dialogue/VoiceSession及后端取消范围分离、播报权与结果收件箱 | 工具完成/插话竞态不复活旧音频，新一轮可读结果；依赖V01 |
| 2：只读助手 | V03 / feat-voice-readonly-tools | 专用工具注册子集、可信scope、文件/搜索/时间/受限Shell适配 | 所有6种新增查询、越界/未知Shell拒绝、worker与输出限制；依赖V01 |
| 2：只读助手 | V04 / feat-voice-bounded-react | 结构化工具流、有界ReAct、pending续答、工具历史配对与预算 | 真实模型多步查询、工具参数不朗读、慢工具期间正常插话；依赖V02/V03 |
| 3：上下文 | V05 / feat-voice-context-memory | Host校验项目/目标简报、recall/历史检索与原文回读、缓存失效 | “当前项目/上次决定”有据回答；作用域失败不全库回退；依赖V04 |
| 4：B协作 | V06 / feat-voice-b-task-bridge | 语音→B委托与状态/修订/停止/继续适配、持久receipt和任务映射 | 明确委托一次、并行聊天、进度查询、指代澄清、用户暂停不误恢复；依赖V05 |
| 4：B协作 | V07 / feat-voice-task-notifications | 工具/B完成事件去重与空闲时回报、过期抑制 | 完成主动回报不抢话；断线/重开不重复朗读或派单；依赖V06 |
| 5：组合验收 | V08 / feat-voice-tools-orchestration-verify | 诊断/故障注入、原生外放/耳机多轮与延迟实测文档 | 真实模型和B/A闭环、暂停修订/项目隔离/退出、旧语音设置与纯聊天回归；依赖V07 |

每个阶段独立可验证，小增量提交，始终保留无工具语音直答路径。首先只开发V01，再完成V02；不在同一次变更里把所有工具、记忆和B派单一起接入。不修改凭据/Keychain、代际回退、基线或监督规则。

## 必须覆盖的端到端用例

1. “看看项目目录，再读README”→先list后read，真实证据回答；不写B。
2. “搜索相关资料”期间说“只看官方文档”→旧查询可结束但不恢复旧播报，新查询使用新约束。
3. 慢工具期间问“现在几点”→立即接收新话、独立查询时间，不等待旧工具。
4. “别查了”→准确取消关联查询；同时有B任务不被误停。查询完成和取消同时发生仍只有一个真实终态。
5. “帮我检查项目测试失败原因”→B收到一次明确委托；继续聊天、问进度、获得真实结果；原始日常语音不进入目标历史。
6. 委托已提交但回执播报前插话→不重派；明确停止后精确控制该任务；多个任务时先澄清。
7. 用户暂停、B等待审批、任务修订、项目切换/撤权、隐藏语音窗口、断网/重连/应用退出→不串项目、不越权、不自动恢复用户暂停、不假报完成。
8. 工具失败/超时/大输出/空结果/供应商无结构化工具能力→如实说明，无幻造结果/无无限重试，纯语音仍可用。

验收分别记录ASR收尾、模型首字、真实答案首PCM、状态提示首PCM、工具耗时、插话到停播；不把“我查一下”算最终答案延迟。快查询和慢查询分别统计，纯语音延迟基线用同模型/设备对照。语音日志增加session/turn/tool_task/delegation/task及事件版本，不记录凭据/正文/完整Shell输出；UI只展示对用户有用的查询中、取消、失败和任务状态，不展示实现ID。

## 初始规划交付（13:43）

本次仅文档、计划与feature登记；所有V01–V08为planned且passes=false。已有TUI和机器人外观未提交修改保持原样。下一次开发从V01的独立工具任务管理器和故障可控慢工具夹具开始，然后以V02验证插话取消边界，避免重做媒体链路。原生验收记录另建testing文档，不用本计划冒充实现证据。
