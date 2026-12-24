# 产品方向与 Backlog

## 产品方向

Trilobite 面向需要长期推进研究、工程和知识工作的用户，解决传统 Agent 只能由消息触发、对话结束即停止的问题，使其能够持续感知真实环境、形成有边界的内生目标、跨时间继续并根据结果适应。

成功不是模型调用次数增加，而是主动探索能产生可追溯的新证据、推进长期目标，同时保持较低的无效打扰率和可控的资源消耗。

明确不做：无目标互联网漫游、用 LLM 自言自语模拟自主、Generation 0 引入 SNN、让被进化的 Agent 修改监督器/凭据/评测基线/回退与不可逆授权边界、为去除旧命名一次性重写 UI。

## 当前 Sprint

- [2026-11-22] [用户授权·BUILD/VERIFY] 继续图核心原计划验证并尽快形成实际应用实例；用户选择软件依赖/环境兼容性。实施E3c-D固定权重新开发诊断和真实包元数据最小链路；不改包环境、不接LLM/产品、不把演示当领域学习或应用准入。

- [2026-10-27] [用户授权·implemented] 允许文件修改的用户目标恢复直接开发，不再将常规UI/Python逐文件强制提案/隔离审批；自动归档旧技术待办但保留拒绝/暂缓和停止状态。系统默认自身改进与宿主/监督保护区继续原边界。实际TUI目标续测待完整重启并单独启用，见 `docs/testing/2026-10-27-companion-user-development-writes.md`，features不变。
- 2026-10-25按用户确认的五阶段计划交付第一阶段代码：复用R01，新增R02查询并核对C01–C04，R03补停止/修订/在途结果/重启不重放（experimental）。第一阶段进入原生短测，第二阶段R04/R05首版已交付，原生闭环待验收；旧C05/I02完整边界及真机验收仍保留false。见 `docs/design/2026-10-25-companion-replanned-delivery.md`。
- 伙伴三方对话与三列工作台于 2026-10-19 重新启动；2026-10-21 用户将 B 长期自主欲望提前纳入本期，覆盖此前“延期”决定。C01–C07 与新增欲望运行项并行跟踪，以 `.harness/state/features.json` 为准；设计见 `docs/design/2026-10-19-companion-three-party-rebaseline.md`、`docs/design/2026-10-21-companion-desire-runtime.md`。
- 上一浏览器 Sprint 尚未收口：H1–H5 及相关实验功能的 `passes=false` 不因焦点切换而改变；真模型、原生窗口、真实站点及 Windows 验收独立跟进。见 `docs/design/2026-10-14-headed-browser-implementation-plan.md` 与 `.harness/state/current-sprint.md` 的交接记录。
- 上一 Windows Sprint 尚未收口：四项 P0 及路径/搜索编码/下载/实际环境/文件链接已实施；原生组合 385、前端 27 与 TypeScript 通过。真实相机/主伙伴窗口/DPI/macOS/Tauri/干净机器证据待补；TikZ/LaTeX、视频与共享 Hook 延期且 Hook 保持原样。原计划见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`，证据见 `docs/testing/2026-09-29-windows-tools-p1.md`。

## 优先优化（Next，2026-09-16 起）

> **已排入当前 Sprint（2026-09-16），优先级高于剩余 `feat-proc-*` 功能项。** 定位重定后的一组"先修正确性/连续性，再继续堆功能"的优化项；追踪 id 为 `feat-opt-*`（见 `.harness/state/features.json`）。

**P0（正确性/体验，先做）**

1. **运行输出抖动/重复渲染（已定位，用户可见）** — 证据：会话事件账本 `<数据根>/trilobite-chat/runs.db` 中 token/thought 事件**干净无重复**（抽查 14:32/14:21 两次运行，无连续重复 chunk，也无截图中 `NoNoNo`/`comLogTab comLogTab` 等乱码），说明侧车输出正常，异常在 UI 侧。触发链：`AgentPanel` 挂载时 `restoreChatRuns`（`AgentPanel.tsx:308`）在 Vite HMR 热更新 / React 重挂时再次执行；`reconnectChatRun` 以 `after_seq=0` 重放全部事件（`chatRunClient.ts:575`）且**不清空**已渲染消息；`consumeRunStream` 又**不按 `seq` 去重**（`chatRunClient.ts:370`）；旧 consume 循环未 abort，`activeRuns` 被覆盖（`chatRunClient.ts:556`）→ 两个消费者并发追加/重放 → 乱码式重复文字 + 重复工具块（UI 日志佐证：14:37:38 HMR 热更新了 `AgentPanel` 等组件）。修复：① 客户端按 `seq` 去重（每 run 维护 lastSeq，忽略 `<= lastSeq`）；② 重连前重置目标消息或用 lastSeq 增量续传；③ `restoreChatRuns`/`reconnectChatRun` 对已在 `activeRuns` 的 run 跳过并 abort 旧 controller；④ 挂载效果幂等，防 StrictMode/HMR 二次触发；⑤ 补前端回归测试（重连/HMR 不重复）。

2. **跨回合工具调用历史与结果进入上下文** — 见 `.harness/registry/decisions/2026-09-16-tool-history-in-context.md`。当前 `toSidecarChatHistory`（`convStorage.ts:41-73`）剥离 `toolCalls/blocks`，模型跨回合丢失工具轨迹与结果，导致重复读取/重复执行、证据链断裂（与 P0-1 同源）。范围：`ChatMessage` 扩展支持 assistant `tool_calls` + `role=tool`；有界化（近 N 回合原文 + 更早摘要，单条上限/总预算）；`_maybe_compress` 感知 tool 消息；保持调用/结果配对；反转 `convStorage.test.ts:123`。

3. **项目规则/仓库上下文按会话缓存，只全量注入一次** — `research_agent.py:2174-2194` 每轮重新发现 `AGENTS.md` 并重跑 repo 探测、重播 `project_instructions_loaded`/`repo_status`；因 system prompt 不入历史，规则每轮像"新会话"出现，诱发对 `.harness` 协议文件的重复读取。修复：按 session 缓存渲染块 + 内容 hash，未变化时后续轮只注入"已加载"摘要，事件仅在首轮/变化时广播。

**P1（依赖/后续）**

4. 把 P0-2/P0-3 合并为同一个「会话上下文装配」增量：统一会话级上下文（项目规则、仓库快照、工具轨迹）与有界预算。

**验收**：一次真实长任务对话中，跨回合不重复读取同一文件；运行过程中（含 HMR/重连）文字与工具块不重复、不抖动；单对话的项目规则/仓库上下文只全量注入一次。

## 待评估

- [2026-12-24] [用户·FIX/implemented] 按用户指定项目的X-Bot页面浮动机器人（AIAvatar/useAIState）改进语音主动搭话：开朗、古灵精怪，轮换脑洞/轻吐槽/小选择等新切口，最近对话用于避重，不持续续写上一句或旧任务。0.4.167→0.4.168主动请求统一无工具闲聊，不把自发发言计作用户互动；原10秒/90秒收尾/最多两次和夜间边界保留。676语音回归通过/2跳过、最终85定向/56前端及版本检查通过；真实模型自然度待重载复测，features不变。见 `docs/testing/2026-12-24-voice-proactive-topics.md`。

- [2026-12-24] [用户·FIX/implemented] 机器人增加轻微身体漂移、间歇转向/侧倾/上浮、手臂随动及倾听/思考/说话姿态，0.4.166→0.4.167；保持造型、原生窗口与对话布局。菜单/按下/影片收稳，头部/减少动态/隐藏及90/180秒休息保留。544项前端回归、类型与真实WebGL组件检查通过，原生观感待加载确认；features不变。见 `docs/testing/2026-12-24-robot-body-motion.md`。

- [2026-12-24] [用户·FIX/implemented] 语音工具请求先播一句具体承接话，普通问答直接回答；0.4.165→0.4.166新增同模型轻量首答，播放确认后才装配完整执行上下文，保留插话/分工与原工具证据。“整理下一步”改为“准备回复”。690项语音回归通过、2跳过，真实供应商/麦克风延迟待加载复测；features不变。见 `docs/testing/2026-12-24-voice-first-response.md`。

- [2026-12-23] [用户·FIX/implemented] 顶部“应用”菜单补人机协作终端，并按最新要求改为浏览器/终端双列图标平铺，移除侧栏/查看菜单重复入口；0.4.164→0.4.165。明暗预览与键盘/点击路由检查通过，独立窗口沿用既有开窗命令；不改变功能验收状态。

- [2026-12-23] [用户授权·PLAN→BUILD] 浏览器之后的第二个协作应用：独立窗口的本地/SSH 图形终端、保存连接、多 Tab、用户与 Agent 共用会话，追求 GPU 加速；SFTP 目录树与上传下载后排。用户确认方案并明确终端不放 Agent 聊天，对话统一走主智能体界面；两窗口界面独立，通过明确 session_id 的工具桥协作。采用 Tauri/React + xterm.js WebGL + Rust/portable-pty/russh，已交付apps目录迁移及本地终端/窗口/工具适配首版（experimental），下一步T03 SSH与保存连接，SFTP后排。计划见 `docs/design/2026-12-23-collaborative-terminal-plan.md`。

- [2026-12-23] [VERIFY] 0.4.161加载后的微信仍缺图：原图无聊天区，获录屏授权的独立CUA主窗口白图而设置页正常，倾向微信主窗口共享/捕获限制，具体开关未确认；停滞保护生效。另有path_outside_scope后复制/换路径尝试浪费步骤，未扩大授权。见 `docs/testing/2026-12-23-voice-wechat-loop-audit.md`。

- [2026-12-23] [VERIFY] 微信发消息卡在找窗口/反复识屏：MCP激活后恢复Trilobite焦点；桌面截图无微信、窗口截图全黑，未见文字输入/发送。用户授权FIX implemented（0.4.160→0.4.161）：MCP/Host不主动切回焦点、空图拒绝与明确回执、语音第三次同画面停止；689通过/2跳过，实机仅激活保持焦点通过。微信窗口截图仍不可用，真实完整发送待加载验收。见 `docs/testing/2026-12-23-voice-wechat-loop-audit.md`。

- [2026-12-20] [用户·DESIGN/proposed] 网状互联网优先研究按稳定节点标识查找无公网 IP 的终端，入网和查找均无单一指定运营方。暂缓内容检索、推荐及交易讨论。见 `.harness/registry/decisions/2026-12-20.md`。

- [2026-12-19] [用户·FIX·implemented] 恢复机器人空闲随机表情，覆盖此前空闲仅由情绪驱动要求。0.4.158→0.4.159每实例18清醒眼型打散、4–7秒切换且连续不重复，静止悬停/开麦无声也可变化；真实交流/情绪/告警、90/180秒休息及减少动态优先。538前端回归、TS/生产构建/版本及WebGL预览通过；原生待验，既有feature验收口径更新、passes仍false。见 `docs/testing/2026-12-19-robot-idle-expressions.md`。

- [2026-12-18] [用户·DESIGN·proposed] 让 Agent 从已验证的执行轨迹学会重复工作。以新订单 Excel 导入现有采购订单表为例，评估参数化程序、向量召回与小模型增量学习。先验证正常批次零大模型调用、重跑无新增和异常处理。仅方案，未接触业务文件或启用执行。见 `.harness/registry/decisions/2026-12-18.md`。

- [2026-12-16] [用户授权·BUILD/VERIFY·experimental] 0.4.158落实语音前台/B分流：常驻委托、同模型语义判断、普通多步复核和互动模式豁免、来源交接及提交后防重复执行；657后端/57前端和最终53定向通过，真实模型分工与麦克风待验。见 `docs/testing/2026-12-16-voice-b-routing.md`。

- [2026-12-16] [用户·BUILD/VERIFY] 用户确认观察命中流程已跑通，要求提醒结合语音上下文并消除重复手动操作，以机器人旁的小窗观察。0.4.157 实现实验接入，自动模式按请求时长及三秒限速计算上限，独立预览持有采集；实机位置、播报和关闭行为待验。

- [2026-12-16] [用户·FIX/VERIFY] 持续观察大预览闪烁，摄像头微小变化触发过多，云端比较慢且“拿起手机”未提醒。0.4.156 已修复渲染换帧方式，分离摄像头门限，接入 Jev 单帧判断、首帧检查及请求限速，模拟闭环通过；仍待真实手机拿起、放下、重复提醒和曝光场景验收。未采集或外发用户的新画面。

- [2026-12-15] [用户·DESIGN/proposed] 探索终端作为信息源的网状互联网。陌生人能否跨应用查找信息、联系来源并持续订阅，同时避免一家平台掌握收录、排序和通信入口？独立构想，尚未决定接入 Trilobite。见 `.harness/registry/decisions/2026-12-15.md`。

- [2026-12-15] [VERIFY] 语音收到“盯主窗口当前任务，完成后提醒”时实际只调用单次识屏和日程，未接入独立观察。语音承诺当天两个时刻，日程实际按天执行两次。后续应绑定具体会话与运行核验完成状态，区分完成、失败、取消和待审批；外部画面才走经授权的观察。用实际下一触发时刻校验口头承诺，无法满足时说明缺口。

- [2026-12-15] [用户·BUILD] 已启动持续观察第一阶段，采集来源要允许窗口、整屏、摄像头及其他监控视频流。前三种已提供单路实验入口。后续按授权来源 ID 接入视频流，单独处理解码、凭据、断流与重新授权，当前不支持直接输入 RTSP 地址。见 `feat-observe-capture`。

- [2026-12-14] [用户·PLAN/proposed] 认可持续观察与实时交互融合方向，倾向先稳定持续观察。提案分为单窗口观察、普通语音共存与只读工具、显式实时协作、按任务可选自动进入四批。每步单独演示和验收，具体清单、数字和切换默认值待定，尚未排期或实施 → `docs/design/2026-12-14-observation-and-voice-plan.md`。

- [2026-12-14] [用户澄清·DESIGN/proposed] 伙伴边看桌面或摄像头边听语音与环境声，由同一模型发起工具调用，结合回执和操作后新画面继续 ReAct。建议先对照千问与豆包，海外对照 Gemini Live。独立验收静默触发、慢工具期间改口及第二次调用。仅设计，未采集、接入或操作设备 → `.harness/registry/decisions/2026-12-14.md`。

- [2026-12-10] [用户要求·FIX·已回滚] 撤回本轮上下文压缩系列实现（c6733452、7e736ad8、273b6611、1991458f），21项代码/测试路径逐项恢复到1321b406基线，即0.4.147时期机制。移除本轮新增分块/并行/128K执行预算/持久检查点等联动；聊天原文与现有数据库保留，不自动恢复该方案。253后端/29前端/TS/版本/差异通过，应用交付版本0.4.151→0.4.152仅用于记录回滚，features不变。见 `docs/testing/2026-12-10-context-compaction-rollback.md`。

- [2026-12-10] [用户·VERIFY→FIX·已回滚] 主Agent上下文压缩完整链路复审，0.4.150→0.4.151：完整因果前缀/当前问句校验、图片版本及恢复前识别、截断/工具调用摘要拒收、归档开销及检查点裁剪保护、短旧快照防倒退、永久删除清理/在途屏障、摘要usage和调用阶段计量。323后端/31前端/2项Tauri清理测试/TS/版本/差异通过；真实模型语义保真、原生重启和长期容量独立待验，features不变。见 `docs/testing/2026-12-10-context-compaction-full-audit.md`。

- [2026-12-10] [用户反馈·FIX·已回滚] 小上下文反复压缩：31.8K为上一轮用量，新轮重建约156K；实查旧检查点仅工具输出滑动省略造成指纹变化。0.4.149→0.4.150固定逐消息有界工具预览、压缩前无计费副作用的本轮输入估算，继续严格编辑失效。连续8轮带工具对话复用且真实修改会重建；227后端/30前端/TS/版本/差异通过。需前端与sidecar同载，旧格式首次可能重建；真实跨轮待验，features不变。见 `docs/testing/2026-12-10-agent-context-compaction.md`。

- [2026-12-10] [用户反馈·FIX·已回滚] 历史压缩明显变慢：现场14:33整理后数分钟无进度，0.4.148串行分块/逐对合并并沿用主任务思考。0.4.148→0.4.149：摘要专用auto/2048、较大块/最多三路并行/预算内一次合并、60秒总超时与失败取消清理、真实阶段进度和保留原文继续。226回归及实际适配器载荷/版本/差异通过；真实网关延迟待加载验收，未中断旧任务，features不变。见 `docs/testing/2026-12-10-agent-context-compaction.md`。

- [2026-12-10] [用户授权·FIX·已回滚] 主Agent上下文优化，0.4.147→0.4.148：50%/128K执行预算、历史thought不跨轮回放、全文分块任务状态摘要、作用域隔离的原文回读与指纹校验持久检查点、长工具回合重新整理及完成证据复核有界停止。221定向回归和版本/差异通过；同历史离线估算482920→86264（不含动态system/schema/视觉）。原生同模型长任务成功率待加载验收，features不变。见 `docs/testing/2026-12-10-agent-context-compaction.md`。

- [2026-12-10] [用户·VERIFY/proposed] 长上下文执行可靠性：截图取消轮供应商输入394599 tokens、零工具且未摘要/裁剪；70%大窗口阈值缺少执行预算，历史thought全量回放、400字符→300字摘要及跨轮checkpoint缺失需整体评估。建议预算上限/结构化状态与回读/摘要跨轮复用/停滞证据复核，候选阈值须真实对照；仅审查，版本/features不变。见 `.harness/registry/sessions/2026-12-10-1324.md`。

- [2026-12-10] [用户·FIX·implemented] 无人互动仍笑眼/眨眼：静止悬停挡住休息，0.4.144又将被动listening当持续交流。0.4.146→0.4.147改为思考/播报/实际VAD发言保持清醒，开麦无声与静止悬停允许90秒困倦/180秒睡眠；补三入口发言/输入唤醒与睡眠灯带同步。新增真实组件计时/再唤醒测试，526前端回归通过，原生待加载验收，features不变。见 `docs/testing/2026-12-09-voice-robot-expression-audit.md`。

- [2026-12-09] [用户·VERIFY→FIX·implemented] 语音问深圳天气却复述Codex智商任务：现场新问句正确落库、同轮生成旧报告且无新工具；0.4.145将全部历史工具回执接在最新用户后。0.4.145→0.4.146 按request_id区分历史/本轮，历史资料排在最新问题前，仅本轮真实回执排在后，MCP晚到结果固定原轮次，保留全文及窗口压缩；新增跨话题/纠正/停止/晚到/摘要索引回归。原生语义组合待加载验收，features不变。见 `docs/testing/2026-12-09-voice-context-turn-order.md`。

- [2026-12-09] [用户·VERIFY] 语音MCP操作Codex反复失败而主Agent可完成：三轮31次目录/9次调用全失败、11次识屏约392秒。服务日志确认pid=0两次、应用名Codex发现失败两次及点击缺目标一次；另3次本地参数拒绝和1次引用无效。主Agent用真实PID/辅助功能树完成新聊天提问并读回回答。离线确认语音MCP定义三批折叠后无法回读、随机tool_ref破坏重复签名且成功空目录不计停滞。仅诊断，修复proposed，版本/features不变。见 `docs/testing/2026-12-09-voice-mcp-codex-audit.md`。 后续用户授权FIX implemented（0.4.144→0.4.145）：取消按三批/字符固定折叠及会话内淘汰，跨发言保留完整原文；约70%模型窗口才安全摘要，保留契约/在途与未知回执及原文回读。MCP原生schema按需绑定、稳定引用、真实应用PID/路径、参数预检与归一化重复检测，插话晚到回执保留且不重发。自动化及真实只读应用发现见同文，原生语音组合待加载验收，features不变。

- [2026-12-09] [用户·VERIFY] 语音机器人说话持续闭眼：已复现speaking被90秒困倦/180秒睡眠覆盖，语音未刷新机器人休息计时；speaking又主要压成happy/curious，happy为闭合笑眼。情绪快照链存在，但内容主要为用户态度、非当前回复逐句表情。33既有回归通过，9组当前函数探针确认；原生现场具体眼型未取证。后续用户授权FIX implemented（0.4.143→0.4.144）：语音压过休息并刷新计时、普通播报睁眼且保留情绪差异，补普通挂件/标题栏emotion漏传，已有逐句语气跟随PCM边界/取消清理。519前端回归/TS/生产构建通过，原生观感待验；features不变。见 `docs/testing/2026-12-09-voice-robot-expression-audit.md`。

- [2026-12-08] [用户·VERIFY] 模型opencode/deepseek-v4.1-flash提示缺少API Key：开发配置保留opencode及voice_doubao配置标记，但2026-12-08 21:16侧车启动has_api_key=False。提示来自本地get_llm配置检查，尚未请求供应商，不能视为过期证据。Keychain read_json将读取错误吞为空表，load_all_keys可缓存空结果；真实凭据缺失/钥匙串访问失败/启动缓存的具体原因待确认。本轮只诊断，未改凭据或运行代码，版本/features不变。
- [2026-12-07] [用户·VERIFY/proposed] Windows 功能适配全路径审查：通用 Shell/文件工具已有适配；新增语音安全文件与Office/PDF读取仍POSIX专属，本地语音默认解释器为bin/python，日程Shell固定/bin/sh且无Windows进程树清理；另确认系统文件粘贴、源码隔离评测、资源/硬件探测、TUI SIGKILL、Rust有根路径契约及版本校验CRLF误报缺口。CEF已有Windows宿主但文件选择和打包未补齐，设备/Node/WebView2/干净安装仍待验。14定向通过、2环境阻塞、1POSIX跳过及原生小探针；仅审查记录，未修runtime/features/版本。建议先语音文件/本地语音/日程，再桌面交互与受管评测，原延期Hook/媒体保持。见 `docs/testing/2026-12-07-windows-adaptation-audit.md`。

- [2026-12-03] [用户·VERIFY→FIX·implemented] 语音项目近音澄清与选择题：0.4.142→0.4.143。用户Trilobite被转写为Trial by，机器人反复列项目并混用旧PPT；增加语音近音/自我修正提示，query无命中附独立真实候选页，歧义才做简短是非/编号选择，短答仅接最近未答闭合问题，不新增读取/项目审批。修项目不一致预检查未提交却被查询成unknown、导航后无法首次打开；未知真实提交仍不盲重发。610语音/56前端与TS/版本/生产构建通过，原生ASR/模型组合待验，features不变。见 `docs/testing/2026-12-03-voice-spoken-project-clarification.md`。

- [2026-12-03] [用户授权·BUILD/FIX·implemented] 总体优化语音ReAct并增加执行前短回复：0.4.141→0.4.142。复用播放确认做工具前承接，失败/插话不启动本批工具；上限28→40，跨发言恢复工具、保留文档操作能力，恢复最多24条代表性回执及文件参数/内容元数据，修附件system覆盖、最近已播历史/中断标记和语音项目与工作区匹配。605语音/31前端、TS/版本/生产构建通过，原生组合验收及完整持久任务checkpoint仍待验证，features不变。见 `docs/testing/2026-12-03-voice-react-optimization.md`。

- [2026-12-03] [用户·VERIFY/proposed] 总体审查语音ReAct能力否认与跨轮遗忘：现场只加载files便否认打开能力，app→files卸载document_control；离线复现每轮工具重置、仅最后6任务恢复且文件元数据缺失、上游附件system被覆盖。20条/2000字符文字历史与120秒结果缓存无法替代任务证据索引，语音文件根与UI工作区也需关联核对。建议统一上下文装配、能力目录与任务工具保留、会话证据索引及文档/播放checkpoint；18定向回归通过，本轮只审查，版本0.4.141/features不变。见 `docs/testing/2026-12-03-voice-react-integration-audit.md`。

- [2026-12-03] [用户·VERIFY→FIX·implemented] 语音讲PPT请求31工具中25次读取同一讲稿；原回执正文非空，未进入导航/播报。三批上下文折叠及自动终态追加批次丢失讲稿，索引缺少分页/非空证据。0.4.140→0.4.141 原位更新任务、预算内保留正文、保存游标并清除失效项目结果；同时修复已完成next被复用及重挂载后查询旧失败回执。真实讲稿复现0/3→3/3片段，598语音回归及生产构建通过；原生组合仍待重启验收，features不变。见 `docs/testing/2026-12-03-voice-file-context.md`。

- [2026-12-02] [用户·VERIFY→FIX] 项目选择被额外 switch_not_requested 关键词门槛误拒；用户“在Trilobite项目里”后仍在公司资料查 output，不存在目录又被泛化为 query_failed。用户明确项目/目录/读取免额外授权，危险命令/代码沿用统一智能体审核。0.4.139→0.4.140 移除该额外门槛并细分文件系统错误；50定向回归与真实两根目录/PPT读取通过，完整结果见 `docs/testing/2026-12-02-voice-project-scope.md`，features不变。

- [2026-12-02] [VERIFY→FIX·implemented] 语音 ReAct 打开PPT无进展循环：21:28请求跑40模型轮、21搜索/7失败读取，无打开文件任务。28工具上限只追加导致 app.open_workspace_file 永久缺席；无重复结果检测，外层任务结束又误标操作成功。0.4.138→0.4.139 显式换包腾位、保住回读、相同文件操作/结果3次停止、真实回执状态与原工具卡终态回填。完整语音579/前端7、TypeScript/版本/生产构建通过；真实模型/麦克风/原生组合待重启验收，features不变。见 `docs/testing/2026-12-02-voice-react-progress.md`。

- [2026-12-02] [VERIFY→FIX·implemented] 语音工作区 PPT 无法翻页/演讲：PPTX 3.1.2 未实现通用 page provider，已有补丁误取私有 slideCount 且未穿透 Shadow DOM；导航失败连解释播报也被拦。0.4.137→0.4.138 接入真实放映/页号和文字回执、失败后重新规划；前端46/后端55回归及同一11页PPT浏览器连续翻页通过。真实模型/麦克风/原生/扬声器组合待验，features不变。见 `docs/testing/2026-12-02-voice-pptx-control.md`。

- [2026-12-01] [VERIFY·Bug] 图片会话 token 估算把 data URL/Base64 当普通文本，截图会话估算 886019、供应商实际输入 142117；摘要触发只数可见正文/消息，不计图片及 reasoning，导致红圈与「已压缩」状态不一致，并可能过早裁剪历史。离线重建历史 79306 字符/26 条未触发摘要；四图被估约 738809 tokens。后续 FIX implemented（0.4.136）：图片独立估算、完整 prompt 的70%窗口/输出预留摘要阈值、工具循环检查及失败安全日志；160回归通过，26条原历史估算900015→177524且不再误裁剪。每图4096为通用估算，真实供应商/原生显示待验，features不变。诊断见 `.harness/registry/sessions/2026-12-01-2317.md`，修复证据见 `docs/testing/2026-12-01-image-context-budget.md`。

- [2026-11-26] [用户·DESIGN/proposed] 发布许可选型：允许个人及企业免费使用、二次开发及软件自身迭代，保留原作者版权，限制第三方打包转售和其他对外商业化。建议优先评估 Sustainable Use License（SUL）＋另行商业授权；限制转售不符合 OSI 开源定义，应准确标为源码可用。企业内部经营使用、商业产出、对外软件服务与收费部署/咨询的边界待明确，未采纳或写入正式 LICENSE。发布前须核对导入代码/依赖/贡献者权利，未做完整许可审计。参考：https://github.com/n8n-io/n8n/blob/master/LICENSE.md 、https://opensource.org/osd 。

- [2026-11-24] [用户授权·BUILD/VERIFY] 在 `/Users/wuguirong/sourceCode/graph-cognition` 初始化独立 Python 图计算项目。代码、文档与实验档案共 2217 项复制并校验，独立环境通过资料重放、在线实验抽样复现、117 回归及真实模型换版验证。初次迁移见 `.harness/registry/sessions/2026-11-24-2315.md`。旧副本归档清理及历史恢复方法见 `.harness/registry/sessions/2026-11-24-2337.md`。

- [2026-11-24] [用户·DESIGN/proposed] 首个应用优先改为资料导入与跨章节推理。用短手册验证抽取条件和例外、图内组合、出处、缺失前提及新版修订，与同模型直接读资料对照。已用手工输入核对三种结论，真实导入及端到端待验。见 `docs/design/2026-11-24-graph-cognition-document-pilot.md`。

- [2026-11-24] [用户·RETRO/proposed] 应用和理论并行。首选本地 Python 依赖升级前检查，复用现有快照、声明核对和探针，交付一条只读命令与一页可追溯报告。神经候选先用同信息旁路，收集真实失败，再用未见多边案例检验能否减少探针和遗漏。正式 R/E/S/V 独立。见 `.harness/registry/decisions/retro-2026-11-24-graph-cognition-application-first.md`。

- [2026-11-24] [用户·DESIGN/proposed] 将推理和持续学习放入同一图事件流。预测先落回执；事实事件即时更新证据与节点状态，独立反馈到达后小步更新领域内关系适配参数。固定骨干，复用现有关系槽与图传播，候选先沿用梯度更新，再独立研究 e-prop 式资格迹或推理期快速权重。首试以同样事实及反馈的冻结检索/规则组、逐反馈更新组、延迟更新组按时间对照，在新实体、新组合和旧规则上检验迁移、修订、保持与时延。仅方案讨论，待授权后实验。

- [2026-11-22] [用户·DESIGN/proposed] 后续研究路线：固定E3b五种子修订前后权重做E3c-D组合结构/首错诊断，再以基线＋一个针对候选验证；同时准备单一真实领域任务和同信息检索/规则/非图学习强基线，再按真实时间评估适应/保持/修订/成本/反馈延迟，最终接原R/E/S/V。明确无增益停止、不在旧确认集挑方法；仅路线提案，未启动训练、导入真实资料或新增features。见 `docs/design/2026-11-22-graph-cognition-next-stage.md`。

- [2026-11-22] [用户·DISCOVER/DESIGN·planned] 明确潜在价值在部署后实时积累领域专有知识/经验，用于预训练未覆盖的问题。补充真实反馈的规律归纳与事实存储区分、冻结LLM＋同反馈检索/常规图规则/领域适配对照，按时间评测样本效率、未见组合、旧知识/修订与总成本/更新时延；不以“LLM未预训练”自动证明优势。仅研究目标细化，不导入私人数据、不训练或改变feature。见 `docs/design/2026-11-20-graph-cognition-continual-learning.md` 新增领域价值假设。

- [2026-11-22] [BUILD/VERIFY·experimental] E3b四方式五种子完成且整体验收均失败。关系隔离＋全部回放已兼顾取得/保持/纠正/J7，仅AB共同使用最差种子63.49%/64.44%不足；160正式/32开发切点精确复现。下一步优先新开发图的组合首错/状态对齐与误差累积诊断，再比较候选、重新冻结新隐藏集；保留预算/回归/修订/未共同训练组合，不能在本确认集调参。见 `docs/testing/2026-11-22-graph-cognition-retention.md`。

- [2026-11-22] [用户授权·BUILD/VERIFY·experimental] 继续图核心实验E3b：新脚本清理梯度/活动集裁剪/静止步边界检查点，四方式五种子对照参数隔离与旧任务均衡回放；新图及配对诊断覆盖、相同反馈/64记忆预算、原门槛、160续训切点，先冻结后正式。旧E3a结果保留。见 `docs/design/2026-11-22-graph-cognition-retention-e3b.md`。

- [2026-11-22] [FIX·implemented] 用户授权先修上下文裁剪，0.4.115→0.4.116：保留真实当前请求/系统指令、按完整工具交换裁剪并对齐摘要边界、补计工具参数和描述/输出预算；必要输入超窗时发送前明确失败且不改原消息。223项相关回归通过，未做真实供应商验收。项目地图限额和原始JSON截断仍待处理，features不变。见 `docs/testing/2026-11-22-local-model-cloud-impact-review.md` 后续修复。

- [2026-11-22] [VERIFY·Bug·历史发现，裁剪已修、地图待修] 审查abd2d1e6/当前5b2b6c61：70%历史阈值仍受120000字符上限限制，不延后大窗口云端压缩；新增全provider硬裁剪可丢当前用户问题并拆散tool_calls/ToolMessage（128k窗口离线复现），且超长当前输入/遗漏工具参数估算仍可超窗。项目地图固定30条/40000字符对云端也生效，原始JSON截断可丢计数/游标。123项相关回归通过但未覆盖这些边界；尚未修复/未做真实供应商验收，优先保留当前请求并按完整工具交换单元裁剪。见 `docs/testing/2026-11-22-local-model-cloud-impact-review.md`。

- [2026-11-21] [VERIFY·experimental] E3a四方式五种子完成，均未整体通过；回放支持新规则取得/纠正/组合，但种子0旧B普通/长图六题退步16.67/18.75个百分点，模块B长图及A2敏感学习不足。下一轮先修复阶段梯度边界与完整学习状态接续，再新冻结规则/顺序/隐藏集检验保持和取得；不按本轮测试调参。见 `docs/testing/2026-11-21-graph-cognition-continual.md`。

- [2026-11-21] [VERIFY·Bug] E3a模块冻结槽残留梯度参与全参数裁剪，而检查点未保存梯度，部分选定切点下一批更新不一致；补回从原训练前缀重建的梯度可复现。冻结源保留，补充审计不修饰原结果；下一新协议须切换时清理梯度/只裁剪活动参数，并先验证多切点恢复。

- [2026-11-21] [用户授权·BUILD/VERIFY·experimental] 继续E3a图核心新规律反馈学习、有效旧知识保持与显式纠正；四方式五种子、有界64反馈记忆，新的IID/长图/关系组合及既有J7回归，先冻结后正式评测。见 `docs/design/2026-11-21-graph-cognition-continual-e3a.md`。

- [2026-11-21] [BUILD/VERIFY·experimental] J7四条件五种子20模型完成，softmax最难组合六题96.09%（92.19%–98.44%），近容量max18为50.31%，原max16为45.62%，sigmoid为50.16%；softmax通过全部冻结基础/成对门槛和联合先导帮助，其余三组未整体通过。93检查、20检查点510组9400320节点输出及46080重命名输出核验一致。仅J7受控通过，下一轮可验证新规则反馈/旧知识保持、重训均匀注意力对照或运行状态恢复；均尚未启动。见 `docs/testing/2026-11-21-graph-cognition-attention.md`。

- [2026-11-20] [用户授权·BUILD/VERIFY·experimental] 暂回图核心，实施J7关系感知注意力与原/近容量max对照，四组五种子、全新隐藏和成对语义测试；持续学习与LLM接入另验。先冻结后正式评测，见 `docs/design/2026-11-20-graph-cognition-attention-j7.md`。

- [2026-11-20] [用户·DESIGN·planned] 明确近期应用优先由LLM写入有来源陈述、调用图记忆/推理/修订工具辅助分析；持续学习目标保留在图模块。新增工具契约、事实/假设隔离和分层验收候选，未实现、未训练，见 `docs/design/2026-11-20-llm-graph-reasoning-tools.md`。

- [2026-11-20] [用户·DESIGN·planned] 评估Transformer注意力用于图推理与持续学习。核查GAT/HGT/Graphormer/Relphormer，提出关系感知局部注意力与循环图核心对照；固定参数使用新知识、上下文适应和反馈学习分别评价。无新训练，见 `docs/design/2026-11-20-graph-cognition-transformer.md`。

- [2026-11-20] [用户·研究目标澄清] 图神经计算优先验证部署后新事实记忆、新规则学习与未见问题推理；原E3反馈学习提前为近期主线，同时保留旧有效知识、纠正和重启测试。方案planned，未启动训练，见 `docs/design/2026-11-20-graph-cognition-continual-learning.md`。

- [2026-11-20] [用户追问·DESIGN·documented] 核查GGNN/GraphSAGE/TGN/NBFNet及2022脉冲图推理、GRSNN和CLRS原始研究，明确宽泛方向非首创，具体新颖性仍需系统比较。手册将LLM协作由最终方向更正为候选路线，图核心可独立接受结构化输入；未证全面替代LLM，也不限定只能作插件。无新训练，features及版本不变。 用户续问达标后的实际用途，补充四类候选场景及任务准备状态的事件更新流程；均为planned应用设计。 → `.harness/registry/decisions/2026-11-20-graph-cognition-positioning.md`。

- [2026-11-20] [用户·RETRO·documented] 整理神经式图计算研究与训练手册，覆盖初始图/LLM/SNN目标、E1a/E1b/E2a及J1–J6方法结果、经验教训、下一轮planned设计、复现命令和R/E/S/V应用门槛。核对40链接、10冻结提交、J6全部28主要均值、8归档131文件hash及CLI/命令语法；不重训、不改features/协议/权重，纯文档不升版本。 → `docs/research/graph-cognition-lab-handbook.md`。后续先从手册第9节建立新实验卡，再冻结新协议。

- [2026-11-20] [用户授权·BUILD/VERIFY·experimental] J6训练覆盖×sum/max四条件五种子20模型完成：未见五输入六题全对29.53%/43.28%/71.72%/91.25%，max混合最难组合49.69%；普通中性一条变化0.94%，未见组合/深层约3.5%–4.0%，四候选均未过整体门槛。81检查、20检查点500组9216000输出回放一致，seed0开发四检查点一致；J6/J4/J5/完整E1/E2保持false，J3历史窄受控通过保留。明确R/E/S/V应用关口，尚未接真实应用。 → `docs/testing/2026-11-20-graph-cognition-arity.md`。

- [2026-11-20] [用户授权·VERIFY·experimental] J5固定五个J4检查点，三组576基础世界/2880图、五探针成对测试完成。普通组中性一条目标变化20.97%→消息缩放3.23%，仍高于1%；仅入度21.18%，精确重复边去重变化0但不解决中性输入。五方案均未过全部冻结门槛；72检查及375组6912000输出回放一致，J5/J4/完整E1/E2仍false，J3既有通过保留，未接应用。 下一轮比较可变入度训练覆盖与可复用组合结构，须重新冻结新隐藏测试 → `docs/testing/2026-11-20-graph-cognition-paired.md`。

- [2026-11-20] [用户授权·BUILD/VERIFY·experimental] J4四条件五种子20模型完成：入边缓存＋转发撤销普通双输入六题全对98.54%、冗余撤销正确99.31%；三输入六题35.83%、unknown误报21.40%，组合外推34.90%。四方案均未过J4门槛；65检查、20检查点220组3709440输出回放一致，J4仍false，J3既有通过保留，未接应用。 下一步用新增中性/重复前提、真值不变的成对图定位入度泛化，再比较聚合、显式语义状态或训练覆盖；新实验须重新冻结，不在本轮测试调参 → `docs/testing/2026-11-20-graph-cognition-evidence.md`。

- [2026-11-19] [用户授权·BUILD/VERIFY·experimental] J3四条件五种子20模型完成，事件短/宽方案通过九组全部冻结门槛；极长组合六题平均96.41%、最差种子/组91.02%，静默变化0。宽延迟持续方案准确率高但最大静默变化6.25%未过。51检查通过，270组414720答案回放一致；J3受控条目true，完整E1/E2及J1/J2仍false，未进入应用。 下一步多规则族、分叉/汇合与合取/撤销、状态保存恢复，随后真实任务旁路对照；应用95%/99%为按用途冻结的候选门槛，尚未进入产品 → `docs/testing/2026-11-19-graph-cognition-holding.md`。

- [2026-11-19] [用户授权·BUILD/VERIFY·experimental] J2四条件五种子20模型完成：普通首次晚到写入两题正确0.625%→100%；显式支撑约束最难组修订四题52.40%，最差种子11.72%，仍未过门槛。39检查通过，210组345600答案回放一致；四候选均失败，E1/E2/J1/J2保持false，未接Agent。 后续用新冻结实验拆分无事件保持与更新重算、检验训练内长延迟及事件驱动写入对照；不在本轮隐藏集调参 → `docs/testing/2026-11-19-graph-cognition-revision.md`。

- [2026-11-19] [VERIFY/J1·planned] 后续优先验证unknown→known首次晚到事实写入、长路径unknown保真传播及修订后的派生一致性。J1正式联合实验完成但未过可靠性门槛，保留完整失败证据，不按本轮隐藏测试调参；后续须重新冻结与新隐藏集 → `docs/testing/2026-11-19-graph-cognition-joint.md`。

- [2026-11-19] [用户授权·BUILD/experimental] 继续验证E1b二值/电位因素和E2a流式记忆，45模型×5种子及晚到修正完成。长记忆F1连续0.9644/脉冲0.6222/GRU0.8383；晚到真实修正成对正确率0.925/0.410/0.715。脉冲关系题有/无电位均值接近但区间宽，未证等效；两个研究网络不是统一系统。保存完整图/序列、45检查点、320组130800预测回放一致，18检查通过。E1/E2仍false，后续稳定性/多规则族/状态容量/合取与历史查询待验 → `docs/testing/2026-11-19-graph-cognition-followup.md`。

- [2026-11-19] [用户·FIX/experimental] 主智能体 `presentation` 的 `args` 被自动推断成 `v__args:array`，正式工具入口复现报错。已显式共用参数模型，补逐操作schema、缺字段诊断及内置presentation-authoring技能，两端按需读取。500项回归通过、2跳过，0.4.99→0.4.100；真实模型和原生语音待重载复验。独立场景工具/活动句柄/一次发布编排仍为proposed。见 `docs/testing/2026-11-19-presentation-contract-skill.md`。

- [2026-11-19] [用户授权·BUILD/experimental] 已完成神经式图计算E1a：无LLM、3000训练图/600开发图/四组各630测试图、四模型×五种子。LIF F1为1.0000/0.9667/0.8981/0.8723，连续控制1.0000/0.8773/0.7960/0.7620；原始图、20检查点及失败样本存档，50400条回放一致。达E1a平均门槛但非完整E1，feat-graph-cognition-e1仍false；后续需无积分二值控制、合取/否定冲突及E2时序实验。0.4.98→0.4.99 → `docs/testing/2026-11-19-graph-cognition-e1a.md`。

- [2026-11-19] [用户追问·DESIGN proposed] 已形成神经式图计算的可证伪实验方案E1–E4：无LLM的多步关系组合/未见图泛化、时序与纠正记忆、反馈学习迁移、给定目标下主动取证。另立脉冲价值假设，对照普通GNN/简单扩散/规则参考，使用独立oracle、隐藏测试、机制干预及多种子统计；门槛是拟议工程推进标准，不是研究成果。建议先仅实施E1先导，尚未确认训练/实施/排期，Sprint/features/版本不变 → `docs/design/2026-11-19-graph-neural-cognition-experiments.md`。

- [2026-11-19] [用户澄清·DISCOVER/DESIGN proposed] 用户目标更激进：基于graph实现类似SNN神经元的思考，使知识图谱本身承担动态计算，而不只作为LLM检索源。候选研究机制为节点/神经元群状态、关系条件化脉冲传播、抑制/衰减/可塑性、目标与证据驱动的局部推断及反馈学习；这些机制是方案解释，尚未确认具体架构。已查神经符号SNN、GRSNN和预测编码图原始研究，受限图推理证据不能外推为开放通用思考；激活强度与断言真实性、语义关系与计算连接须区分。未授权实施/训练/启动目标，Sprint/features/版本不变。研究：https://arxiv.org/abs/2208.02576 、https://arxiv.org/abs/2405.16851 、https://github.com/pkuxmq/GRSNN 、https://arxiv.org/abs/2201.13180 。

- [2026-11-19] [用户追问·DESIGN proposed] 图谱协作思考需明确检索触发和实体/关系定位。候选：程序按任务依赖触发轻量召回，模型可主动补查；实体名称/别名/描述混合召回后消歧，使用真实节点ID与返回的关系目录有界扩展，再回读证据。工具说明和调用示例提供操作入口，不依赖模型自报置信度；查询无结果不能当作不存在，路径不自动构成因果证明。仅机制讨论，未确认实现或排期。

- [2026-11-19] [用户·DESIGN proposed] 探讨知识图谱与大模型协作思考的可行性：候选为模型提出问题/假设、图查询提供关系与来源、工具验证、经校验更新断言的有界循环；须区分事实/假设、关联/因果与独立来源，保留原文、有效时间、纠正和失效。参考 GraphRAG 与 Think-on-Graph，尚未确认架构、排期或实施，Sprint/features/版本不变。

- [2026-11-18] [用户·DESIGN proposed] 白板、交互页、外链和历史展示优化。主智能体已有按需 `presentation` 和通用技能加载，语音有专用指南入口。拟共享按场景绑定的结构化工具、区分活动句柄和持久结果、按需加载复杂页面编写指南。见 `.harness/registry/decisions/2026-11-18-presentation-tool-contracts.md`。

- [2026-11-18] [VERIFY] Raft 真机语音会话的 19 次 `presentation` 有 9 次失败。4 次为参数结构，3 次为活动实例／状态保护，2 次冷建板回执缺诊断。模型函数参数只有 `action` 和自由 `args`，详细说明三批后折叠，且活动展示的初始版本与新保存版本各有用途。建议将常用白板操作与实际状态显式纳入结构化接口。这次只核查和复现参数回执。

- [2026-11-18] [用户授权·BUILD/experimental] 0.4.98 动态 Excalidraw 首版已接入现有结果面板和历史，分段落盘后口播、可拖动及另存，真实组合待复测。见 `docs/testing/2026-11-18-excalidraw-whiteboard.md`。

- [2026-11-18] [用户·DESIGN proposed] Excalidraw 第三阶段接入采用按需构建的画板模板，复用现有展示窗口与历史卡片。先验证 React/CSS/本地字体、固定修订与离线恢复，再接场景增量、语音和插话回执。详见 `.harness/registry/decisions/2026-11-18-excalidraw-dynamic-integration.md`。

- [2026-11-18] [用户·FIX] 17:47–17:52 的 WPS 讲解会话重复询问，已连接的 macOS MCP 没有调用记录，拒绝来自 Python 脚本审批。0.4.97 只在当前请求命中明确的逐步等待语句时绑定等待工具，原轮收到「不用一直问」后取消后续等待。桌面应用操作和放映请求按需绑定 MCP 发现工具，短续讲可参考近期用户的演示指令。432 项语音回归通过，真实模型和 WPS 操作待重试。

- [2026-11-18] [用户·FIX] 0.4.95 → 0.4.96 先通过提示优化等待工具选择。主提示词给出逐步确认示例及讲完、调用、原轮等待的顺序，工具说明保留播完计时及回应、超时和停止分支。56 项回归通过，已用真实讲题措辞核对模型请求内容。真实模型是否增加调用待复测。

- [2026-11-18] [VERIFY] 真实讲题中，明确要求确认后再继续时，模型以普通语音结束当前请求。用户确认启动新请求，未触发 `wait_for_user_response`。本机 11-17 和 11-18 已记录的 58 条机器人回复中未见此工具。工具常驻且以 `auto` 绑定，当前依赖模型选用。25 项定向测试通过。建议将明确的逐步确认请求作为讲解流程约束，并区分允许超时续讲与必须等确认。

- [2026-11-18] [用户授权·BUILD/experimental] 语音移除 readonly_shell，复用既有 shell 执行工具。按需接入应用已配置并确认的 MCP 服务，使用语音审批卡片和原 MCP 结果回执。真实语音模型与第三方服务组合待验 → `docs/testing/2026-11-18-voice-mcp.md`。

- [2026-11-18] [用户授权·BUILD/experimental] 0.4.94 已提交语音前台减负。主提示词 4,393→496 字符，常驻工具 47→12，领域工具按请求加载，近期工具上下文有界，旧源码分页回读。语音/展示回归 440 通过、2 跳过。真实模型和语音时延待对照，见 `docs/testing/2026-11-17-voice-context-budget-review.md`。

- [2026-11-17] [用户·VERIFY/DESIGN proposed] 语音国际化应覆盖日文/俄文/法文及后续语言。核查已有部分中英i18n及ja/ru/ko音色映射，但新增等待/错误/Canvas仍中英分支或中文，法语探针误判en、短日俄回应无可靠语言，本地ASR固定zh。建议ui/conversation locale分离、固定文案键/参数、按会话语言选ASR/TTS及规则/真实语言矩阵；仅核查设计，未实施/改版本/功能状态 → `.harness/registry/decisions/2026-11-17-voice-internationalization.md`。

- [2026-11-17] [用户授权·BUILD/experimental] 已实现10/20秒等待回应工具、原轮回答回送/宽限/工具批次屏障/历史拆段、机器人等待显示；TTS计时排除下游排队，仅无音频超时重试一次，合成失败保留可用听取。0.4.88→0.4.89，自动化与组件截图通过，真实供应商/麦克风/原生播放器待验，passes=false；提示词精简暂缓 → `docs/testing/2026-11-17-voice-user-response-wait.md`。

- [2026-11-17] [用户·VERIFY/DESIGN proposed] 用户暂缓提示词精简，优先评估逐步讲题的10/20秒等待回应工具及TTS超时中断。真实11:55回答第三段合成20秒后timeout，当前错误会关闭整个语音会话；收到用户开口又会取消工具循环，不能只加sleep。建议播放完成后挂起/回答回送/超时继续/工具批次屏障及有界TTS恢复，尚未实施、未改版本/features → `.harness/registry/decisions/2026-11-17-voice-user-response-wait.md`。

- [2026-11-17] [用户·VERIFY/DESIGN proposed] 语音机器人常驻系统提示词过长且重复工具说明，要求以快速执行为目标分析。实测4262字符/37段、46工具约21941字符JSON；建议精简core、工具规则去重/领域按需、执行上下文有界与token/缓存/TTFT测量。仅分析未授权实施，版本/功能状态不变 → `docs/testing/2026-11-17-voice-context-budget-review.md`。

- [2026-11-17] [用户实测·BUILD/FIX/experimental] 数学语音讲解长等待静默、机器人屏幕缺步骤，presentation反复草稿/轮询/校验失败。已按真实会话补运行时20秒短播报/显示步骤、减少等待往返、具体错误与SVG校验修复；新真实供应商/麦克风组合待验 → `docs/testing/2026-11-17-voice-presentation-progress.md`。

- [2026-11-16] [用户反馈·DESIGN/proposed] 曾遇到Agent围绕片面信息回答并形成偏向：补情境方案第10节，区分真实性与代表性；常驻/检索记忆均需使用资格筛选、来源血缘去重复、缺口与反证、可选无画像对照及不变性评测。不能靠更多记忆或“保持客观”提示承诺解决，未实施/排期，Sprint/features/版本不变 → `docs/design/2026-11-16-situational-context-architecture.md`。

- [2026-11-16] [用户追问·DESIGN/proposed] 持续情境理解细化为可信来源旁路任务、同SQLite内时间/来源/范围明确的断言投影、检索与按任务情境包、实时刷新和纠正失效。源码确认当前上下文为core Markdown/日记，不直接回灌事件；明确全局core与项目/组织范围边界。含S1–S4候选切片，未确认排期/实施，Sprint/features/版本不变 → `docs/design/2026-11-16-situational-context-architecture.md`。

- [2026-11-16] [用户·DISCOVER/proposed] 智能体应理解用户经历/能力/家庭与当前约束、组织制度历史/流程关系及社会当下信息。候选为授权信息获取、时间与来源明确的情境模型、任务上下文装配和反馈校正；区分事实/自述/推断及正式规则/实际惯例。仅讨论调研，未接入私人数据或环境采集，未确认实施/排期，Sprint/features/版本不变 → `docs/requirements/2026-11-16-agent-situational-understanding.md`。

- [2026-11-16] [用户·DISCOVER/proposed] 探讨模型/上下文/文件的CPU–缓存–磁盘类比及中间工作内存：候选为可寻址任务状态、证据与结构化中间产物，加上下文按需装配和覆盖追踪。普通API仍需将所读内容放入上下文，不能宣称无限注意力；仅讨论与研究，未确认实施/排期，Sprint/features/版本不变 → `docs/requirements/2026-11-16-agent-working-memory-discussion.md`。

- [2026-11-16] [用户确认·PLAN/planned] 第二阶段统一展示架构与生成规范已拆P01–P07：通用契约/模板、原生隔离、动态依赖、持久包/状态、Agent接入、无内置JSXGraph真实验收及外站恢复；库仅运行时获取到数据目录。独立JSXGraph 1.14.3浏览器探针七组通过，非产品Agent/原生验收，features保持false → `docs/design/2026-11-16-presentation-runtime-phase2.md`。

- [2026-11-16] [用户·DESIGN/proposed] 融合Markdown/HTML/白板及数学/3D/CAD等展示：建议统一结果运行时、组合页面、Agent按需扩展库与隔离验证、依赖和状态持久化；模板/样式/交互规范继续保留。仅方案，未实施/安装，Sprint/features不变 → `.harness/registry/decisions/2026-11-16-unified-presentation-runtime.md`。

- [2026-11-13] [用户评审·VERIFY/DESIGN] 应用内自操作方案逐项源码复审：确认预览器具名控制缺口、主Agent句柄恢复及协议/加载兼容约束；S1/S2标planned/依赖接口扩展阻塞。补原ChatRun意图持久化、按版本协商、full-only准入/预加载硬过滤、目录迁移和状态合并；纠正handle无subscribe与bridge全局串行两处判断。未实测/改运行代码，版本/Sprint/features不变 → `docs/testing/2026-11-13-app-self-operation-design-review.md`。

- [2026-11-13] [用户追补·DESIGN/proposed] 应用控制不应堆常驻工具：设计已改为4个领域接口并全部按需，复用search_tools/load_tool_pack；主Agent默认无应用schema，原5个应用工具迁入领域包，按请求释放、不恢复历史加载标记。语音保留现有兼容，动态装配后再接新操作；仅文档，未改运行代码/版本/Sprint/features → `docs/design/2026-11-13-app-self-operation.md` 第5节。

- [2026-11-13] [用户·DESIGN/proposed] 已编写应用内自操作实现设计：复用Host动作/回执，细化PPT逐页放映、Excel工作表、Agent草稿/附件/会话模型与提交、设置分组暂存保存；含v2目标/版本、幂等恢复、提交与回复流分离、全局激活重启和S0–S6验收切片。仅文档，未实施/实机验收，版本/Sprint/features不变 → `docs/design/2026-11-13-app-self-operation.md`。

- [2026-11-12] [用户追问·DESIGN/proposed] Omni接入必要性：桌面视觉+明确语音指令+工具任务先沿用ASR/视觉/TTS；原始音频、环境声及复杂音画关系才评估Omni增益，模型名不等于模态能力，普通Qwen3.8-Omni仅文本输出。未接线/实测，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-12-video-agent-provider-capabilities.md`。

- [2026-11-12] [用户·DESIGN/proposed] 连续视频Agent候选扩为Qwen3.8-Flash、GLM-5.3-Flash、MiMo-V2.6与MiniMax-M3.1-Flash；官方资料支持视频+工具作为候选，连续采集/分段工具循环/原生Realtime及音轨支持须分开验证。千问普通视觉不理解视频音轨，其余按实际端点核对；仅研究，未接线/采集/调用，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-12-video-agent-provider-capabilities.md`。

- [2026-11-12] [FIX/运行恢复已验证] 用户完成系统Keychain确认后，0.4.74引擎于12:33:58启动完成；实际health 200/ok，模型能力及chat/runs正常，无新错误，正式库quick_check=ok。1670运行保留、遗留2项按原逻辑改interrupted、无活动运行；目标/欲望均暂停，13619未归属保留。未打包debug进程无法由计算机工具绑定，未声称原生输入实测；七项组件输入回归已通过。→ `docs/testing/2026-11-12-chat-ledger-recovery.md`

- [2026-11-12] [用户确认·FIX/运行库已安装，原生验证待系统授权] 用户明确“恢复吧”后，无进程占用下校验备份并原子替换恢复库；备份位于 `~/.trilobite-dev/backups/input-repair-20261112-122845`，13619条未归属记录保留，目标暂停未主动恢复。0.4.74 debug宿主编译启动；当前同步读取既有Keychain时等待macOS SecurityAgent，工具安全策略禁止操作，已请求用户在系统确认；sidecar健康/实际输入尚未验收，features不变。→ `docs/testing/2026-11-12-chat-ledger-recovery.md`

- [2026-11-12] [用户反馈·FIX/部分完成] 主Agent输入框无法焦点/输入：实际sidecar启动反复报runs.db非数据库，文件头损坏；UI已解除离线/缺凭据对文本草稿的禁用，发送仍校验，基础就绪先更新、离线重试与过期响应隔离。0.4.73→0.4.74，27定向/类型/生产构建/版本检查通过。运行库原件未动，临时完整性通过的恢复候选含13619条未归属记录，完整性不等于无损；替换与重启需用户确认，未恢复真实目标。诊断/原件副本/候选见 `/private/tmp/trilobite-input-repair-20261112/README.md`；272份对话JSON独立保留，features不变。

- [2026-11-12] [用户确认·BUILD/experimental] 语音结果三阶段已确认，先完成结果底座+Markdown代码：文档与短口语分离、持久固定版本/稳定轮次引用、独立窗口、历史卡片/段汇总和导出删除。396全量语音及37最终定向、45前端、1Host和构建通过；原生真实组合待验，passes=false。第二阶段必须模板+样式框架+交互/状态规范指导，第三阶段白板仍planned → `docs/testing/2026-11-12-voice-results-markdown.md`。

- [2026-11-12] [用户·DESIGN/proposed] 语音回复保持简短口语，长结果主动展示为Markdown文档、外站/生成HTML页面或Excalidraw白板；共用结果面板，在原语音轮次留卡片并持久保存固定版本，关窗/下次会话/重启仍可重开。建议顺序为结果底座+Markdown→HTML/网页→白板与讲解；外站链接不承诺历史镜像、白板最终场景恢复与过程回放分开。本次仅设计，未改代码/版本/Sprint/features → `docs/design/2026-11-12-voice-result-presentations.md`。

- [2026-11-11] [用户追问·DESIGN/proposed] 白板图形丰富度：choonkeat公开16指令并非16种形状，专用形状仅矩形/圆/椭圆，复杂图靠线段组合。将其首选建议限定于简单图快速验证；长期通用绘图优先Excalidraw并借鉴渐进讲解，Lousa作为高层节点连线备选。未实施/实测 → `.harness/registry/decisions/2026-11-11-voice-whiteboard-selection.md`。

- [2026-11-11] [用户·DESIGN/proposed] 语音伙伴边讲边画选型（已按用户纠正改为choonkeat/agent-whiteboard）：当前示意图讲解优先验证该MIT许可的渐进动画白板，需适配draw默认等待用户的行为与语音同步；若需要用户直接编辑复杂画布，再优先Excalidraw。撤销此前对另一同名项目的定位与非商业许可判断；未安装/实现/实机验证，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-11-voice-whiteboard-selection.md`。

- [2026-11-11] [用户反馈·FIX] 用户已实测主Agent通过macos-use完整操作并讲解PPT，基本达到预期；本轮优先优化自然语言演讲意图与长讲稿，不自动继续资源级并行/截图直投/坐标映射。实际一次115字语音失败为“合成音频过长”（1MiB约22秒），不是120字schema拒绝。0.4.69→0.4.70补主Agent语音指引、2000字自动分段和独立60秒TTS音频预算；完整边界验收及features状态保持，见 `docs/testing/2026-11-11-mcp-desktop-repair.md`。

- [2026-11-11] [用户授权·BUILD/experimental] MCP安全重试增量0.4.68→0.4.69：仅用户明确标记的已确认只读查询可在总预算内重试一次；指纹/权限变化撤销许可，其他工具默认不重发。179后端/52前端和构建检查通过；D02/D04余项及D05/D06真实验收仍待完成 → `docs/testing/2026-11-11-mcp-desktop-repair.md`。

- [2026-11-11] [用户授权·BUILD/experimental] 通用MCP修复首轮0.4.67→0.4.68：说明确认与旧服务兼容、错误和内容留存、工具级权限/一次授权、结果未知不重发、混合语音按序、窗口覆盖语音与运行内视觉缓存；174后端/51前端及构建通过。真实服务权限未迁移、D04直接多模态/坐标及D05/D06实机/性能未完成，六项false → `docs/testing/2026-11-11-mcp-desktop-repair.md`。

- [2026-11-11] [用户纠正·PLAN/planned] MCP修复必须通用且不因WPS影响其他服务：通用契约/能力适配/应用指引分层；禁WPS硬编码、全MCP串行/强制截图语音或全局权限迁移。新增D06跨服务兼容及性能门槛，六项均false；WPS保留专项验收。→ `docs/design/2026-11-11-mcp-desktop-repair-plan.md`。

- [2026-11-11] [用户·PLAN/planned] MCP/WPS修复分D01服务说明与结果、D02执行顺序/授权/未知结果、D03外部放映语音、D04观察提速、D05三页与16页实机验收；五项初始false，先规划未实施。权限分档增加的审批等待单列，受限会话委托独立评估，不通过read误分类提速 → `docs/design/2026-11-11-mcp-desktop-repair-plan.md`。

- [2026-11-10] [用户澄清·DESIGN/proposed] 音视频“同步识别”实际要求联合输入驱动智能体工具调用/数据分析，并根据工具回执和新观察继续决策；Qwen普通/Realtime均支持Function Calling，应用仍需接通消息、执行与反馈。仅核查建议，未实施/采集/运行工具，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-10-audiovisual-driven-agent.md`。

- [2026-11-10] [用户·DESIGN/proposed] 评估应用内自操作缺口：已有页面/文件/设置导航，建议复用Host动作与回执，按文档控制、Agent草稿/附件/模型/发送、设置字段及保存分组补齐；预览器具体放映/工作表控制待验证，完整Office兼容另评估。仅源码评估，未实施，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-10-app-control-coverage.md`。

- [2026-11-10] [用户反馈·VERIFY] WPS PPT 演示不流畅：14:39 运行在 14:54 取消；19 次截图识别调用中已返回部分累计约330秒，F5/坐标尝试后菜单才进入放映，第二页播报返回静音/占用/窗口不可见合并错误，不能仅据此认定隐藏是唯一原因。MCP initialize 的服务说明未注入模型（服务明确要求勿凭截图估算屏幕坐标）；同批授权 MCP 动作排在非授权语音之后；macos-use 当前全部默认 read 且存在永久授权；连接异常可能重放动作。以上为记录和源码核查，未实机复现或修复。

- [2026-11-09] [用户反馈·VERIFY] 语音出现 second_person 后仍回答；源码显示 second_person+请求/疑问为本地强规则，直接应答并跳过 Jev，可能误接对他人的话；具体句子和实机记录未核实。

- [2026-11-09] [用户确认·BUILD/experimental] 语音switch_project已接入：Host核验登记项目，语音会话独立选择并跨轮保持，文件/检索/Shell与项目规则同步；目录变化不静默换根、旧查询/审批不漂移，沿原审批读写。386语音/7Host/18版本测试及类型/UI生产构建通过，0.4.65→0.4.66；真实模型/麦克风待新Host/sidecar加载验收，新增feature仍false → `docs/testing/2026-11-09-voice-project-selection.md`。

- [2026-11-09] [用户·DESIGN/proposed] 语音机器人需独立切换项目以跨项目读代码，并支持任务要求内直接写文件。核对文件工具仍取Host当前UI项目，已有Shell/Python写能力；建议语音专用switch_project复用Host校验范围、同步文件/检索/cwd/规则，不改B/A或UI绑定、不冒充B。现有B工具不能仅加进语音目录；仅源码分析与方案，未实施/真实验收，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-09-voice-project-selection.md`。

- [2026-11-09] [用户纠正·FIX/implemented] 伙伴图标眼睛改成左右一大一小交替变化，取消闭眼压扁；每1.2秒互换、共同底部基线，静态及活动接线保持。Chrome正式SVG/CSS/24px与reduced-motion确认，0.4.64→0.4.65，原生待加载，features不变 → `docs/testing/2026-11-09-companion-icon-activity.md`。

- [2026-11-09] [用户·FIX/implemented] 右上角像素伙伴图标增加交替眨眼/轻微踏步；按用户确认仅B/A执行或机器人语音活动时动，其他状态静态。保留图形与固定入口，后台读取只读、语音状态失效、隐藏停动/reduced-motion已接入。16定向/类型/生产构建及Chrome跨窗口展示验证通过，0.4.63→0.4.64；真实Tauri/B-A/麦克风组合待重载验收，features不变 → `docs/testing/2026-11-09-companion-icon-activity.md`。


- [2026-11-09] [用户追补·DESIGN/proposed] 其他本地小模型比较：MobileCLIP2-S0图文特征、PicoDet/MediaPipe轻量检测、PaddleOCR mobile桌面文字、DINOv2区域特征及可选X3D动作；建议按来源分工对照，特征相似不作无事件证明。未安装/实测，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-09-continuous-video-understanding.md`。

- [2026-11-09] [用户追补·DESIGN/proposed] 考虑YOLO类本地轻量模型识别有效变化后再交云端；建议摄像头结合目标检测+跟踪+时序规则，桌面保留差分/OCR，未知或明显变化旁路不能被YOLO无检出否决。未选版本/安装/实现或实测成本，Sprint/features不变 → `.harness/registry/decisions/2026-11-09-continuous-video-understanding.md`。

- [2026-11-09] [用户追补·DESIGN/proposed] 长期观察多数时间画面静止，要求检测到变化后才提交模型以减少Token；建议本地分块差分/桌面dirtyRects/摄像头背景建模门控，事件前后缓存与合并后调用qwen3.8-omni-flash，静态默认不上传；缓慢变化用本地长基线，云抽查可选。仅方案，未实现/采集或实测节费 → `.harness/registry/decisions/2026-11-09-continuous-video-understanding.md`。

- [2026-11-09] [用户·DESIGN/proposed] 伙伴连续查看监控、桌面或摄像头，按用户提示词追踪整个画面变化与事件。核对现有inspect_screen/camera为单图+prompt；建议独立观察worker、滚动有序多帧/短片段、外部事件时间线与通知分离，比较Gemini Live/Video、Qwen VL/Omni及NVIDIA VSS。仅调研，未选择供应商/实施/采集，版本/Sprint/features不变 → `.harness/registry/decisions/2026-11-09-continuous-video-understanding.md`。

- [2026-11-08] [用户·FIX/implemented] 手部去掉向上回钩，改自然下垂、圆钝末端与轻微内弧，避免武器感；保持板厚/机械关节/银灰/金属底板/推进器及交互。20前端、类型/UI构建及真实WebGL正侧确认，0.4.57→0.4.58；features不变。见 `docs/testing/2026-11-08-logo-companion-integration.md`。

- [2026-11-08] [用户追加·FIX/implemented] 屏幕下沿改为不透明银灰金属承托底板，双臂与加粗推进器嵌入底板，上方水晶外壳保留；同轮廓分体封闭网格与接缝验证通过，正式WebGL正侧确认。并入本次0.4.55，features不变。见 `docs/testing/2026-11-08-logo-companion-integration.md`。

- [2026-11-08] [用户·FIX/implemented] 按绿色轮廓将双臂从机身侧面移至底部，直板下伸后内勾；推进器横截面加粗35%，保持银灰/关节/指腹及118×144。WebGL正侧/三档尺寸与20前端回归通过，0.4.54→0.4.55，原生新包观感待重载；features不变。见 `docs/testing/2026-11-08-logo-companion-integration.md`。

- [2026-11-08] [用户·BUILD/implemented] 用户采纳方案03并授权正式接入：浅银灰加厚微勾机械手/肩肘关节/圆柱推进器已进入正式组件，接近抬手；挂件118×144、缩放及屏幕命中区/气泡比例同步。86前端/35原生回归与WebGL检查通过，0.4.53→0.4.54；真实桌面需新包重载验收，features不变。见 `docs/testing/2026-11-08-logo-companion-integration.md`。

- [2026-11-08] [用户·DESIGN/proposed追加] 两侧机械手尖改略向内勾、收窄并倒圆的圆弧指腹，保留浅银灰及板件厚度。预览正侧/姿态切换及小尺寸实看，正式集成仍planned；版本/features不变。见 `docs/design/2026-11-08-logo-companion-proposal.md`。

- [2026-11-08] [用户·DESIGN/proposed追加] 原绿色手板/推进器舱体最终改浅银灰#A2A8AD，关节/侧壁/喷嘴深金属灰#3B5157；替代绿色和全深灰方案。现有预览已更新并实看，正式集成仍planned，版本/features不变。见 `docs/design/2026-11-08-logo-companion-proposal.md`。

- [2026-11-08] [用户·DESIGN/proposed] Logo伙伴无天线、平板内勾机械手、中央圆柱推进器和向下喷气；最新将手板前后加厚，增加肩/肘独立转轴、夹片轴芯和分段活动。方案03支持预览按钮切换姿态，真实WebGL和118×144确认；正式集成/原生适配仍planned。本次版本/features不改，见 `docs/design/2026-11-08-logo-companion-proposal.md`。

- [2026-11-07] [用户·FIX/implemented，真实供应商待验] 修复机器人语音播放ack漏回调：按实际音频节点ended和每段边界确认，不再一次比较时钟；HTTP独立解析结束事件、2秒无声传输心跳与生成/输出/收到/播放日志补齐。受控6ms偏差下旧版原生卡住、修复版14段36160ms全部ack，打断不复活；473后端/184前端通过，0.4.52→0.4.53，真实麦克风/TTS长演示仍待用户重载复测 → `docs/testing/2026-11-07-voice-playback-ack-fix.md`。

- [2026-11-07] [VERIFY·用户实测] 取消整轮预算后仍几步卡住：22:29轮已收到sentence_end且playing=false但无ack；22:32轮第三段停声后无前端结束事件/ack，后端取消last_event=sentence_end；均在用户插话/关闭前已等待。确认是播放结束/回执链路停滞，不是5次上限；PCM时钟比较漏回调已条件模拟复现，实际底层时序仍需原生验证。只读诊断未改运行代码/版本，feature仍false → `docs/testing/2026-11-07-robot-playback-ack-stall-audit.md`。

- [2026-11-07] [用户·FIX/implemented] 青蓝内胆加柔和持续自发光，透过透明厚壳可见，保留曲面明暗；睡眠粉灯继续独立控制。真实WebGL开关对比、去环境光自发光证明和浅深底/小尺寸确认，原生观感待确认。0.4.51→0.4.52，见 `docs/testing/2026-11-07-companion-core-emission.md`。

- [2026-11-07] [用户·FIX/implemented] 前面板外框双边来自独立透明前框与机身叠合，现合成连续圆弧曲面，去掉内部盖板及台阶接缝；前侧转头/深底及118×102和封闭网格验证通过，原生观感待确认。0.4.50→0.4.51，见 `docs/testing/2026-11-07-companion-smooth-front-rim.md`。

- [2026-11-07] [用户·BUILD/experimental] 放开机器人自身精简ReAct的工具次数、轮数、总时长与累计语音限制，适时通过speak_text说明真实进度；取消预算耗尽转B提议，不恢复全量工具/新后台Agent。保持单工具及播放超时、实际播完确认和插话，0.4.49→0.4.50；真实长演示与旧TTS尾部等待待验。见 `docs/testing/2026-11-07-robot-long-turn.md`。

- [2026-11-07] [VERIFY·用户实测] 连续讲解约三页、截图5条工具记录：核对指定2026-11-06 22:01轮次，后端90034ms TimeoutError，非12次耗尽；第三次speak_text在途未返回，不计入5条结算轨迹。前两段已ack，第三段播放器归空后仍约47秒等流末尾，不能把90秒到期全部归因于正常内容过长；需继续定位真实TTS尾部交付，之后再讨论独立演示预算。当前仍12调用/12轮/90秒/1200字符/单段120，未改运行代码/版本/额度，feature false → `docs/testing/2026-11-07-robot-demo-budget-audit.md`。

- [2026-11-07] [用户追加·FIX/implemented] 外壳全部改为无色透明水晶，原青蓝#078e9e移至完整内胆；保留加厚外壳和0.84内胆尺寸，前框/底座同步透明，替代旧青蓝上壳/乳白下壳。WebGL浅深底、转头及小尺寸确认，原生观感待确认。0.4.48→0.4.49，见 `docs/testing/2026-11-07-companion-crystal-thickness.md`。

- [2026-11-07] [用户·FIX/implemented] 水晶外壳加厚并缩小内胆，增强透明边缘、折射与内外层间隙；前框实体深度0.22、机身光学厚度0.32、内胆缩至外壳84%。青蓝/乳白造型保留，真实WebGL前侧/深底及118×102确认，原生最终观感待确认。0.4.47→0.4.48，见 `docs/testing/2026-11-07-companion-crystal-thickness.md`。

- [2026-11-06] [VERIFY→FIX/implemented，真实讲解待复测] 用户实测0.4.42在半句停播；实际日志显示先停声、几十秒后用户继续才取消，后端sentence_end无播放ack。独立WKWebView+真实HTTP路由/PCM静音复现8包只播3包；持续读流与顺序播放解耦后8秒播完ack/正常结束，2秒插话无旧声/ack复活。前端原始预读有8MiB上限、取消清理和网络失败传播；12调用/90秒不改，B/模型/UI组件不改。178前端/10后端工具及原生隔离协议通过，0.4.42→0.4.43；用户真实TTS/麦克风三页复测待验，feature仍false → `docs/testing/2026-11-06-voice-http-playback-stall.md`。

- [2026-11-06] [用户授权·BUILD/experimental] 机器人自身精简ReAct试接speak_text，复用原流式TTS/PCM、实际播完ack及session/turn/段落幂等；导航未确认/无音频/插话/关闭不继续派生操作，旧回执不复活。保持12调用/12轮/90秒/1200字，到限停下不自动转B，普通查询与B桥保留。473后端/174前端与类型/UI/debug包通过，0.4.41→0.4.42；真实三页演示/麦克风打断待用户测试，feature仍false → `docs/testing/2026-11-06-robot-speech-tool.md`。

- [2026-11-06] [用户·DESIGN/proposed] 询问将speak_text接入机器人自身精简循环以连续打开页面/播完/进入下一页。源码确认已有导航，但主Agent工具身份与机器人输出通道不兼容，需语音session/turn/段落适配及实际播放完成回执，复用现有TTS/PCM/插话，不另建Agent。现12次累计调用/12轮/90秒与1200字仍约束完整演示（此前主Agent截图20次工具调用）；建议先短三页验证，再确认演示预算/期限。仅方案讨论，未改代码/版本/Sprint/features或真实状态 → `docs/design/2026-11-06-robot-speech-tool-feasibility.md`。

- [2026-11-06] [用户实测·VERIFY] 0.4.41连续界面语音演示基本达到预期、无大问题；切页到开口停顿略长但可接受，待后续按模型/合成/播放阶段测时。截图可见speak_text×8、open_view×6。源码核对旧旁白仍保留：首次进入显式讲解后按runId抑制整轮自动旁白（含结束播报），避免抢播和重复；新运行仍按原设置。基础演示用户反馈已记录，取消/静音/重载等组合仍待验，feature保持false；本轮未改运行代码。

- [2026-11-06] [VERIFY·用户反馈/confirmed] 主Agent主动讲解存在跨页停播：`appActions.ts:63`订阅view/settingsTab变化并abort；`VoiceControls.tsx:15`卸载按会话stopVoice，`App.tsx:285`离开Agent页会卸载面板。现有播放器/Host桥已在应用级，speakAgentText不要求view=agent，所以切页后新讲解并非必然禁止；但切页期间生成/播放被取消、旧控件清理可能误停新讲解。定向38项回归通过，包含“切页停播”的既有预期，不能证明跨页演示连贯。建议将显式讲解归属绑定运行，普通应用内导航不取消，面板卸载仅释放其采音；保留用户停止/静音/真正换会话或取消运行等边界。本轮仅源码核对/测试，未改运行逻辑/版本，真实原生切页竞态未复现；feature仍false。

- [2026-11-06] [用户·BUILD/experimental] 主Agent已能连续操作但无法主动发声，试接speak_text直接调用现有TTS/播放器，通过Host持久回执等待实际播完再接续；同批按序/未播完跳过后续、取消晚到和重载不重播。463后端/163前端/11Host动作及类型/UI/debug包通过，0.4.40→0.4.41；机器人12次精简循环和UI不变，真实模型/扬声器/连续演示待用户测试，feature仍false → `docs/testing/2026-11-06-main-agent-speech-tool.md`。

- [2026-11-06] [用户·FIX/已回退] 撤回本会话的机器人长程/full工具方案及后续等待修补，恢复最初12次限制/精简提示词/原异步查询+B委托实现；选择性回退执行接线，保留期间机器人视觉、首点、拖窗和滚轮UI改动。0.4.39→0.4.40，实验feature保持false标reverted，不自动继续按需工具改造或启停真实任务 → `docs/testing/2026-11-06-voice-lightweight-rollback.md`。

- [2026-11-06] [用户·BUILD/experimental] 按轻量方案实施前台完整主工具、插话取消旧模型轮次与已提交工具回执分离，删除自有后台Agent新建路径，独立后台任务统一既有B。原目标书签与公开结果跨轮可读，解释/换方向/继续由提示词和用户决定，不做自动恢复/队列。442后端/123前端语音/26Host会话及类型/UI/debug包、版本检查通过，0.4.36→0.4.37；真实模型/麦克风待用户测试，features保持false，未启停真实目标 → `docs/testing/2026-11-06-prompt-led-foreground.md`。

- [2026-11-06] [用户·DESIGN/方向确认，接线proposed] 确认前台完整主工具、取消机器人自有后台、后台任务统一交B；插话解释/改方向/新后台任务后是否继续，由前台提示词与用户对话判断，不做程序自动恢复或复杂任务控制。建议仅补真实工具/B入口及原目标/工具结果/在途回执跨轮传递，沿用取消/权限/幂等；收缩14:20重型草案，未改运行代码/真实状态/Sprint/features/版本 → `docs/design/2026-11-06-prompt-led-foreground-agent.md`。

- [2026-11-06] [用户·DESIGN/proposed] 重新设计前台完整工具、前台可见操作与后台任务分工：提问挂起接续、修改要求按版本重规划、换目标取消旧任务、新后台委托和新前台排队。建议保留普通异步工具、前台一个决策/动作所有者、task/run分离检查点与Host操作代次、后台复用B并收敛0.4.35重复路径；B结果经前台核对汇报。分F1工具职责→F2挂起恢复→F3队列多后台→F4真实演示，细节待评审；仅设计，不改运行代码/真实状态/Sprint/features/版本 → `docs/design/2026-11-06-foreground-agent-orchestration.md`。

- [2026-11-06] [用户·BUILD/experimental] 第一目标已实现：伙伴机器人自身ChatRun直接复用主ReAct/full工具，移除12步与机器人固定轮数截断，不委托B/A；过程语音与执行异步、插话关闭录音分离、补充/停止/单项审批及跨录音通知接续。397后端/123前端语音/26Host会话与类型/UI/debug包、版本检查通过，0.4.34→0.4.35。真实长短任务由用户测试，feature保持false，真实目标未动；PPT/UI演示暂缓 → `docs/testing/2026-11-06-robot-owned-execution.md`。

- [2026-11-06] [用户澄清·DISCOVER/proposed] 长程任务必须由伙伴机器人自己执行，不交后台B。首目标是自主完成分析/改码/命令/测试并适时语音讲述；后续是PPT讲完翻页和Trilobite会话输入/设置修改的同步演示。撤回上一条“复用B委托”建议，改为机器人自身任务+共享执行/工具；进度旁白可异步合并，演讲须实际播放完成后推进，实时对话与旁白抢占需统一。仅源码核对和需求修订，未实现/操作屏幕/改真实状态 → `docs/requirements/2026-11-06-companion-long-running-operations.md`。

- [2026-11-06] [用户·DISCOVER/proposed，B建议已被后续澄清替代] 伙伴机器人长程操作：希望主Agent工具能力对齐、移除12步终止、简单快答/复杂后台且前台继续对话。源码确认12为语音单轮工具/模型双限制；普通异步查询会话所有/≤30秒且pending仍等待。最初建议复用B委托已撤回，以本日最新澄清为准；仅需求评估，未改运行代码/真实目标/Sprint/features/版本 → `docs/requirements/2026-11-06-companion-long-running-operations.md`。

- [2026-11-04] [用户·BUILD/experimental] 已按确认方向将B定时/事件入口迁移到共享ReAct，增加管理观察工具和原子持久next_task，删除专用结构化模型循环；412伙伴/10实际桥/896前端与类型、版本检查通过，0.4.19→0.4.20。真实模型/原生重载/多日长跑待验，feature仍false，真实目标启停未动 → `docs/testing/2026-11-04-companion-shared-react.md`。

- [2026-11-03] [用户·DESIGN/方向确认，细节proposed] B定时分析共用主智能体ReAct，B增加A公开过程/原始结果、已授权目标任务和接续管理工具；分析结果可保存为给自身的简短下一步任务说明。建议复用当前目标/检查点/调度与事务派发，按需跨轮，不强制分析后再启动执行；内部说明不产生新授权。当前独立复审仍未迁移，仅源码核对和设计，不改运行代码/真实目标/Sprint/features/版本 → `.harness/registry/decisions/2026-11-03-companion-shared-react-continuation.md`。

- [2026-11-03] [用户·FIX/implemented，真实模型待验] 按“只保留必要刚性门禁、过程交模型判断”清理A/B：普通/自驱六轮限制、管理分类强制等待纠错、B执行理由必填、失败续派复选框及等待/复用提示表达门禁移除；保留防重复/用户控制/权限/证据/资源，补已消费消息重放幂等。485伙伴+8实际Rust桥通过，0.4.18→0.4.19，真实目标未动/features不变 → `docs/testing/2026-11-03-companion-dialogue-guidance.md`。

- [2026-11-03] [用户·VERIFY→FIX/implemented，真实模型待验] TUI目标21:11的review_source_not_found：B最终结果将已读取引用的复审UUID中48a6写成4257，最终校验直接抛错使整轮失败；21:13曾重试，21:19取消后目标暂停。已改为拒绝当前决定/反馈准确引用供纠正，连续无进展保存等待、不计业务失败。按用户要求B派单说明背景/需求/期望结果、实现交A；A自然答复不再自动拼工具日志，证据仍独立保存。479伙伴+8实际Rust桥通过，0.4.17→0.4.18；未重启/恢复真实目标，features不变 → `docs/testing/2026-11-03-companion-reference-recovery-and-dialogue.md`。

- [2026-11-03] [用户·FIX/implemented，原生待加载] 按截图要求将B定时独立调研复用主智能体ToolCallBlock卡片，合并模型心跳与来源请求/结果，保留原因/片段/失效判断/失败重试；删除旧时间轴样式。63前端回归、TS/UI构建及亮暗/窄窗口隔离预览通过，b4850cd，0.4.16→0.4.17。仅展示投影，不改调度/真实目标/工具回执，features不变 → `docs/testing/2026-11-03-companion-review-cards.md`。

- [2026-11-03] [用户·BUILD/experimental] 按最新方向交付R04首版：每目标A默认6/设置可调，B每轮单节点决定、独立A跨轮重叠，事务准入/只读能力校验/逐项验收/分支暂停与失败归属。478伙伴/8实际桥/16Rust/78前端及类型、UI/Host构建通过，95629ab，0.4.15→0.4.16。保留共享模型池容量，6不是同时推理保证；未重启/恢复真实目标，真实模型/原生与跨项目资源组合未验、passes=false → `docs/testing/2026-11-03-companion-parallel-capacity.md`。

- [2026-11-03] [用户·DESIGN/已确认] R04改为每目标多A并行：默认最大6、设置可调、B自行选择实际并发量；单一设置统一各目标，动态调低不取消在途，程序原子准入与资源冲突校验，旧全局2不再作为隐藏瓶颈。已更新计划/Sprint/feature验收，passes=false；仅设计，运行代码与真实目标未改 → `.harness/registry/decisions/2026-11-03-companion-parallel-capacity.md`。

- [2026-11-03] [用户·BUILD/experimental] 已按“继续R3”交付职责提示/输入与生产统一派发判断：核心4287→486字符，原文/当前约束保留、背景按引用回读，节点完成标准由程序继承。450后端/8实际桥/21前端及TS/UI构建通过，0.4.14→0.4.15。合成输入缩小不能代替真实成本/时延；单目标真实模型接续未验、R03保持false，不恢复目标/R04未做 → `docs/testing/2026-11-03-companion-purpose-context.md`。

- [2026-11-03] [用户·PLAN→BUILD/已授权] 按四批方案登记R01–R04并开始改造，要求参考项目TAOUP技能保持清晰精简；R01统一状态/类型与R02节点原子提交基础已交付（431伙伴/19收尾/8实际桥，0.4.12→0.4.14）。R03职责/提示输入→R04同目标双A→R05复用原长跑监督预算验收继续，未运行真实目标；项目技能直接使用，不安装重复副本。见 `docs/design/2026-11-03-companion-runtime-refactor-plan.md`。

- [2026-11-03] [用户·DESIGN/proposed] 目标运行状态/多A/提示词与代码重构：复用已有目标/节点/工作检查点形成统一运行契约，事实与下一意图区分、滚动补计划；当前全局A最多2且同目标/项目互斥，ready_node和单次派单也限制目标串行。建议四批：状态契约/提交入口→B主流程与分场景精简→同目标独立双A（总量仍2）→长跑与Host监督。固定指南静态展开4287/4909字符，动态历史一并按职责精简；当前并发/检查点基础定向4 passed，仅方案不改代码/目标/Sprint/features → `.harness/registry/decisions/2026-11-03-companion-state-parallel-prompts-plan.md`。

- [2026-11-03] [用户·DESIGN/proposed] A/B自驱主流程复杂度诊断：异步提交和等待投影已实施，当前主要问题是重复认知关口、节点变更责任交叉、旧契约冲突与活跃run进展误判。建议收敛为事件核对→B决定→原子派单/等待→A回报→B验收，复用现有表/消息/Host门，先单目标正常链路和状态写入口，再强化语义进展监督；不增加常驻Agent或硬限模型轮数。既有异步/协调/健康等待/投影定向10 passed；仅诊断文档，不改运行代码/真实目标/Sprint/features → `.harness/registry/decisions/2026-11-03-companion-main-loop-simplification.md`。

- [2026-11-03] [用户·FIX/implemented，真实模型待验] 已落实调研效率首片：最近六页原文优先于旧目录/简报，审计记录实际送入页，重复检测不把未送达页当无新增；新派单指令/节点/等待基线原子保存，健康开跑不立即模型复审，冻结签发前上下文避免吞新要求，变化/错误/控制/到期仍触发。412项不同伙伴回归+8实际Rust桥通过；截图离线18次页送达机会6→18，输入估算仍<16000。未重启/操作真实目标，不宣称7次模型已实测降到固定数；后续职责拆分/结论缓存/旧契约对账仍planned → `docs/testing/2026-11-03-companion-review-delivery-and-pacing.md`。

- [2026-11-03] [用户·VERIFY/confirmed，优化proposed] 截图B调研7次请求/20次读取：真实321.8秒，8唯一页/12重复，6048页读6次但打包后从未送进模型；旧背景先于新读原文保留造成反复回读，最后系统wait。next_task当前兼任验收；后续派单/健康A首轮监督仍2+2次。建议先修原文送达优先级，再按健康巡检/下一步/交付验收分轻重，结论按有效版本增量复用，显式对账旧节点契约冲突；不重加固定两轮限制。仅只读诊断，不改运行代码/真实目标/Sprint/features → `.harness/registry/decisions/2026-11-03-companion-review-efficiency.md`。

- [2026-11-03] [用户·BUILD/FIX/experimental] B定时调研反复无进展：确认3轮模型正常返回却被定时器自身running→evaluating写入导致review_snapshot_changed；修复在途所有者节点协调冲突。用户要求显示独立调研过程，已接只读模型请求/来源读取/片段/决定和失败原因，保留业务上下文隔离。服务unavailable原始错误丢失细节，确认有服务重启窗口，当前health正常，补传输分类与独立恢复清错；未复现历史传输故障，不启动/恢复真实目标。见 `docs/testing/2026-11-03-companion-research-trace.md`。

- [2026-11-02] [用户·DESIGN/proposed] 用户指出A/B自驱优化难以替代真人对最终产物的直观使用感受。建议功能证据/真实任务可用性/用户主观反馈分开；独立试用上下文走实际界面、记录摩擦与时序、同场景原版新版比较，用少量自愿用户反馈校准偏好。先TUI首次启动/输入设置/长任务取消三场景；无需先增加常驻C，模型评分不得冒充用户感受。仅讨论与源码核对，不改运行代码/真实目标/Sprint/features，不采集真实操作。见 `.harness/registry/decisions/2026-11-02-companion-experience-feedback.md`。

- [2026-11-02] [用户·FIX/implemented，原生待验] 全B复审统一约16000估算token输入目标与按需原文协议，保留当前契约/权限/用户要求；较早目录移出有持久引用，跨权限/任务等版本拒绝，所有复审检查点接续、重复无新增正常等待。B总期限300秒/流空闲35秒，补末次活动/累计量/实际usage诊断，不保存思考正文。608组合+8实际Rust桥通过，最后缓存防护56通过；离线状态17.7万→4.2万/决策23.2万→2.8万字符，非实测时延。f192d7f；需重载sidecar，不恢复目标/features不变。见 `docs/testing/2026-11-02-companion-review-input-budget.md`。
- [2026-11-02] [用户·DESIGN/proposed] 结合 DeepSeek Harness《Super-agent 设计探索》五模块（双层架构/事件驱动/多信道/计算状态环境分离/Watchdog）重排伙伴 A/B 架构取舍。核心修正：当前不是"缺 Super-agent 架构"，而是"两套执行模型并存"——对话面 `CompanionBProcessor` 已是 per-conversation worker + 队列消费 + A 完成直接 kick（即 DSH 的 Thread 订阅直通），目标面 `tick → await cycle` 仍是同步串行；且 `start_companion_lane` 已异步返回 run 句柄却被 `wait_for_run` 立刻同步化。建议 P0 三项：①cycle 改提交后返回、run 终止事件唤醒 tick（一个改动同时解决 tick 饿死/异步 ReAct/目标面直通/全局退避升级）；②`waiting_for` 投影 + `last_progress_at` 只读端点（Watchdog 前置，顺序应早于 Host 监督）；③装配 Spill，复用已有 `reviewed_reference`/`goal_review_read` 按需回读（对症 17.6–23.2 万字符复审超时）。不采纳：云端存算分离/BYOM、投机执行、淡化 Session、Router 用轻量模型（采纳职责分离不采纳能力降级）、剥 B 工具、立即分库、立即扩并发。仅源码直读与文档，未运行测试/启动目标/改 features。见 `.harness/registry/decisions/2026-11-02-companion-superagent-alignment.md`。


- [2026-11-02] [用户·VERIFY/confirmed] 14:16/14:20两笔新B复审在单次120秒期限失败，首片段7.4/19.9秒已到、无旧三次格式重试；正文65,329/64,238字符，不能仅归因长度（176,740字符状态复审33.8秒成功）。确认压缩只覆盖next_task，TaskReview/DispatchReview/决策仍全payload（曾231,552字符）；ReAct历史摘要也不压单条大payload。需统一全复审装配/计量/按需读，补末次活动诊断并区分空闲和总期限。仅只读核对与无网络替身，不改运行代码/真实目标/features。见 `docs/testing/2026-11-02-companion-structured-timeout.md` 14:36节。

- [2026-11-02] [用户·DESIGN/proposed] 评审Claude伙伴长跑缺陷分析：建议优先tick/认知解耦、独立监督与合法等待、每目标错误分类和模型计量，再预算/逐项核验/结论沉淀；纠正await/shield/记忆接线及已修复约束的表述。暂缓直接分库、剥离B工具和扩大并发；持久job按目标需要推进。仅源码评审，不修改运行代码、真实目标、Sprint/features，原Claude文档不改。见 `.harness/registry/decisions/2026-11-02-companion-assessment-review.md`。

- [2026-11-02] [用户·VERIFY/FIX/implemented，原生待验] B两次首次复审约362秒失败：TimeoutError误判function calling不支持且不计预算，随后JSON再试两次，各120秒。修为超时计次/不换格式重试/共享总期限；工具参数流心跳避免误判空闲；复审保留当前契约、退役节点/检查点改索引并支持按域node原文回读，增加结构化阶段审计。594 passed/8既有Host桥跳过；需重载sidecar真实模型验证，不恢复已暂停目标，features不变。见 `docs/testing/2026-11-02-companion-structured-timeout.md`。

- [2026-11-02] [用户·BUILD/FIX/experimental] 已修复B读取错误纠正、complete/replan持久验收与当前节点约束、completed待验收拒绝隐式重派/核验失败显式退回、跨轮稳定任务身份/父尝试及原子派单；有效历史A回执版本核对后可用于验收。新增B用户/自驱及A任务实际内容标题、Host刷新与改名保护、修订失效/后台缓存/失败回落、详情完整目标与尝试信息。401后端（含8实际桥）/54前端/25Host及TS/UI构建通过。代码已提交，需完整加载Host/sidecar/UI作真实模型闭环；标题feature保持false，旧状态不自动改绑，不恢复真实目标。见 `docs/testing/2026-11-02-companion-workflow-and-titles.md`。

- [2026-11-02] [VERIFY·confirmed，后续代码已修] B/A真实链路一致性：23:39模型把A工具seq4064拼成B goal-run引用，not_found直接杀整轮，缺可恢复读回执；23:29多行输入与23:47data-root修复正文不同，却同挂e7只读对账节点/同objective，d622口头已验收但仍ready。临时3复现确认跨轮completed待验收仍可新建同任务、正文换任务不换节点；同run重试只建1条，并非并发重复。应补引用纠错、明确节点/契约、验收落账和跨轮尝试关系，不能只改标题或增加模型轮数限制。未改运行代码/真实状态/features，保留TUI在途改动。见 `docs/testing/2026-11-02-companion-workflow-consistency-audit.md`。

- [2026-11-01] [用户·FIX/implemented，原生待验] 按用户确认取消B复审固定轮数与read-budget硬失败：新来源页可继续、重复无新增反馈后正常等待，最近六页原文+引用哈希索引，未完成/旧失败审计及批中回执可跨轮接续，版本/权限/范围/原文失效拒绝。专项34/组合375 passed、8既有桥接跳过；无新费用预算，不恢复真实目标，features不变，需重载sidecar原生验证。见 `docs/testing/2026-11-01-companion-review-budget-audit.md`。

- [2026-11-01] [VERIFY·confirmed，后续已修] B连续 `review_read_budget_exhausted`：真实TUI目标22:51/22:54两轮各三次inspect，第三次被本地复审轮数限制直接判整轮失败，业务工具均未启动；输入无当前/剩余轮数，失败调查虽有审计但仅completed交接被接续，导致下一轮从空简报重复读。现有专项1 passed确认该失败为既定实现；最初建议最终轮交接，用户后续确认取消固定轮数并实施上条修复。查询时目标已paused，排查未改运行代码/真实状态/features。见 `docs/testing/2026-11-01-companion-review-budget-audit.md`。

- [2026-11-01] [用户·BUILD/implemented基础] 事件记忆M01已交付：SQLite账本/原子批次/幂等修订、来源/未知时间/角色/项目范围、普通对话/B-A/legacy原文回查及删除墓碑；29新增/61组合通过，M01基础验收true。尚无自动记录/向量/概览注入/设置或真实历史回填，M02–M06保持planned/false；下一步持续记录/恢复队列，不操作真实B目标。见 `docs/testing/2026-11-01-event-memory-m01.md`。

- [2026-11-01] [用户·PLAN→BUILD/已授权] 已同意拆任务并开始事件记忆：登记M01账本/回读→M02持续记录→M03检索→M04概览/上下文→M05设置→M06历史回填，全部初始false。当前先M01，保留旧伙伴/语音待验；历史只供相关参考，容量约1000–2000字。计划见 `docs/design/2026-11-01-event-memory-plan.md`，真实回填后置，不操作真实目标。

- [2026-11-01] [用户·DESIGN/已确认约束] 认可事件记忆总体方向；要求注入明确标注“历史记忆，仅供参考”，只在当前任务用得上时参考，需要详情再调用工具，不影响无关操作。已补概览/明细工具结果统一标识、历史数据与当前指令分隔、不自行恢复旧目标及相关/无关/冲突/历史命令反例验收；仅文档，未改运行代码/Sprint/features，见 `docs/design/2026-11-01-event-memory.md` §6.1–6.2。

- [2026-11-01] [用户·DESIGN/proposed] 记忆收敛为带时间和来源的简洁事实事件：覆盖系统/Agent对话、项目需求决策任务与结果过程，事件入向量库；周期维护总体记忆并接所有Agent上下文，按需查事件再回原文；设置展示总体/明细/回填状态，功能后全量整理现存历史。用户澄清容量为1000–2000汉字，允许超过实际2KB。已核对LanceDB/普通历史/B-A独立账本/项目存储/语音未持久化缺口，落M01–M06建议顺序与幂等/归因/修订/删除/缺口验收，未实施或付费回填，不改Sprint/features。见 `docs/design/2026-11-01-event-memory.md`。

- [2026-11-01] [用户·DESIGN/proposed] 核实DeepSeek官方dsh-superagent-prototype公开仓库与MIT许可，区别研究原型、内部实现和DeepSeek Harness底座；建议对照事件Eval/订阅直达、任务与执行实例分离、持久effect/回执及提示词版本，不照搬其纯路由主会话替代现有B经理职责。仅调查，未安装/迁移/改功能或Sprint/features。见 `.harness/registry/decisions/2026-11-01-deepseek-superagent-reference.md`。

- [2026-11-01] [用户·BUILD/experimental] 已授权并接入B独立有界复审/调查审计与任务简报交接；执行只接任务/事实/验收/引用及用户约束，原文按需回读，A状态/派发复审复用且不重复调通用复审。停止/改目标/权限/流程/新要求和成果变化使旧交接失效，保留完成节点；修A回执应取最近三轮及避免自等待公告反馈。20专项/361组合/8实际工具桥及最终70针对性通过，真实模型单目标效果/成本待加载新sidecar后验证，新增feature保持false。见 `docs/testing/2026-11-01-companion-isolated-review-context.md`。

- [2026-11-01] [用户·VERIFY/confirmed] 请求查看截图TUI目标B每次唤醒提示词及A↔B原始报文。已只读导出55 run/66消息/63724事件及提示词源码；现有账本/日志未留逐次完整LLM messages/tools/请求参数和provider原始响应，不能精确回溯历史HTTP报文。若后续需要逐次精确分析，应单独设计可控、脱敏、有保留期限的请求/响应追踪；本轮未实施或启动目标，features不变。见 `docs/testing/2026-11-01-companion-tui-transcript-export.md`。

- [2026-10-30] [用户·FIX/implemented] 桌面机器人合盖恢复后表情冻结：确认R3F切never/always归零时钟而paintedAt保留旧值；屏幕与机身改用performance.now连续时基，同步修通知/语音入场年龄。3项新增回归在旧代码全部失败、修复后伙伴19文件/203项及TS/生产构建通过。真实macOS合盖/GPU恢复仍待加载新版界面实机确认，features不变；见 `docs/testing/2026-10-30-companion-animation-resume.md`。

- [2026-10-30] [用户·FIX/experimental] 已按TUI路线审计修复：Host finish immediate事务、持久完成回执/重试及旧written租约对账；A先筛工具后裁剪、保留尾部/原seq/版本与B历史验证；相同流程no-op，变更后保留completed并先原子复审/重排持久DAG，不绕过暂停或未对账任务。339后端组合/8实际桥/15Rust及最终12专项通过、Host构建成功，真实快照53→32证据（原0）。未动真实任务/额度及在途TUI文件，需完整加载新Host/sidecar验证B实际接续与减少重复，features不变。见 `docs/testing/2026-10-30-companion-continuation-repairs.md`。

- [2026-10-30] [用户·VERIFY/confirmed待修] TUI A/B路线审计：53run/657工具中有48条pytest shell（非全无效）；临时库复现A证据先截SSE尾32导致53真实回执→自动上下文0、相同流程新revision也重开completed、写入后finish409只试一次留下written租约（真实A六次busy重试）。v2路线改独立启动器但7节点仍Host必经旧DAG、新任务挂旧核验节点；每轮全量验证缺版本复用。当前额度已5000、12:03 A恢复实现并达83测试，不能继续归因500阻塞。仅审计/三项复现，未改运行代码/真实状态/features或TUI变更。见 `docs/testing/2026-10-30-companion-tui-route-audit.md`。

- [2026-10-30] [用户·VERIFY] TUI目标持续“等待条件”：当前实例只读确认stage=policy_blocked、规则未过期、当前阶段工具usage=500/max=500，无在途B/A。用户11:39“继续啊”触发B聊天复核/更新流程，11:46正文却写“这轮派给A”，实际无新task或投递，末尾才提示未派单，最后派单仍10-29 22:20。待改进阻塞原因与剩余额度的明确展示，以及派单表述须以持久回执为准；当前需用户在目标管理更新工具上限才可自主接续。仅核查/记录，未改运行代码、真实额度、任务或features。

- [2026-10-30] [用户·DESIGN/proposed] 伙伴整机屏幕感知、鼠标操作/指向及同步语音讲解，以PPT演示为首个候选场景；讨论并行感知/执行/语音、音频时钟同步和陈旧动作阻断。延迟仅工程预算，尚未实测、未授权实施或采集，不改变Sprint/features。见 `.harness/registry/decisions/2026-10-30-desktop-live-narration-feasibility.md`。

- [2026-10-30] [用户·FIX/experimental] 伙伴/机器人将格式符号/表情读成一串“星星”。确认正文→TTS缺确定性清理，已在实时分句/共享合成入口及伙伴字幕统一去常见Markdown与装饰emoji，纯符号不合成，保留正文/单位/常见数学，不改原聊天。236后端通过，真实云TTS听感待重启sidecar短测；features不变。见 `docs/testing/2026-10-30-voice-speech-text.md`。

- [2026-10-30] [用户·FIX/experimental] 明确机器人历史应查全部项目及未绑定对话，覆盖旧V05项目限制。已解除历史工具Host/当前项目依赖并保留来源/命中所有权；修mixed窗口被误滤、大于2MiB历史被跳过（上限16MiB+partial）。203后端通过，真实同查询从0到5命中，含两个项目及未绑定，并成功回读。重启sidecar后原生待验，passes不变；B独立账本/其他文件范围不扩大。见 `docs/testing/2026-10-30-voice-global-history.md`。

- [2026-10-30] [用户·VERIFY/待修] 语音历史查不到。确认包括主Agent，开发数据179条主对话均有正数索引chunks（130绑定/49未绑定），9条B仅1旧JSON正文，新B账本未接；3次最近历史查询succeeded，日志无query/results不能确定具体空因。当前项目限定排除未绑定/跨项目，且全库top-k后过滤项目存在漏召回；Host旧Vault scope与实际工作区差异仍待修。只读核对/记录，不改真实数据或运行代码。见 `docs/testing/2026-10-30-voice-history-coverage-audit.md`。

- [2026-10-29] [用户·FIX/experimental] 修复A项目任务回信被全局B父对话绑定误判并置blocked，保留任务版本/阶段校验；普通工具进展遵守登记复审期限，健康wait仅内部记账，状态/用户要求/干预仍公开。真实账本确认同节点重派、420秒复审被提前至约70秒；319组合/8实际工具桥及最终27专项通过。需重启原生验证，当前TUI目标工具额度500/500须更新规则后接续；未重放旧结果或修改真实目标/features。见 `docs/testing/2026-10-29-companion-report-scope-and-review.md`。

- [2026-10-29] [用户·BUILD/experimental] 接齐语音5项应用感知/操作：无需项目读取状态/配置和页面设置导航，文件固定UI实际工作区项目；复用Host回执/审计、幂等、防重复/过期/未保存保护。200后端/30前端/10Rust、TS/生产UI/Host构建通过；需完整重启做真实模型导航短测，新feat-voice-app-control保持false。见 `docs/testing/2026-10-29-voice-app-control.md`。

- [2026-10-29] [VERIFY·待跟进] Host旧app/config.environment与app/state.activeProject取全局Vault，UI可另选项目；本次用workspaceProjectId修文件导航，V03/V05本地文件/记忆scope仍需统一到可信Host实际工作区来源，不能将导航修正冒充全部查询范围已迁移。

- [2026-10-29] [用户·BUILD/experimental] 继续语音第三阶段并选择必要资料/项目知识/记忆/辅助工具，首版接12项：PDF/DOCX/XLSX/PPTX、脱敏应用配置/当前项目已有语义索引/ZIM搜索与读取、当前项目recall/历史搜索/命中窗口回读、受限计算器。Host范围失败不全库回退，原文须本语音会话搜索命中，记忆不touch、索引不后台重建；202后端组合通过，真实模型/Host/索引/知识库/麦克风待验，完整V05目标/结构化项目桥接仍待，passes不变。见 `docs/testing/2026-10-29-voice-context-memory.md`。

- [2026-10-29] [用户·BUILD/experimental] 明确仅接 fetch_webpage、playwright_browse、fetch_json，不接新闻/A2UI预览。已复用到语音独立worker，保留来源/原始缓存时间、有界结果/失败码和插话续行/取消清理；相关后端150项、沙箱外真实网页/独立Chromium/JSON冒烟通过，实际模型与原生语音待重启短测，features不变。见 `docs/testing/2026-10-29-voice-web-readers.md`。

- [2026-10-29] [用户·DESIGN/proposed] 语音联网先复用普通聊天已有只读工具，不新增新闻/天气专用工具或更换搜索。核对后首批建议 fetch_webpage、playwright_browse、fetch_json、fetch_article_previews；文档/项目/历史/数据库与浏览器观察分层适配，禁止整包导入混合写入能力。仅盘点，运行代码及features不变；见 `.harness/registry/decisions/2026-10-29-voice-readonly-tool-audit.md`。

- [2026-10-29] [用户·VERIFY] 原生语音能并行保留新闻/天气查询并分别回报，但用户反馈结果是低质量站点/天气首页，缺具体事实。15:15–15:16日志两次web_search均succeeded，不能由此证明有效结果；现有语音搜索仅query/max_results与标题摘要URL，未绑定已有fetch_webpage，缺新闻日期/来源过滤及结构化天气。建议先补搜索→网页正文→来源/时效核验及天气城市/预报时间语义，再推进记忆/B。未确认实际搜索引擎/返回URL，日志未保存正文；本轮只排查记录，未改运行代码/features。

- [2026-10-29] [用户·BUILD/experimental] 授权继续语音阶段2，已接V03六种只读工具/受管worker与V04短程ReAct、回执复用/慢查询续答和明确取消；文件范围由Host核对，无关时间问题不等旧文件/Host，提示与回答首音分开记录。178后端/98前端、TS/构建通过；实际配置模型/搜索供应商/麦克风待原生短测，V01–V04保持false，B/记忆仍后续。见 `docs/testing/2026-10-29-voice-readonly-react.md`。

- [2026-10-29] [用户·DESIGN/proposed] 追补记忆写入：应像日记一样自动如实保存对话、问题、报错及处理全过程，召回时再筛选，不能只在关键节点由模型remember。建议原始经历→情景目录/摘要→提炼知识→工作记忆；复用运行账本/历史/日志，先审计入口覆盖、截断、轮转与原文回读；不以模型日记替代事实。仅设计追补，未实施或改Sprint/features；见 `.harness/registry/decisions/2026-10-29-memory-activation-and-selection.md` 追补节。

- [2026-10-29] [用户·DESIGN/proposed] 记忆需在相关内容/任务情境下主动召回，并按本轮实际价值筛选：相关但无用可拒绝，弱语义关联但能补约束/避错的记忆也可激活。已核对现有词法自动注入、经验命中晋升及历史语义搜索/原文回读；建议多路召回、作用域/时效检查、独立价值选择器与真实结果反馈，参考 Self-RAG/A-MEM/HippoRAG 2/Graphiti/Mem0。仅方案调查，未选型/实施或切换Sprint，features不变；见 `.harness/registry/decisions/2026-10-29-memory-activation-and-selection.md`。

- [2026-10-29] [用户·BUILD/experimental] 已授权开始语音阶段1：独立查询任务、元数据恢复和有界结果收件箱，ASR创建服务端session，插话仅取消旧回答、轮次拦截迟到请求/音频；关闭语音清理查询且不取消B。138后端/97前端、TS/构建通过，实际工具/worker/ReAct及原生验收后续V03/V04补齐，V01/V02保持false。见 `docs/testing/2026-10-29-voice-tool-lifecycle.md`。

- [2026-10-29] [用户·PLAN/已同意方向] 实时语音接有界ReAct、目录/文件搜索读取/网络搜索/时间/受限只读Shell，以及上下文记忆和B异步委托。用户开口仅撤销播报及当前生成，已启动只读查询由独立管理器保留，明确取消再停止；日常语音不逐句进入B目标历史。本次落设计和5阶段8任务V01–V08，全部planned/false；下一步V01→V02先验证取消边界。见 `docs/design/2026-10-29-voice-tools-and-b-orchestration.md`。

- [2026-10-28] [用户·BUILD/FIX·experimental] 已授权优化B经理式决策，并明确不要默认“保守”：在现有目标/权限内选择最佳且不造成破坏性后果的方案，不确定先查证/小范围验证。共享职责、来源明确的要求/决策、旧流程修订、普通等待纠正与节点接续已实施；真实权限/重大方向/用户暂停保留。自动310通过/8工具桥跳过，原生模型行为待验，未操作真实目标，features不变。见 `docs/testing/2026-10-28-companion-manager-decisions.md`。

- [2026-10-28] [用户·VERIFY/DESIGN·proposed] B应承担项目/产品经理式自主决策：用户定大方向/重大改变并反馈，常规步骤、可逆体验细节、拆分调度、测试验收和阶段后下一步由B判断并落实，不反复转成用户待选项。核查用户已要求单行输入、B仍追问，当前file_write=allow且无正式待决定记录；旧流程含过时事实和确认步骤。建议统一经理职责/决策记录/真实升级条件/旧待办修订；尊重暂停和现有审批策略，截图早于上次最终修复，未改运行代码或真实目标。见 `docs/design/2026-10-28-companion-manager-decisions.md`。

- [2026-10-28] [用户·BUILD/FIX·experimental] 已落实暂停接续首版：A paused/pausing不再假等；控制账本区分用户/B暂停，明确继续先核对，B不得恢复或替代派发绕过用户暂停；每轮有界恢复简报、派发前复审、A运行中限频监督及原子等待写入。后端293/实际工具桥8/前端54及TS生产构建通过。纯聊天解除用户暂停未新增，独立Host看门狗/预算/C仍后置；未改真实任务或features，原生待重启单目标复测。见 `docs/testing/2026-10-28-companion-resume-review.md`。

- [2026-10-28] [用户·VERIFY/DESIGN·proposed] A手动中断后目标仍假等：真实账本task=paused/A run=cancelled，但node=running，reconcile漏paused且tick跳running目标。B已有目标/计划/账本/有界历史证据，但缺暂停事件接续、完整A运行管理和每轮局势变化复审；明确节点的模型前自动派发也缺重新判断。建议先补状态与恢复闭环，再补暂停来源/恢复控制，最后接“事实交接+最新状态+有界B复审”，不生成不可变下一步指令、不每轮全量重读历史。只读核对和临时库复现，9项既有回归通过，未改运行代码或真实任务；见 `docs/design/2026-10-28-companion-resume-review.md`。

- [2026-10-28] [用户·FIX/implemented] 伙伴任务期间15:32宿主AppKit缩放闪退：展开改用1×1缩放步长解除比例，移除零aspect setter；整次切换主线程串行并等待回执/传回错误。Rust检查、伙伴34项/3ignored、原生AppKit100次切换及300次尺寸调整通过；完整Host鼠标拖边回归待重启确认，features不变，见 `docs/testing/2026-10-28-companion-window-crash.md`。

- [2026-10-28] [用户·FIX/implemented] 粉色灯带与光晕仅在实际睡眠闭眼时显示；清醒、困倦、唤醒和菜单时完全隐藏，沿用睡眠柔和呼吸/屏内范围。45项/TS/构建及WebGL六状态确认，原生观感待确认；见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 用户反馈灯带过亮抢眼：降低峰值透明度及自发光，收窄/减淡光晕并减少泛白，作为柔和氛围光突出双眼；保留粉色、屏内范围和四秒呼吸。峰值及小尺寸WebGL确认，原生观感待确认；见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 加强粉色灯带辐射光晕，并按追加反馈将灯带内收到黑屏内侧，光晕按圆角黑屏裁切；移除向水晶框外溢的补光/悬停光晕。四秒呼吸、深蓝紫眼保留，前/左右转头及小尺寸WebGL确认，原生观感待确认；见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 外圈灯带改#FF4DF2粉色并强化呼吸：四秒一轮、透明到粉色再淡出，补光同相；眼睛保留#5B12FF，减少动态时柔和常亮。WebGL五相位及118×102确认，原生观感待确认；见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 眼睛及灯带改为精确#5B12FF，补光和交互辉光同步；状态切换保持同色、呼吸强度保留，20表情与唤醒规则不变。真实WebGL三种状态及118×102确认，原生观感待确认；见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 默认水滴眼改竖向椭圆，常态眼睛统一深蓝紫色#6252DC；需要介入时沿用提示色，灯带/菜单/文字/外壳不改。保留20样式和90秒困倦/3分钟睡眠规则，WebGL浅深底及小尺寸确认，原生观感待确认。见 `docs/testing/2026-10-28-companion-indigo-eyes.md`。

- [2026-10-28] [用户·FIX/implemented] 普通停止/等待不再立即睡眠：清醒90秒后困倦、180秒后睡眠，鼠标靠近/悬停/点击键盘和状态变化唤醒，保持真实状态文字与自主开关；忙碌/告警优先、清醒期保留表情轮换。伙伴147/TS/构建及WebGL计时/唤醒通过，原生观感待确认。见 `docs/testing/2026-10-28-companion-rest-wake.md`。

- [2026-10-28] [用户·FIX/implemented] 参考用户6个emoji新增仅双眼表达的晕眩、无奈、瞪眼、委屈、疑惑、气鼓鼓，原14款增至20款（普通眨眼不计）；新增样式在安静待机短暂出现，保留真实状态与菜单交互。状态8项/设计检查/WebGL六款及实际小尺寸通过，原生观感待确认。见 `docs/testing/2026-10-28-companion-eye-expressions.md`。

- [2026-10-28] [用户·FIX/implemented] 机器人后壳左右近似平行，前后宽度2.8→2.62（约6.4%轻收），替代此前约68%收窄；保留上下弧线、厚边水晶材质与正常转头范围。WebGL正常左右/俯视/118×102确认背部可见，原生观感待确认。见 `docs/testing/2026-10-28-companion-shell-width.md`。

- [2026-10-28] [用户·deferred] B同时通知A/C、A执行时C制定验证方案、C独立验证、B验收决策再循环的扩展保留后续评估。当前先实施B→A基础及时派发，不增加C运行入口。记录见 `docs/design/2026-10-28-companion-delegation-delivery.md`。
- [2026-10-28] [BUILD·experimental] 已接节点默认A/重执行前投递和B调查轮内companion_task_dispatch，成功交接结束当前轮、保留B完整工具和证据验收；后端207/界面38及生产构建通过。回应下方2026-10-27委派核查，真实模型单目标原生短测仍待完成；见 `docs/testing/2026-10-28-companion-timely-delegation.md`。

- [2026-10-27] [VERIFY·待实现] 当前TUI目标无A任务/run/消息；已完成B轮99工具（15写入+8编辑均成功）后才返回plan。确认ReAct先完整执行、delegate_a后置，工具循环内无新派发入口，发布流程缺A职责；应前移任务归属并接循环内异步消息派发，保留B完整工具，补真实委派验收。只读核查，未中断任务/改运行代码；见 `docs/testing/2026-10-27-companion-delegation-audit.md`。

- [2026-10-27] [用户·FIX/implemented] 伙伴状态500：候选评测非空时内层result覆盖外层决定列表，导致dict.append异常；修复变量冲突，带评测接口先复现后通过、组合66通过，实际manifest临时库路由返回200。需重启sidecar加载，features不变；见 `docs/testing/2026-10-27-companion-state-evaluations.md`。

- [2026-10-27] [用户·FIX/implemented] 补伙伴B工具及render_ui的中英文名称与用途，设置新增伙伴专用9项和共享发现/历史4项清单，标明适用上下文与兼容入口；目录7/展示55/类型/生产构建通过，features不变。见 `docs/testing/2026-10-27-companion-tool-catalog.md`。

- [2026-10-27] [用户·FIX/experimental] B推进TUI目标被旧七列候选表和新增源码无入口阻塞：已补事务迁移/真实SQL错误、新建单文件隔离评测及批准应用/回退；自动回归通过，用户重启并启用原目标续测。证据见 `docs/testing/2026-10-27-companion-source-unblock.md`。

- [2026-10-26] [用户·VERIFY/FIX] 带新日志复现“说5、6句只答一次”：22:19–22:21实际7条final，仅1条提交，其余6条因ASR结束比本地VAD晚21–92ms而被after_local_end丢弃；采音/连接正常。已对结束匹配加200ms有界容差、不增加等待，保留文字确认/旧结果过滤；85项前端及TS通过，真实复测待确认。见流式语音测试文档22:24补充。

- [2026-10-26] [用户·VERIFY/FIX] 偶发说话后无回答；21:47–21:50后端多次模型/TTS HTTP200且无warning/error，不能证明所有话都提交或流完整。确认伙伴入口漏装UI日志桥、识别过滤静默；已补落盘、采集心跳、过滤原因、回答关联ID/完成取消/超时类型，不改识别策略。根因待重启原生复现，feature不变，见流式语音测试文档22:05补充。

- [2026-10-26] [用户·FIX/implemented待复测] 用户确认准实时双工基本可用，反馈环境杂音误打断及首次回答等待偏长。改本地VAD候选+时间戳ASR有效文字确认插话、底噪下限；首片24字/短边界与TTS连接复用，并补分段耗时。后端122/前端91及生产构建验证，真实改善待重启短测，features不变。见流式语音测试文档21:40补充。

- [2026-10-26] [用户·BUILD/experimental] 授权第二步已实施：持续双向ASR、get_llm流式短句、TTS PCM增量播放及本地插话取消/旧代次丢弃；机器人独立媒体会话与会话内多轮，不再每句话投B。后端121项/前端最终95项、扩大182项及生产构建验证；原生新播放路径/真模型首音与插话听感待短测，feature保持false。见 `docs/testing/2026-10-26-streaming-voice-dialogue.md`。

- [2026-10-26] [用户·DESIGN/证据修正] 用户指出声学验证已做；提交历史确认设置回声自检和播放期间人声测量已有实测记录，后续复用，不重复从零安排。剩余验证是语音回路播放状态、真实停播及流式对谈集成，见全双工审查20:54补充。

- [2026-10-26] [用户·DESIGN/偏好] 用户要求实时语音基于历史聊天、长期记忆与项目上下文；若独立ASR＋文本LLM＋TTS可行则优先保留。补充评估确认级联流式可满足可打断持续对话，当前建议优先验证该路线；先原生媒体/AEC，再真流式对谈、同源记忆、异步B桥，端到端服务保留备选，尚未授权实施。见全双工审查20:48补充。

- [2026-10-26] [用户·DESIGN/proposed] 审查 spike/fullduplex-voice：现有常驻采音→逐句ASR→B工作流→旁白整段TTS不满足实时对话；确认播放状态未接打断、挂件卸载播报触发器、分段器未接生产路径。建议独立实时语音会话+异步B任务桥，先验证语音再接任务/状态；未决定供应商或实施，56项局部测试通过但无真音频验收。见 `.harness/registry/decisions/2026-10-26-fullduplex-voice-review.md`。

- [2026-10-26] [用户·BUILD/experimental] B自主推进按目标独立启停，方便先只测试一个目标；新建目标和旧active首次迁移停止，保留历史与检查点，系统默认目标也单独控制。代码/自动化已交付，原生模型短测待确认，见 `docs/testing/2026-10-26-companion-per-goal-activation.md`。

- [2026-10-26] [用户·FIX/implemented] 透明塑料/水晶材质增加深色厚边：青蓝正视面透光、转角/掠射渐深青黑，白色部分烟灰吸收边并保留高光；降低内胆与均匀照明漂白。TS/真实WebGL浅深底与118×102确认，原生观感待确认。

- [2026-10-26] [用户·FIX/implemented] 下半白壳及底座与前框统一水晶效果：局部透射、低粗糙度和半透明层次；让下半内胆留空，保留青蓝上壳与原轮廓/交互。真实WebGL侧面和118×102确认，原生观感待确认。

- [2026-10-26] [用户·FIX/implemented] 屏幕外圈白框改浅色半透明水晶效果：透光、低粗糙度、清漆边缘高光与折射厚度，保留屏幕/眼睛和全部交互。浏览器材质预览验证，原生观感待确认。

- [2026-10-26] [用户·FIX/implemented] 修复机器人仅能单侧转头：默认展示倾角只用于未收到指针/减少动态，水平跟随以正面为中心左右各约35.5°；真实WebGL左右/居中角度与118×102截图核对，交互状态13项/类型/构建通过。原生鼠标实测待确认。

- [2026-10-26] [用户·FIX/implemented] 按用户红线修正背壳为饱满外凸弧，上肩缓降、底部外包、后端圆滑闭合，取代此前S形内凹细尾；上下双色与前框/交互保留。原生观感待确认，见 `docs/testing/2026-10-26-companion-candy-shell.md`。

- [2026-10-26] [用户·FIX/implemented] 伙伴后背改向后收窄变矮的圆润楔形，上半青蓝半透明、下半乳白半透明；同形内胆不再透出旧方盒。保留圆角前框/眼睛/交互/118×102，TS/交互状态13项及WebGL前侧/侧转/实际尺寸通过；原生观感待确认。

- [2026-10-26] [用户·FIX/implemented] 伙伴奶白前框改明显大圆角，玻璃/屏幕/灯带轮廓同步；使用轮廓挤出避免薄圆角盒体的半径钳制，保留配色、尺寸与拖动。交互/状态13项通过，原生观感待确认。

- [2026-10-26] [用户·FIX/implemented] 伙伴屏幕支持轻点展开与按住移动拖动，超过5px才交原生拖窗，拖后不误展开；外观参考用户早期iMac图片，改青蓝半透明圆润壳、奶白框、细灯带和小底座。伙伴UI86/TS、真实WebGL及模拟拖窗链通过，原生移动/跨平台观感待验，保留118×102/仅眼睛表情/状态变化单次通知。见 `docs/testing/2026-10-26-companion-candy-shell.md`。

- [2026-10-25] [用户·FIX/implemented] 伙伴机器人仅用眼睛表达表情：删除中间圆圈所在的整块嘴部和睡眠字样，新增单眼眨、好奇、专注、半睁困倦、星星眼；沿用118×102及状态变化单次通知。TS/状态8项及真实WebGL三眼神截图通过；原生观感待确认，features不变。

- [2026-10-25] [用户·FIX/implemented] 桌面伙伴外观精修：挂件从176×152缩为118×102，保留立体电视身份；表情放大、待机自然变化和悬停回应，状态仅变化时屏内单次滚动，移除屏外提示。UI81/TS/构建/Rust检查及模拟WebGL通过；原生透明窗口/实际拖动点击待重启确认，未改自主逻辑及feature状态。见 `docs/testing/2026-10-25-companion-robot-refinement.md`。

- [2026-10-25] [用户·BUILD/第二阶段] R04具体方案先完善再求决、方案同意与一次执行批准分离已交付；R05已有macOS单文件Host隔离候选/双版本固定专项评测/独立应用决定/应用回退及恢复核对（experimental）。R04 true，R05原生真模型链待用户短测；新建/多文件和跨平台评测不冒充完成。普通主对话不再顶层依赖新增提案类型。见 `docs/testing/2026-10-25-companion-r05-source-variants.md`。

- [2026-10-25] [VERIFY] 主对话ChangeProposal导入失败：运行sidecar早于新增类型提交，旧core模块缓存与新goal_work延迟导入混用；独立进程精确复现，新进程导入/专项4项通过。重启sidecar后需复测，未改运行代码或用户库。见 `docs/testing/2026-10-25-chat-change-proposal-import.md`。

- [2026-10-25] [用户·FIX/implemented] 已修复goal_procedure/goal_work_ledger已复现的契约问题：显式schema/嵌套正文、按operation必填、具体reason/summary错误、真实版本冲突重读提示；摘要不截断、详情保留data。新增15项回归，专项37/共享组合289通过；不改feature/用户库，原生B纠错待重启观察。见 `docs/testing/2026-10-25-companion-tool-contract-fix.md`。
- [2026-10-25] [VERIFY·已跟进修复] 用户截图的goal_procedure/goal_work_ledger重复报错已在实际公开工具记录和临时库复核：save漏reason却报invalid_procedure_revision，摘要581/531字符超过400却只报invalid_work_summary；工具schema未充分公开要求。同轮inspect/switch均成功。14:42仅核查，用户后续授权修复已交付，见上条FIX；原始证据见 `docs/testing/2026-10-25-companion-tool-contract-audit.md`。
- [2026-10-25] [用户·BUILD/implemented·部分experimental] 已按“开始第一阶段”交付R02/R03：B只读查询A状态与公开进展、持久修订A消息、版本撤销和取消、同步工具完成后保留真实结果、异步不明结果核对、重启不重放旧动作；未剥离B工具或新增日常审批。Python组合273/控制专项13/跨语言6、Rust18和Host构建通过，原生短测待用户。R02 true，旧C05/I02保持false，见 `docs/testing/2026-10-25-companion-r03-execution-controls.md`。
- [2026-10-25] [BUILD/implemented] R01修复无项目A的NULL项目与default工作区桶不匹配，核对任务/目标/阶段/节点及实际资源项目，防止空项目变任意项目授权。Rust伙伴17/Python210/显式Python→Rust真实工具联动6通过；原生真模型归R11。新R01 true，旧C/I完整验收未代替；下一项R02消息收口与状态查询，见 `docs/testing/2026-10-25-companion-r01-tool-bridge.md`。

- [2026-10-25] [用户·PLAN→BUILD] 已授权重新核对早期C01–C07与后续方向并迭代。现将C01–C04保留收口、C05继续补齐、C06旧固定布局由目标会话/A浮层替代、C07与I08合入R11；通用I05–I07复用，旧来源专用方案不重做。新增R01–R10细化项，首轮从无项目A的真实工具门对齐开始。旧feature原文/passes保留，计划见 `docs/design/2026-10-25-companion-replanned-delivery.md`。

- [2026-10-24] [用户·RETRO/proposed] 总体核对伙伴剩余缺口：通用I05–I07与目标/调度已实施，但自身代码隔离实施、技能工具晋升、完整行动边界/离线原生决定、长期进展监督/费用预算/后台服务、A2UI回传及组合长跑未收口。另确认Python允许无项目A而Rust工具门以SQL等号比较NULL项目，存在跨层不一致，内存SQL复核未修复。建议先收口真实工具执行与提案落地，再产物生命周期/治理长跑；仅复盘，未改运行代码或功能状态。见 `.harness/registry/decisions/retro-2026-10-24-companion-gap-review.md`。

- [2026-10-24] [用户·FIX/implemented] 自身 edit_file 的 runtime_change/supported=false 提案及 src-tauri 保护区拒绝被误解为所有编辑禁用，提案未说明改动且同意按钮灰掉。已展示原文/拟改内容、标明收益/验证缺失、以「让B补充方案」版本化交回取代不可执行批准、细化Host路径拒绝原因；保留全部保护边界。Python伙伴192/UI目标页13/Rust策略9/TS构建通过。自身代码隔离执行链仍未完成，原生回交方案待验证，见 `docs/testing/2026-10-24-companion-change-proposals.md`。

- [2026-10-24] [用户·FIX/implemented] 自主启用后用户目标「等待下一轮」、默认目标「等待触发」且均运行0轮。只读确认旧普通B失败收件被用户优先判断永久保留，默认已有18条证据。已修失败决定不重放/安全消费/不改A终态、失败消息不阻塞目标调度和等待原因/首轮/定时标签；Python伙伴191/UI工作台32/TS/构建通过，真实库副本两目标ready。原库未改、真模型待重启短测；features不变。见 `docs/testing/2026-10-24-companion-inbox-wake.md`。

- [2026-10-24] [用户·BUILD/implemented] 用户确认通用账本和目标技能流程大方向，细节后续测试调整。已按 I05→I06→I07 交付通用账本、流程生成/公开修订、版本执行核验/定时继续/验证后模板复用，独立三项通用 feature 验收通过；Python伙伴全量186通过，原生模型短测待用户、I08未做。见 `docs/testing/2026-10-24-companion-ledger-procedures.md`。

- [2026-10-24] [用户·DESIGN/proposed] I05 改为由 B 自主管理内容的通用工作账本，参考 harness 决策索引；I06/I07 改为按目标生成/复用、告知用户并可调整的技能式流程，自我改进仅为一种。建议保留系统持久身份/执行回执/恢复/触发/授权底座，流程内容自主、已授权日常动作无需逐项审批，成熟流程再沉淀共享技能。替代上一条部分规划建议，未改代码或features，见 `.harness/registry/decisions/2026-10-24-companion-agent-ledger-playbooks.md`。

- [2026-10-24] [用户·DESIGN/proposed] 用户目标还包括金融监控、研究、日常管理和营销，I05/I07 不能全部套系统自我改进流程。建议分离通用目标运行/增量证据、领域执行与默认自我改进：I05 来源机制可扩展且适配分批交付；I06 增通用周期评估协议、保留默认专项；I07 保留进化专项，业务成果另行规划；I08 增不同目标模式组合验证。仅记录建议，未改代码/feature 状态，见 `.harness/registry/decisions/2026-10-24-companion-general-goal-capabilities.md`。

- [2026-10-23] [用户·BUILD/implemented] 已按确认实施每目标独立 B 自主会话：目标注册/Host owner/动态项目、阶段消息与用户插话、A 回执与工具轨迹归属、旧 home 历史投影/只读、目标入口和独立暂停。保留 I04 公平调度及 A 并发；Python155/补充39/新模块12、Rust28、UI55/TS/构建通过。原生短测待用户参与，未开始I05，见 `docs/testing/2026-10-23-companion-goal-conversations.md`。

- [2026-10-23] [用户·DESIGN/proposed] I05 前讨论每个长期目标对应一个可交互 B 自主会话，默认目标也独立；建议共享 B 运行角色/公平调度、按需派 A，避免每目标永久占 A。现有 goal/phase 上下文隔离可复用，home 消息/run/控制仍需完整路由改造；旧记录保留，迁移不猜归属。仅讨论未实施，见 `.harness/registry/decisions/2026-10-23-companion-goal-conversations.md`。

- [2026-10-23] [用户·BUILD/implemented] 用户确认此前修复已测试并授权 I04。已接 B/A 两层持久 3:1 公平接纳、用户组等待补偿、空份额借用、无证据/待审/预算/冷却/项目锁排除、资源等待自动恢复和调度详情；Python132/补充52与16、Rust8、UI54/补充25、TS/构建通过。原生组合长跑与精确成本治理未由本项完成，下一步 I05，见 `docs/testing/2026-10-23-companion-i04-scheduling.md`。

- [2026-10-23] [用户·FIX/experimental] 日常工具不应因目标级适配白名单被列为不可批准的“待你决定”；仅实质方向/界面/自身运行代码调整需意见。已恢复普通工具沿用会话权限、默认常规文件修改自主、旧 pending 技术待办自动归档并继续判断；人工决定保留。Python126/Rust7/UI52/TS/生产及宿主构建通过，需完整重启后实测，见 `docs/testing/2026-10-23-companion-routine-tools.md`。

- [2026-10-23] [用户·FIX/experimental] 默认目标启用但没有新执行：实时观察仅采集自主开启后的主运行，历史材料未接入，实际观察/目标轮数均为0。补近7天最多16条主运行元数据和持久完成游标、启用即时唤醒及明确等待状态；Python104/UI25/TS通过，真实模型待重启验证。完整历史对话/项目日志的版本化阅读仍归 I05，见 `docs/testing/2026-10-23-companion-default-wake.md`。

- [2026-10-23] [用户·PLAN/planned] 用户目标优先但默认自我改进也应持续推进，取代严格空闲调度；补历史对话/项目需求任务/日志的版本化阅读进度，目标级自主/询问规则和离线持久待办，受控自动技能/工具沉淀，UI/可进化运行时代码默认修改前询问。按 I01–I08 登记未完成功能，具体配额等为验证初值；未改运行逻辑，见 `docs/design/2026-10-23-companion-autonomy-iteration-plan.md`。

- [2026-10-22] [用户·DESIGN/proposed·修订] B 自主历史管理改为自动：新目标建立独立上下文，多目标调度自动路由；目标实质变更新阶段、完成/替换后自动归档，不要求用户点击清理。补充要求/暂停恢复/优先级变化不盲目重开，旧 A 回执按目标/阶段隔离。替代此前手动归档主入口建议；未实现，见 `.harness/registry/decisions/2026-10-22-companion-history-archive.md`。

- [2026-10-22] [用户·DESIGN/proposed] B 自主历史需可归档并开始新阶段，避免旧错误目标/对话/任务摘要影响后续判断。建议保留审计、上下文阶段隔离、处理在途与迟到 A 回执，并把结束目标与归档历史分开；现有 B 对话仍读取近期消息/任务，目标循环使用独立目标证据请求。仅源码评估，未实现/清理数据，见 `.harness/registry/decisions/2026-10-22-companion-history-archive.md`。

- [2026-10-22] [用户·BUILD/experimental] 长期目标设置管理移到伙伴窗口独立页面，参考 `AB_task`，顶部分开协作对话/目标管理；接现有账本的来源/历史筛选、搜索、目标折叠、子任务看板与原有管理动作。保留草稿、后台执行和 A 任务回跳；授权队列提到共享外壳，局部强调色提高对比度。30 项 UI/TS/生产构建通过，真实 Tauri 体验待用户验证；见 `docs/testing/2026-10-22-companion-goals-page.md`。

- [2026-10-22] [用户·DESIGN/proposed] 参考 Claude Science 长跑机制，为 B/A 补独立 Host 存活/进展监督、执行租约/代次与工具门禁、统一预算、在途取消及恢复对账。保留 B 完整 ReAct，定时检查不等于定时调用模型；具体阈值和扩大并发待验证。本次仅评估，未实现/排期/启动长跑，见 `.harness/registry/decisions/2026-10-22-companion-runtime-governance.md`。

- [2026-10-22] [用户·BUILD/experimental] B 目标来源、分解与持续改进循环按 G01–G06 拆分并接入基础实现：用户多目标/建议确认、固定默认目标、真实主运行观察、问题分类去重、子目标依赖/验收、A 2/每目标1/每项目1 队列、B 验收/诊断/再规划和管理入口。Python136/UI43/TS/Rust/构建通过；真实模型、Tauri 长跑和实际改进收益待验。见 `docs/design/2026-10-22-companion-goal-implementation.md` 与 `docs/testing/2026-10-22-companion-goal-loop.md`。

- [2026-10-22] [用户·FIX/experimental] B 的未绑定日常对话被错误要求选择项目：项目前置检查误扫描了含长期项目目标的内部信封。已让检查只读取当前触发消息，并把绑定横幅限制到最新用户轮次的真实项目选择事件；Python50/UI12/TS 通过，真实模型/桌面重发待验。

- [2026-10-22] [用户·BUILD/experimental] A 结果包装 JSON 和转义换行泄漏到中/右栏；B 的 render_ui 未显示；全局 B 缺少动态项目上下文，edit_file 等项目工具不可用。已补服务端最终包装提取、历史 A 消息展示兼容、A2UI 快照外置渲染，以及 B 轮次级 switch_project（Host 冻结作用域、加载规则、重建工具、每工具前复核；A 任务独立）。Python85/UI14/TS/生产构建通过，真实桌面和模型跨项目验收待做；伙伴 A2UI 的 L2 表单回传仍未接。见 `docs/testing/2026-10-22-companion-output-and-project-switch.md`。

- [2026-10-22] [用户·DESIGN/experimental] 用户可同时设定多个 B 长期目标，B 应有限并发地调度多个独立 A 任务；Stitch `docs/design/stitch_/AB_agent/` 与 `AB_task/` 作为视觉参考，真实功能仍以产品需求和运行账本为准。第一版建议 A 总并发 2、每目标运行 1 个 A、同项目写入任务互斥，数值待负载验收。现有三列工作台已作视觉调整；多目标存储、持久公平队列和目标总览均未实现，见 `docs/design/2026-10-22-companion-multi-goal-workbench.md`。

- [2026-10-22] [用户·DISCOVER] 重新定义 B 长期目标：用户在 B 对话或目标入口设定主目标；无用户目标时使用固定的 Trilobite 自我改进默认目标，B 观察主智能体真实对话与执行来发现问题，不任意生成顶层目标。主目标需拆成可验证子目标，按“观察→发现→执行→评估→再规划”持续迭代；执行失败应回到 B 诊断。六项规划切口与现状差距见 `docs/requirements/2026-10-22-companion-b-goal-hierarchy.md`。仅 proposed，未实现或排期；现有从项目摘要自行形成欲望的 experimental 设计需重订。

- [2026-10-21] [用户·BUILD/experimental] 全局 B 派 A 遇 `project workspace unavailable` 404；自主等待不能依赖用户手动点击继续，控制应为启用/停止开关，并明确长期欲望与目标的关系。已区分逻辑项目与本地工作区、接任务草稿根及证据唤醒，持久化自主开关并显示欲望四要素；原生窗口长跑、项目文件授权与停止时在途轮次仍待实测。

- [2026-10-21] [用户·DISCOVER] Android 手机经 USB/无线连接，由 Agent 操作 APP。建议 ADB + 控件结构/截图的单步验证闭环，USB 单机先行、无线随后；仅 proposed，未连接设备/实现/排期。见 `docs/requirements/2026-10-21-android-device-control.md`。

- [2026-10-21] [用户·BUILD/experimental] B 的自主 home 不应固定绑定单个项目；B 要能观察所有已登记项目并自行选项目深入调查，A 执行时使用任务级项目作用域。已改 home 界面和新绑定门、目录分页、按 ID 只读项目结构及 UTF-8 文件调查；本次接入 B 选项目、Host 固定 A 任务作用域、A 按任务项目运行与右栏项目显示。旧绑定解除迁移、B 自己跨项目写入轮次、完整版本门和真实桌面双项目验收仍待实施。方案见 `docs/design/2026-10-21-companion-global-project-scope.md`，`feat-companion-desire-runtime` 保持未验收。

- [2026-10-20] [用户·DESIGN] 讨论 B 委派 A 后的暂停/休眠、A 返回是否作为 B 新轮次、运行中用户插话及 B 主动查询 A 状态。提议采用事件驱动等待：B 本轮结束但会话保持可接话；A 结果/阻塞唤醒 B；补只读状态查询与关键进展事件，普通进展不触发高频模型轮询。方案见 `.harness/registry/decisions/2026-10-20-companion-b-waiting-status.md`，尚未实现/验收；B 长期欲望仍延期。

- [2026-10-20] [用户·BUILD/experimental] 用户实测 B 收到“继续吧”后自行完成项目工作，没有委托 A；同时中栏看不到 A→B 原始回复。已加强 B 的默认分工提示（继续已有 A 任务或落实项目改动时优先交 A），保留 B 的完整工具权限；中栏从可信账本镜像 A→B 消息并可跳到右栏任务。模型是否按偏好委托仍待真实桌面验证。

- [2026-10-20] [用户·范围确认] B 的长期自主“欲望”仍按此前决定留待后续设计；本阶段先收口用户驱动的 B/A 分工和消息可见性，不把当前任务契约冒充持久欲望。

- [2026-10-20] [用户·BUILD/experimental] 伙伴 B 对话开始后仍需首次绑定项目，并在忘记绑定但请求查看现有实现或操作仓库时给出可操作的选择提示。已开放已开始但未绑定会话的首次绑定、在三列工作台常显项目选择入口，并让 B 在明确仓库工作请求前暂停派单；真实桌面及绑定后重发任务仍待 C07 验收。

- [2026-10-20] [用户·BUILD/experimental] 伙伴 A/B 的 ReAct 工具调用过程需像主 Agent 一样可见，伙伴输入区需会话模型与思考深度。已接 Host 门禁的 B/A run 事件重放，在中/右栏按轮次显示思考、工具输入/输出与状态；会话级模型/深度对 B/A 后续轮次共用。真实 Tauri 运行、授权弹窗和多轮过程仍待 C06/C07 实机验证，见 `docs/testing/2026-10-20-companion-run-trace.md`。

- [2026-10-20] [用户·BUILD/experimental] 明确伙伴 A/B 都是完整 ReAct 智能体：B 可自己调查/调用已授权工具，通过普通消息给 A 派任务；A 独立 ReAct 后回复，执行期间 B 可继续与用户对话。已纠正 B 无工具决策路径，真模型/桌面并发和副作用版本门仍待 C05/C07 验收，长期自主欲望仍延期。

- [2026-10-20] [用户·BUILD/experimental] 伙伴 A/B 持续任务需可停止与继续。现已接任务级控制：运行中停止在当前 A 轮次结束后生效，恢复保留消息游标；完整的工具提交前版本门、未知副作用对账和真实桌面验证仍归 C05/C07，不把停止按钮当作即时撤销已开始的外部操作。

- [2026-10-20] [用户·界面反馈，已落实] 伙伴窗口只保留三列工作台；移除旧版对话、自驱轨迹和重复的语音设置入口，语音设置仍在主设置页。旧数据先保留，避免界面收口时丢失历史。

- [2026-10-19] [用户·DESIGN调查] **SNN时间序列模型**：核Microsoft SeqSNN、TS-LIF、SpikingSSM论文/作者代码；可研究事件时序预测与新奇信号，但预测误差不等于个人价值，时序状态不等于持续学习；未核即用权重/未训练或部署，见 `.harness/registry/decisions/2026-10-19-snn-temporal-models.md`。

- [2026-10-19] [用户·DESIGN调查] **持续感知学习具体组件与用法**：拟先应用文本/OCR+BGE+River+SQLite跑通注意力学习，再按需加MobileCLIP2-S0、Silero VAD/whisper.cpp，CLAP后置；区分识别与价值判断，明确教师初始化/延迟用途反馈/低分抽查、检查点和重启恢复。仅Proposed、未安装/采集/训练，见 `docs/design/2026-10-19-perception-learning-stack.md`。

- [2026-10-19] [用户·DESIGN调查] **持续感知学习不绑定SNN**：比较在线分类/回归、上下文赌博机、小型时序模型、预训练适配与情景记忆。建议预训练感知+轻量在线注意力基线，用实际用途反馈更新，并与规则/SNN比较；记忆和隐藏状态不等于参数学习。仅Proposed，未改实现。见 `.harness/registry/decisions/2026-10-19-perception-learning-alternatives.md`。

- [2026-10-19] [用户·DESIGN调查] **SNN预训练可复用资源**：核作者仓库Spikingformer权重入口、SpikeCLIP图文对齐代码（未核完整checkpoint）、MobileCLIP2/CLAP编码器、SHD/SSC/AudioSet/Ego4D/GUI数据及ANN2SNN。建议冻结预训练表征+离线训练小型时序注意力，再在线个性化；公共识别集不提供个人价值标签，旧Rust权重不兼容大网络。仅调查、未下载/部署/训练。见 `docs/research/2026-10-19-snn-pretraining-options.md`。

- [2026-10-19] [用户·DISCOVER追补] **感知SNN冷启动**：仿生结构不足以提供可用兴趣判断，需要初始内容；方案须区分预训练感知表征、认知/记忆关切和经序列监督训练的SNN注意力先验，再做个性化持续学习。当前52条工具fixture不是多模态知识基础；未选型/下载/训练。见 `docs/requirements/2026-10-19-continuous-perception-attention.md` 冷启动节。

- [2026-10-19] [用户·方向重定/DISCOVER] **SNN主线转向持续环境感知与可学习注意力**：大模型推理已有能力，核心缺口是用户主动输入之外的视觉/听觉等持续输入，学习筛选值得观察/记忆/提交认知的信息；兴趣由关切、预期、学习进展和实际用途反馈塑造。工具习惯不再作为下一设计主线，现实现保留；旧Organism已退役仅历史参考。新增需求为proposed，未启动采集/未改代码与features。见 `docs/requirements/2026-10-19-continuous-perception-attention.md`。

- [2026-10-19] [用户·BUILD/experimental] **SNN执行后奖励与处罚闭环**：正常答复后当前模型逐步复盘，引用校验后+1/-1/0；Rust真实读出权重有界更新/概率方向与旧回放门控，负面场景持久暂缓、旧在线错误标签失效，新独立教学晋升恢复。设置区分建议/训练/当前应用。160后端、96前端、Rust8/Clippy及构建通过；组件已补开发目录，需完整重启，真模型质量/长期保持待验，features不变。见 `docs/testing/2026-10-19-snn-outcome-feedback.md`。

- [2026-10-19] [用户·BUILD/experimental] **SNN总开关及自主结果判断**：用户要求可开启/关闭，结果明确SNN来源并由大模型判断，无效忽略/剔除。已独立持久总开关，关闭预测/工具/采集/训练、保留模型及学习偏好；真实执行后当前模型单次筛选，主分析只注入有效成对工具消息，原审计保留，设置显示理由。135后端/95前端、类型/构建与明暗宽窄夹具通过；需首次重启，真实判断质量/纠正训练待验，features不变。见 `docs/testing/2026-10-19-snn-switch-evidence.md`。

- [2026-10-19] [用户·FIX/experimental] **SNN无关取证干扰与上下文污染**：用户截图6次自主调用且模型自述无明确需要；新增晋升前缀的同项目/同任务逐步准入，未知/多轮/附加上下文只预测，最多2次调用、失败即停，当前模型正文摘录最多4KiB，历史透传source但不重放SNN正文。116后端/82前端、类型/构建通过；学习保留，真实纠错训练闭环仍planned，需重启后实测，features不变。见 `docs/testing/2026-10-19-snn-execution-guard.md`。

- [2026-10-19] [用户·BUILD/experimental] **SNN 教师审查与只读前缀学习**：当前会话模型额外审查一次，四项条件/逐步引用通过才本地训练；真实 folder/glob/读取窗口随模型晋升与回退，保留旧基线并加候选干扰门。78后端/77前端、类型及隔离Rust再次自主两步→defer通过；面板区分审查/训练/启用。真实教师质量与日常持续适应待重启实测，SNN干预后教学/用户显式纠正/扩容仍planned，features不变。见 `docs/testing/2026-10-19-snn-teacher-review.md`。

- [2026-10-19] [用户·FIX/implemented] **Agent @ 文件名搜索漏掉已有文件**：原弹窗误用仅收录UTF-8文本/代码的全文索引，且使用全局浏览项目而非对话绑定项目，导致Excel/PDF和非当前浏览项目文件不可搜。已改为绑定项目内递归文件名/相对路径片段匹配，不读正文、不依赖索引；中文、大小写、括号和嵌套路径及外部符号链接边界有回归，待重新构建并重启桌面后实机复验，features不变。

- [2026-10-19] [用户·VERIFY] **Claude 已压缩会话无法继续**：`_maybe_compress` 将摘要 SystemMessage 插在用户消息后，当前 langchain_anthropic 本地序列化抛出 `Received multiple non-consecutive system messages.`；42条离线问答精确复现，压缩前通过。后续 FIX 已将摘要改为普通历史上下文，84 passed/2 skipped；同协议的非Claude模型也受影响，待重启后原会话验证，features不变。见 `docs/testing/2026-10-19-claude-system-message-compression.md`。

- [2026-10-18] [用户·VERIFY/FIX] **SNN 使用多轮仍在线训练为零**：实际库示范/训练均0；整轮只读、候选参数与SNN已先取证门控导致覆盖不足。已增加逐轮采集跳过原因与面板，47后端/75前端及类型/构建通过；未扩大实际训练覆盖，分段示范与真实参数候选仍待实现，features不变。见 `docs/testing/2026-10-18-snn-zero-training.md`。

- [2026-10-18] [VERIFY·已修正初判] **OpenCode 推理500认证差异**：用户TUI同模型正常，确认2.0.13实际用活动OAuth；应用Key等于TUI遗留Key。相同模型/新地址/请求头下Key500而OAuth200；补/去工作区头结果不变，排除仅地址/工作区头问题。集中于现存Key认证路径，不能宣称服务整体故障；Key具体失效机制因空500未知。待有效新Key验证或OAuth刷新方案；未改凭据/实现/features。另error事件run仍completed待独立修复。见 `docs/testing/2026-10-18-opencode-500.md`。

- [2026-10-18] [用户·BUILD/experimental] **持续学习与独立 SNN 学习设置页**：用户要求持久持续学习、训练次数/习惯/神经元/最新训练可见，并询问结构扩容。已实现完整 LLM 只读示范采集、后台增量训练、回放门控、不可变候选/事务指针与暂停/回退/重启恢复；设置页入口用户确认。隔离新示范 1/3→3/3、旧回放70/70，真实Rust权重与代数变化；74后端、522前端全量+7面板专项、Rust7、类型/构建通过。开发版重启学习 available/enabled/trainer_ready=true，正式在线统计仍0，未混入夹具/未新增外部模型调用。真实任务纠正适应与保持交用户测试，三个新 features 均 false，64神经元自动扩容仅 planned。见 `docs/testing/2026-10-18-snn-continuous-learning.md`。

- [2026-10-18] [用户·BUILD] **SNN 工具调用在 Agent 对话可辨认（implemented）**：执行器 source 透传至工具卡片和会话存储；单次显示“SNN 自主发起”，折叠组显示次数，缺失来源不猜测。100 定向/516 全量、TypeScript/构建/明暗宽窄夹具显示通过；开发版重启加载新前端，后续真实场景交由用户测试，未新增模型请求。见 `docs/testing/2026-10-18-snn-chat-origin.md`。

- [2026-10-18] [用户·BUILD/VERIFY] **SNN已在当前开发版实际启用**：源码模式runtime.json持久开关、显式env关闭优先、/health ready校验；空活动队列后重启，实际enabled/ready均true。真实chat中SNN先读README并1步ready，后续OpenCode401 Key过期；改用既有custom网关的真实分析被自动审批拒绝，需明确README→api.teamorouter.cn授权，未发出。8项SNN/87回归通过，原Rust7项保留；真实分析成功/视觉/持续学习待验。见 `docs/testing/2026-10-18-snn-real-tool-integration.md`。

- [2026-10-18] [用户·BUILD/VERIFY] **优先自主工具决策，接话延后**：Rust SNN通过实验开关接入research_agent首次模型请求前的真实list_dir/search_files/read_file，复用权限/账本/SSE与模型上下文；52条夹具教师轨迹×8轮。真实本仓README1次调用停止、符号搜索4次读到定义、暂缓0调用；冷启动首步均defer、训练后按场景改变。7项定向/86项回归及Rust7项通过。桌面未重启，真实模型分析/发布包/联网/持续保持未验收；默认关闭，见 `docs/testing/2026-10-18-snn-real-tool-integration.md`。

- [2026-10-18] [用户·DISCOVER] **澄清SNN自主回答为场景性接话习惯（planned）**：不要求自由生成或事实问答；希望像口头禅一样学习何时回应“好的，我这就开始”“好，我先看看”，并按对话场景与纠正适应。候选为SNN学习短语/不接话选择，可增补表达；禁止关键词路由或随机输出冒充学习，需中文/否定/上下文、不遗忘、零LLM时延与行动一致验收。见 `docs/requirements/2026-10-18-snn-habitual-replies.md`；未实施、不替代整体行动习惯目标，不切Sprint/features。

- [2026-10-18] [用户·DISCOVER] **SNN自主回答与规模评估**：用户询问现有验证、Rust神经元数量与自主问答。现有仅64神经元夹具回放（10月9日），不遗忘未达标；上游动态n但稠密O(N²)，尚无扩大规模基准。候选增量为SNN编排取证/事实提取/模板问答，全链路零LLM；纯SNN自由生成属独立语言模型训练路线，均未实施/排期。见 `docs/research/2026-10-18-snn-status-scale-and-qa.md`。

- [2026-10-17] [用户·FIX/implemented experimental] 聚合网关缓存适配：TeamoRouter Claude 原生 Messages、自定义 Anthropic 地址、OpenRouter 显式断点/会话路由、OpenCode Messages 断点与新 Go 地址、流式缓存用量首尾合并及统计已修复；34 新增/126 定向通过，全量1210通过、7项在隔离基线复现、12 skipped。需重启 sidecar 后真实 usage/账单验收，features 不变，见 `docs/testing/2026-10-17-gateway-prompt-cache.md`。

- [2026-10-17] [用户·VERIFY] TeamoRouter Claude 账单缓存读写均 0：源码确认普通自定义网关走 OpenAI 兼容协议、未启用 cache_control；Anthropic 普通分支还未传入自定义 base_url。待协议/缓存适配与两次真实 usage/账单对照，未改实现/features。见 `docs/testing/2026-10-17-gateway-prompt-cache.md`。

- [2026-10-17] [用户·VERIFY] 启动约一分钟点击可用但 hover/历史操作按钮失效，之后恢复。确认桌面 setup 主线程每次全量重建全文索引，本次日志重建活动约 27 秒，sidecar 启动约 2.4 秒；窗口创建后还有同步钥匙串读取风险。索引发生在主窗口创建前，尚不能确定显示后 hover 失效的唯一根因；待故障期间原生/前端采样。未改实现/features，见 `docs/testing/2026-10-17-startup-hover-investigation.md`。

- [2026-10-16] [用户·FIX/implemented experimental] 用户确认并行时“切换会话后回复消失或变少”；已复现 HistoryPanel 每次读磁盘、selectConversation 覆盖内存并删除本轮助手 target id，后续 SSE patchTarget 静默无匹配。改为导航只初始化空且未运行桶、历史/项目入口优先缓存，保护读取晚于完成的场景；6 新回归、33 定向/439 全量、tsc/生产构建通过。需重启前端服务/应用后实机验证，未自动恢复此前缺失历史，features 不变。见 `docs/testing/2026-10-16-chat-switch-message-loss.md`。

- [2026-10-16] [用户·FIX/implemented experimental] 多会话并发第一增量已实施：Host/Git/技能/记忆/计划及附件等准备移出事件循环，工作区与模型 ContextVar 在原 Task 绑定/恢复；配置解析共享 supervisor 与推理，包含空绑定/排队冻结及 Ollama 备用流。原隔离探针 529.9→20.5ms，两会话 541→273.2ms；73 定向通过、全量 1179 passed/7 failed/12 skipped，7 失败均在基线复现。需重启 sidecar/主应用后实机验证；3/1 整轮限额、loopback 分类与第二增量请求级额度仍保留/planned，features 不变。见 `docs/testing/2026-10-16-chat-concurrency-fix.md`。

- [2026-10-16] [用户·DESIGN/planned] 已细化多会话卡顿修复：先异步 Host + 有界 Git/读取卸载、Task 内 ContextVar 绑定与单次模型快照统一准入/推理；覆盖普通/伙伴/内部启动入口，保留现有 3/1 整轮限额。第二增量再拆会话占位与请求额度，防嵌套死锁及取消泄漏；loopback 保守分类与 SQLite 优化单列，不混入第一步。方案及验收见 `docs/design/2026-10-16-chat-concurrency-fix.md`，本轮未改实现/features。

- [2026-10-16] [用户·VERIFY] 多 Agent 会话并行卡顿：确认真实 run_chat 启动链直接同步 requests Host 回查，注入两个各 250ms 请求后 20ms 事件循环探针延至 529.9ms；Git 探测也同步执行。准入整轮限额云端 3/本地或 loopback 1，server 又未按会话模型覆盖分池，可造成错误排队。13 项既有并发回归通过但不覆盖真实 runner 阻塞；SQLite 每事件同步提交为空库平均 0.35ms，未证实为主因。待移除异步主链同步 I/O、统一会话准入配置并做实机采样/回归，未改产品实现或 features。见 `docs/testing/2026-10-16-chat-concurrency-investigation.md`。

- [2026-10-16] [用户·BUILD/implemented experimental] Tbrowser 新增启动恢复（默认）/新标签页设置、独立首页和设置页；本机原子保存未关闭标签顺序/URL/激活位置，整窗退出保留、单标签关闭移除。56 Rust、8 JS、五轮原生重启/配置保存反馈/合成持久 Cookie/异常退出/末标签清空、地址栏回归 exit 0 通过，已重打包签名。恢复不含表单/DOM/历史，旧版未记录标签不可追溯，Windows 待验收；features 不变。见 `docs/testing/2026-10-16-tbrowser-session.md`。

- [2026-10-16] [用户·FIX/implemented experimental] 浏览器新增独立 T/地球图标，显示名统一为 Tbrowser；主应用显示名统一 Trilobite，并补开发进程名。CEF 已重打包、签名及包内元数据/图标一致性检查；主应用编译通过，主应用 Dock 重启实测待确认。见 `docs/testing/2026-10-16-browser-branding.md`，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] 地址导航行随人为向下滚动收起，顶部悬停展开、离开延迟 450ms，标签始终显示；首页/编辑/菜单保护。52 Rust、8 JS、严格 bins Clippy、原生滚轮/悬停/编辑/标签/关闭 stop/exit 0 通过；菜单与真实键盘保护仍待人工确认。见 `docs/testing/2026-10-16-cef-autohide-address.md`，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] 地址栏边框按状态显示：已打开网页且无焦点时透明，点击/键盘聚焦保留既有绿色编辑框，失焦再隐藏；新标签内置首页（提交地址为空）保持灰框。仅 CSS 复用既有 data-current，边框宽度不变避免跳动。5 JS 与 CEF 1180/1024px 首页/浏览/焦点/失焦/切回/导航/门禁/stop/exit 0 通过，已重打包；截图 `output/playwright/cef-address-*.png`、日志 `tlb-cef-tab-ui-ls2nod8d`，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] 去掉导航栏与网页间灰线：删除原生 1px HairlinePane 及布局占位，内容高度实测恢复为 668px（760−92）。构建、bins 严格 Clippy、原生导航/接管门禁/stop/exit 0 通过，已重打包；日志 `tlb-cef-tab-ui-helmnmmz`，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] 按标注将白色导航栏左右上角改为 24px 圆角，与浅紫标签栏及激活标签弧线衔接；仅 CSS 背景轮廓，无原生浮层/按钮位移。5 JS、CEF 1820/1024px 截图/六标签命中/新建切换保页关闭/exit 0 通过，已重打包。预览 `output/playwright/cef-rounded-header-1024-middle.png`，日志 `tlb-cef-tab-ui-48by4x2d`；24px 为用户明确要求的大圆弧，检测器 radius advisory 属有意样式，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] 激活浏览器标签两侧各外展 36px、22px 高的长凹圆弧，与白色导航栏融合；透明滚动留白与装饰鼠标穿透保护新建/相邻标签。5 JS 通过；CEF 六标签首/中/末激活在 1820/1024px 截图、按钮命中、新建/切换保页/关闭及 exit 0 通过。预览 `output/playwright/cef-curved-tabs-1024-middle.png`（本地忽略产物），日志临时目录 `tlb-cef-tab-ui-fdiqmpe2`；features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] CEF 控制 Overlay 导致整窗 OS 点击失效：静态拖动/不激活浮层仍失败，移除浮层恢复。改用原生菜单并保留动态拖动；用户确认点击、菜单控制、拖动正常，自动控制与退出回归通过。见 `docs/testing/2026-10-16-cef-native-menu-input.md`，features 不变。

- [2026-10-16] [用户·FIX/implemented experimental] CEF 页面占满内容宽度，右侧对话改成地址栏后状态按钮/原生控制下拉，主 Agent 承担对话；地址输入改为框内动态转到箭头，去掉重复手动标签；顶部空白映射原生拖动区域且排除标签按钮。50 Rust、8 JS、主 Agent 控制门禁/多标签/隐藏浮层退出有原生证据；OS 鼠标拖动工具超时，实际拖窗保留人工确认。features 不变，见 `docs/testing/2026-10-16-cef-control-panel.md`。

- [2026-10-16] [用户·FIX/implemented experimental] 修复 CEF 新标签不显示/旧页无法切回，顶部标题区按 Chrome 顺序放标签、下方地址导航；单标签关闭策略已修复并经真实鼠标回归，后台关闭保持当前页、当前关闭选相邻、末标签 exit 0。此前关闭整窗记录由本条更新；49 Rust、6 定向 JS 与原生验证通过，features 不变。见 `docs/testing/2026-10-16-cef-tabs-ui.md`。

- [2026-10-15] [VERIFY] CEF 多标签原生回归发现关闭任意一个标签会关闭整个工作区（exit 0）；当前 ProbeLife 未定制 Alloy DoClose，CEF 默认向顶层窗口派发关闭。启动闪退已独立修复，但单标签关闭语义仍待实现/验证；loopback 页面 observe 测试出现超时，内置 data URL 的最终两轮 observe 均成功；重复 observer 日志仍存在。见 `docs/testing/2026-10-15-cef-startup-crash.md`。

- [2026-10-15] [VERIFY·用户崩溃报告] CEF 多标签版本 bd6e97f 在 23:26 启动约 1.3 秒后 CrBrowserMain EXC_BAD_ACCESS at 0xe0；本机 bundle/framework UUID 与报告一致。已确认启动循环依赖：BindPendingTab 等 view.browser() 才 add_tab/挂载，但匹配 SDK cef_browser_view.h:53–54 规定先加入视图树才创建 Browser；on_window_created 未挂载首个 view，却仍在 host.rs:694 无条件 request_focus。该生命周期缺陷为崩溃主要嫌疑，具体 CEF 故障函数/重复 observer 来源尚未确认。日志 Mach rendezvous parent died 是主进程退出后的后果。后续应先挂载首个视图，再在创建完成后登记标签并延后安全聚焦；需原生实机回归。当前环境 LLDB 启动失败、独立 GUI probe exit -6，未据此宣称复现同一崩溃；本轮未改实现/features。

- [2026-10-15] [用户·DESIGN] 用户提供 Hermes 的 `real-chrome-cdp-session` 技能，担心 Trilobite 的协作浏览器投入重复。该附件是依赖 Hermes 现有浏览器后端的启动/配置/人工登录流程说明，不是独立浏览器驱动；Trilobite 的 research_agent 工具、人工接管与 H4 检查点仍可复用。若外部可见 Chrome 满足用户目标，应优先以现有工具契约接入专用持久 Profile 的可选 CDP 后端，暂停新增 CEF 外观/自建驱动投入；是否最终放弃内嵌工作区待真实登录、跨站、恢复与用户体验验收后决定。附件中的全局私网放行、固定端口、`visibilityState` 判断不可直接当安全/可见性保证。

- [2026-10-15] [用户·VERIFY] 用户提供独立正式版 Chrome + 专用 Profile + CDP 附着的实例，询问能否用于 Trilobite。隔离只读测试中，Chrome 155 固定非零 loopback 调试端口启动，Playwright 后附着成功；Ozon `/ch/` 初见短暂挑战页后转为 Seller 中文公开页，附着后页面 `navigator.webdriver=false`，公开根页也最终加载。`Page.goto(..., wait_until="domcontentloaded")` 曾超时但页面后来正常，须修订 CDP 导航就绪判定。先实现可选后端与虚构站点验收，不能推定登录/真实商家操作已通过；见 `docs/testing/2026-10-15-ozon-cdp-attach.md`。

- [2026-10-15] [用户·DESIGN/待验证] 若 Playwright 启动的浏览器无法用于目标站点，考虑保留用户已能手动访问的 CEF 工作区，让 research_agent 调用其页面操作。现有 CEF 已有元素清单及 click/type/scroll 受限动作，但尚非 research_agent 工具；优先验证 Playwright 通过 CDP 附着现有 CEF 的兼容性、站点可访问性与调试端口隔离。若不适用，再基于已有 CEF 私有管道实现窄范围驱动适配器，不重写完整 Playwright。CEF 手动访问不能推定附着或 Agent 操作也会放行；H5 保持 false。

- [2026-10-15] [VERIFY] Ozon `navigator.webdriver` 单变量复验：同机系统 Chrome 155、有头 Playwright、全新独立 Profile、同一 `/ch/` 入口。`add_init_script` 已让页面读到 `false`，但基线与覆盖组均 HTTP 403、标题 `Antibot Challenge Page`；仅覆盖此属性不能解决站点拒绝，具体其他信号未知。未改产品代码或 H5 状态；详见 `docs/testing/2026-10-15-ozon-chrome-launch-ab.md`。

- [2026-10-15] [用户·VERIFY] 同机同 Chrome 155、同 `https://seller.ozon.ru/ch/` 初始地址、双方全新临时 Profile 的只读对照：Playwright 组 HTTP 403、`Antibot Challenge Page`、`navigator.webdriver=true`；手动独立 Chrome 组由用户截图确认公开首页正常显示。具体触发因子未证实，不能把页面脚本覆盖 `navigator.webdriver` 当成已验证修复；后续需区分自动化启动/请求信号与页面层 JS 检测。见 `docs/testing/2026-10-15-ozon-chrome-launch-ab.md`。

- [2026-10-15] [用户·VERIFY] 系统 Chrome 155 改由 Playwright 启动后，Ozon 商家页仍被拒；用户手动 Chrome 和旧 CEF 可打开。`DEBUG=pw:browser` 本地虚构站点验证显示启动的是 `/Applications/Google Chrome.app`，但附带 `--remote-debugging-pipe`、独立 `--user-data-dir`、`--disable-extensions`、`--disable-sync`、`--use-mock-keychain` 等 Playwright 默认参数。此前 Playwright 会话读到 `navigator.webdriver=true`，但站点具体风控判据未证实。后续用同一 URL、同一网络做人工 Chrome / CEF / Playwright 对照并保留事件号；不能把换浏览器二进制或改 UA 当作已证实修复。

- [2026-10-15] [用户·BUILD/experimental] 用户暂缓“独立安装正式版 Chrome”，改为先让 Playwright 驱动系统现有 Chrome 试用。macOS 默认 `channel="chrome"`、专用 `chrome-profiles/`，不使用日常 Chrome Profile 或覆盖其安装；本地有头协作/H4 回归 12 passed。Ozon 真站点是否放行仍待用户在新 Profile 实测，已有临时系统 Chrome 对照为 HTTP 403；Windows 仍待独立适配。见 `docs/testing/2026-10-15-visible-browser-system-chrome.md`。

- [2026-10-15] [用户·DESIGN/待选择] 用户澄清希望 Playwright 自己安装一份独立的普通 Chromium，不使用 Chrome for Testing，也不使用或覆盖系统现有 Chrome。Playwright 1.61 的 `install chromium` 对应 Chrome for Testing（1.57 起切换）；官方 `install chrome` 写入 OS 默认全局位置，可能覆盖现有 Chrome，故本轮没有运行安装或改代码。若坚持独立非 Testing 运行时，须另行选择并管理外部 Chromium/Chrome 发行版与版本、签名/更新、专用安装目录，然后用 `executable_path` 接入并验证 Playwright 兼容；这是超出内置安装命令的设计选择，且此前自动化系统 Chrome 155 被 Ozon 403，不能预期仅换发行包就放行。

- [2026-10-15] [用户·VERIFY] 用户希望先改浏览器标识验证 Ozon，并追问旧 CEF 为何能访问。一次性临时试验将 Playwright Chrome for Testing 的 User-Agent 设为本机 Chrome 155 实值，已确认页面读回相同 UA，但访问 `seller.ozon.ru/ch/` 得到 `ERR_CONNECTION_CLOSED`，未进入商家页；不据此断言 UA 完全无关或实施永久 UA 覆盖。旧 CEF 使用 `cef` 154.5.0/Chromium Embedded Framework、独立 profile、默认无 Playwright/CDP 调试端口；Playwright 两种浏览器本地均报告 `navigator.webdriver=true`，未直接测 CEF 同值。CEF 截图为站点根路径，失败页为 `/ch/`，下次需同 URL 对照；H5 仍 false。

- [2026-10-15] [用户·VERIFY/待评估] 用户询问是否以已安装的普通 Chrome 取代 Playwright 自带 Chrome for Testing。当前 `playwright.chromium` 实际可执行文件为 Chrome for Testing 149.0.7827.55，系统 Chrome 为 155.0.8059.79；技术上可用 `channel="chrome"` 选择后者，但上一轮以独立临时 profile 实测仍获 Ozon HTTP 403 `Antibot Challenge Page`。不能把更换浏览器程序当作该站点兼容性修复；是否提供可选 channel 待产品决定，勿复用日常 Chrome profile。

- [2026-10-15] [VERIFY·用户实机对照] Ozon 商家入口在普通 Chrome 无痕与既有 CEF 工作区均可打开，但新 Playwright 有头浏览器被拒；本轮用独立临时 profile 驱动系统 Chrome 155 再测，`seller.ozon.ru/ch/` 返回 HTTP 403、标题 `Antibot Challenge Page`。因此仅升级 Chrome for Testing 149 不能解释/保证修复；H5 Ozon 真实站点兼容性未通过。待评估站点支持的集成/人工路径与受信页面的窄权限操作桥，避免以 UA 伪装或隐藏自动化标志绕过风控；具体触发信号尚未查明。

- [2026-10-15] [VERIFY·用户反馈] Playwright 有头 Chromium 打开 `seller.ozon.ru/ch/` 显示 Ozon 品牌页「Похоже, нет соединения」，提示关闭 VPN/切换网络，并给出 `fab_chlg` 事件号；非 Chromium 原生离线页。当前启动无显式 UA/代理覆盖、使用独立持久 profile；网络出口/站点风控与自动化浏览器差异尚未区分。待同机同网络普通 Chrome 对照、核对有效代理与浏览器版本/UA，必要时携事件号向 Ozon 支持核实；不得据此断言已定位为浏览器标识问题或通过伪装绕过。

- [2026-10-15] [用户·DESIGN] 希望 Jev/d3 决策模型不只用于固定工作流，也用于加速可见浏览器与 Agent 操作判断。建议分层为 LLM 定子目标、决策模型选当前有限候选、程序执行/验证；高频成功轨迹可再沉淀为参数化程序+决策分支。先测量并比较，不额外默认增加模型调用；见 `.harness/registry/decisions/2026-10-15.md` 追补。未授权开发或第三方页面数据传输。

- [2026-10-15] [用户·DESIGN] 评估 `browser-use/jev-ultrafast` 对可见协作浏览器的提速/降本价值。建议借鉴编号可操作元素快照、原子观察与动作前新鲜度校验，在现有 Playwright owner/H4 门内做 A/B；暂不直接引入 Browser Harness 或把 TypeSafe 设为默认依赖。选型记录见 `.harness/registry/decisions/2026-10-15.md`；proposed，未开发、未改 features。

- [2026-10-29] [VERIFY·edit_file] 用户反馈「追加文件内容时出错」，复核 `sidecar/tlb_agent/tools/files.py::edit_file`：在本机真实模块上复现出 6 类缺陷 —— ①未传 mode 时默认 str_replace，报 `old_str must be non-empty`，文案不指向正确修法；②成功时**不回传新的 content_hash**，同一轮第二次 append 复用首次 hash 必报 stale_revision（已实测）；③append 同时传 old_str/new_str 被静默忽略（replace 分支有冲突检查，append 没有）；④content 为空仍返回 updated=true 并重写文件（delta=0）；⑤空文件 append 产生前导两个空行；⑥content 自带 BOM 不剥离，文件中段出现 U+FEFF。另有 mode 大小写/中文/带空格直接报「未知 mode」。已按 FIX 子模式修复：mode 归一化（大小写/空白/中文别名）、append+insert 参数冲突与空 content 改为报错且不写、str_replace 漏 old_str 时文案指向 append、返回值新增 content_hash（写入后实际字节，可连续编辑不用重读）、空文件 append 不再产生前导空行、content 自带 BOM 剥离。回归 10 项新增用例，全量 1894 passed。

- [2026-10-15] [用户·BUILD·experimental] 可见浏览器真机试用无大问题；浏览器工具调用卡片应显示“打开哪个页面/点击哪个目标”等意图，随后推进 H4 长期任务检查点。已补目的描述及按参数的备用摘要；H4 持久检查点、未知外部动作核对与重新观察门已编码并通过虚构夹具，真实模型/交易保证仍待验收。见 `docs/testing/2026-10-15-headed-browser-h4.md`。

- [2026-10-14] [用户·BUILD·experimental] 用户授权拆分并开始可见 Chromium 新路线，允许首轮页面 JavaScript；其他浏览器会话、人工接管、交易授权边界保持。H1–H3 的 sidecar 会话/工具/主聊天控件已编码并有本地有头夹具测试，真实模型、原生界面和 H4/H5 长期业务/真实电商仍待验收。详见 `docs/design/2026-10-14-headed-browser-implementation-plan.md` 与 `docs/testing/2026-10-14-headed-browser-implementation.md`；features 新增五项均 false。

- [2026-10-14] [用户·VERIFY·experimental] 已授权可见 Playwright 最小闭环测试：隔离 Python 脚本、两个 loopback 虚构站点、专用 persistent profile、命令接管门、跨站与正常重启登录。自动化与真实人工各 9 项通过，人工两站交还后重新感知、关闭重开登录保留均有日志，进程退出 0。修复同步等待阻塞 route 回调导致转圈，并补新标签前台切换。无真实模型/research_agent、账户或交易，features 不变。见 `docs/testing/2026-10-14-headed-session-spike.md`。

- [2026-10-14] [用户·DESIGN·Proposed] 放宽自建/内嵌浏览器约束：复用 research_agent + Playwright 驱动独立可见 Chromium、专用持久登录 profile、人工登录/接管与跨 Ozon→1688 长期任务。建议优先持久会话与工具适配，再补业务 checkpoint/恢复；CEF 保留，交易提交/支付首版人工。仅方案，未授权迁移或真实交易，Sprint/features 不变。见 `.harness/registry/decisions/2026-10-14-headed-browser-collaboration.md`。

- [2026-10-14] [用户·BUILD·experimental] **浏览器最小操作闭环（REQ-92）**：在右栏之上实现宿主驱动的有界循环（感知元素 → 单步模型 → click/type/scroll → 读结果，≤8 步），并接入「我来操作 / 交还给 Agent」与「立即停止」。三层门禁：sidecar `browser_operate`（无工具 + 操作员提示词，只输出一个 JSON）、宿主 `parse_operator_step`（只认 act/final，动作键受限）、CEF `parse_page_action`/`validate_inventory`（权威校验，越界即拒）。程序化证据：CEF 19+2、node 7、宿主 11、sidecar 1152 passed（2 项既有无关失败）。**未验收**：真机 + 真实模型闭环、接管/停止时序压力、真实站点受控输入兼容性。`feat-browser-agent-adapter` / `feat-browser-control-privacy` 保持 `passes=false`，由用户验收后再定。见 `docs/testing/2026-10-14-browser-operate-loop.md`。

- [2026-10-14] [用户·BUILD·experimental] 继续“右侧真实对话 + 当前页感知”：私有父子管道、独立会话、现有 run/SSE/停止、逐条附页/隐私/导航失效与固定文本提取已实现；不开放自动操作。62 项自动测试通过，隔离原生真实模型总结/停止/活跃表单拒绝/最小尺寸已验，最新私有管道正常退出 probe 通过。正式入口新模式重启复验和退出压力未收口，feat-browser-chat-readonly=false。见 `docs/testing/2026-10-14-browser-chat-readonly.md`。

- [2026-10-14] [用户·FIX·已实现] 调整侧栏入口并解除文件浏览与聊天绑定联动；追补 Git 页及 Git & 同步设置页项目选择，仓库本地远端/同步分支与显式项目调用统一。422 前端/4 项 Git 测试、构建与模拟数据 UI 切换通过；真实 Tauri 和真实远端同步待复验，不改 Sprint/features。

- [2026-10-13] [用户·DESIGN·Proposed 第2版] 评估「在项目内构建可即时运行的应用」追补：①用户点名参考 **DeepSeek Harness（DSH）** 的插件管理与热插拔机制——已核（二手资料）并逐条对照：清单驱动装配/自动对账/Fiber 生命周期/`ctx.effect` 逆序回收/权限三档（read-only·workspace-write·danger-full-access）+ 审批 seam fail-closed/客户端插件 rev 哈希热替换 → **机制可借鉴**；但 DSH 是单进程且**内核可被 patch 覆盖**，与 Trilobite 的监督边界冲突 → 采纳 host-plane/agent-plane 判据为「监督层不可插件化 / 应用层可热插拔」，**拒绝内核可插件化**。②用户确认**允许**应用申请展示与数据读写之外的能力（网络/shell/外部副作用）→ 从待决策转为设计输入：必须补「声明→授予（三档）→运行时走既有审批+账本→卸载逆序回收、凭据不经应用」四段，非开开关。③纠正上一版表述：Rust Host 缺口**不属于本地代际自进化范围**（不能热插拔自改），但在本项目源码里**作为正式功能开发是允许的**（需批准 + 走流程）；监督层本身仍不可替换。新增缺口项：卸载无残留的资源所有权模型。见 `docs/design/2026-10-13-app-runtime-capability-assessment.md` §5/§7/§8。

- [2026-10-13] [用户·DESIGN·Proposed] 评估「在项目内构建可即时运行的应用」（独立窗口 + 前端界面 + 后端逻辑，例：人机对弈围棋、财务记账；用户提到类似 DeepSeek-Carnis 的插件形态）。结论：**A2UI 是对话内受控展示层协议，不是应用运行时**，缺的是应用实体/通用应用窗口/应用后端位置，不是再加组件；现有已具备多窗口、单根前端自定义协议托管、Vite 构建链、项目级 SQLite（含 user/agent 表级所有权），8 项判定中 5 项主要缺口落在 Rust Host（属不可自改的「官方基础版」层，需用户批准一次增量）。**不建议引入 PocketBase 作基座**（数据权威/授权链/本地服务暴露面重复），最多作按需下载的可选应用依赖。前端免重启可达成，后端落点决定是否重启 sidecar。仅评估：未改运行代码、未改 features/Sprint、未安装依赖、未实机验证。见 `docs/design/2026-10-13-app-runtime-capability-assessment.md`。

- [2026-10-13] [用户·FIX·已实现 experimental] 反馈顶部原生按钮过大、无圆角/hover且还原不足，要求继续。改为固定本地HTML/CSS工具栏：28px目标/18pxSVG、圆角hover/pressed、紧凑品牌、圆角标签/地址框/打开按钮；仅四个受限手动导航form intent，无通用IPC/Agent桥。13测试通过，普通/最小窗口及本地HTTP导航、地址同步、前后退/刷新验证；公网本轮未收口，passes不变。见 `docs/testing/2026-10-13-browser-css-toolbar.md`。

- [2026-10-13] [用户·FIX·已实现 experimental] 顶部标题/地址栏继续按 Stitch 视觉改造：56px 原生栏、紧凑导航、TRILOBITE/手动标识、白底原生圆角地址框和绿色打开按钮；不加入虚假安全标识或新功能。10 测试/构建/打包、普通与最小窗口布局及地址提交验证通过；passes 不变。见 `docs/testing/2026-10-13-browser-manual-visual.md`。

- [2026-10-13] [用户·BUILD·已实现 experimental] 用户批准 Stitch 风格的仅手动浏览版，右侧“对话优先，过程折叠”；未来功能只静态界面。已实现浅色工具栏、对话预览、折叠过程/结果和固定输入区；未来操作全禁用，无 Agent/IPC 新增。10 项测试与原生普通/最小尺寸、导航回归通过；passes 保持不变。见 `docs/testing/2026-10-13-browser-manual-visual.md`。本条更新此前 Proposed 的实施授权，不扩大到 Agent 开发。

- [2026-10-13] [用户·DESIGN·Proposed] 已评估 `docs/design/stitch_/browser` 全窗概念稿：建议沿用冷白/淡蓝紫灰/深绿和左右构图，不照搬诊断台功能。双独立评审、1280×720 实际渲染与一次检测；右栏应对话优先、输入固定底部，统一持久操作权交接，删除绝对安全保证/伪遥测及首版调试命令，取消松空格自动恢复与遮挡网页的浮坞。现有 CEF 有视觉结构基础，但动态可信 UI/认证桥/同页 Agent/隐私控制未接通，须分期；本轮只评估，未改运行代码、未授权实施、Sprint/passes 不变。见 `docs/design/2026-10-13-browser-stitch-assessment.md`。

- [2026-10-13] [用户·FIX·已实现 experimental] 百度链接修复获批准：左侧用户手势触发且通过原导航门的 HTTP(S) 新窗口链接转到来源主 Frame，popup 创建仍拒绝；自动弹窗/右侧可信区/非法目标不转接。9 测试与 binaries 构建通过；原生测试页 target=_blank、百度热搜链接、后退回首页实测通过，日志确认转接。弹窗登录、多标签、完整网站/安全验收未做，passes 不变。见 `docs/testing/2026-10-13-cef-popup-links.md`。

- [2026-10-13] [VERIFY·用户反馈] CEF 百度首页链接点击无反应。源码确认 `experiments/cef-browser/src/host.rs:577` 的 `on_before_popup` 无条件返回 1，未区分用户手势；所有新窗口/新标签请求均静默拒绝。这是最直接嫌疑，但本轮未取得点击对应 popup 日志，不能断言所有控件均同因。建议用户手势触发且通过现有导航门的 HTTP(S) 链接在左侧当前页打开，自动 popup/右侧可信区继续拒绝；本轮仅诊断，未改运行代码或 passes，实施待用户确认。

- [2026-10-12] [DESIGN·Proposed] Chromium 可见工作区迁移建议已记录：保留 Tauri 主应用，受管 CEF helper 独立拥有完整工作区；C0 先验证 macOS 原生输入/profile/sandbox/打包及 Windows 最小启动，再 C1 手动界面、C2 接入分发、C3 网站/双平台验收。现有 Playwright binary 不直接作为 CEF 运行时，React 传输桥需适配。见 `docs/design/2026-10-12-chromium-browser-migration.md`。用户尚未授权实施；不改 Sprint/features。

- [2026-10-12] [用户·选型讨论/只读核查] 用户反馈同网络 Safari 正常，倾向协作浏览器内嵌 Chromium、兼顾 Windows。确认项目已有 `playwright>=1.44`、`browser.py` 的 `pw.chromium.launch(headless=True)` 与 `build-chromium-runtime.py` 打包流程；这是每次调用新建 context/结束关闭的自动化路径，不是当前 Tauri 可见 WKWebView。现有 Playwright binary 不能直接充当 CEF 内嵌控件；建议单独评估跨平台 Chromium 宿主/CEF，同时保留 Tauri 主 UI，未批准或实施引擎迁移。Tauri Windows 默认 WebView2 基于 Chromium，但当前手动浏览器模块仍显式不支持 Windows。更换引擎不保证消除百度/1688 风控，根因仍未确定；未改运行代码/Sprint/features。

- [2026-10-12] [VERIFY·用户实测] 手动浏览器访问百度显示“百度安全验证 / 存在安全风险，请再次验证”。截图是站点内验证而非系统证书警告；源码未设置自定义 UA、无痕、关闭 JS 或清理 Cookie，使用默认 WKWebView UA 与独立持久 store；公共 HTTPS 顶层导航允许百度。尚未采集用户实例实际 UA、验证请求/存储结果，也未有同网络 Safari 对照，不能确定 UA、Cookie、IP 或输入兼容的具体根因。不自动解验证码、不削弱安全、不改运行代码；先确认 Safari 是否正常及人工验证后是否重复，B01 保持 false。

- [2026-10-12] [VERIFY] **Tauri 启动 `readonly database` 与 sidecar 连不上的根因已定位：宿主会话给 workspace 打的可继承 Low 完整性标签**。承接本文件 2026-10-12 16:40 那条"原启动环境待确认"：根因既不是 ACL、也不是磁盘权限，更不是产品代码。DSH/Codex 这类受限 agent 会话在给 workspace 做写授权时会打 `Low:(OI)(CI)(NW)`；该标签**可继承**，Windows 因此把它传播给树内**已存在**的文件——`target\debug\tlb-tauri.exe`、`sidecar\.venv\Scripts\*.exe`（44 个）、`playwright|patchright\driver\node.exe` 等；从带 Low 标签的**映像**启动会把进程降为 Low，该进程便写不了中完整性的数据根（`~/.trilobite-dev`），表现为 SQLite `attempt to write a readonly database` 与 sidecar 日志 `PermissionError: trilobite.jsonl`。判别证据：目录/文件 ACL 全为继承 `(F)`、无 deny、文件无 `R` 属性、启动终端为 High 且自身可写数据根，唯独进程完整性级别降了。附带机制：venv 的 `python.exe` 是 uv 的转发 stub，会再起真实解释器，所以启动器一旦带标签，整个 sidecar 即为 Low。**规避**：构建输出放仓库外（`CARGO_TARGET_DIR`，`scripts/dev.ps1`）+ 把 venv 内会被执行的 .exe 重贴 Medium。已验证：应用启动、`sidecar ready on port N`、数据根可写、`trilobite.jsonl` 持续写入。DSH 自身文档已把"Low 标签影响工作区外启动的程序"列为已知限制，内置 `diagnose-windows-sandbox-acl` skill 明说无法修复此类；跨平台复发风险与上游处理待跟进。

- [2026-10-12] [VERIFY] **回归基线里的既有失败（本轮未修，均与本次改动无关）**。Rust `cargo test -p trilobite-capability` 有 4 条失败：`workspace::tests::resolve_rejects_parent_and_absolute` 与 `resolve_for_create_rejects_parent_and_absolute` 期望拒绝 `/etc/passwd`，但 Windows 下 `Path::new("/etc/passwd").is_absolute()` 为 false，被当成相对路径拼进 vault——这是 POSIX 语义 vs Windows 的缺口，且落在路径边界这类安全相关判定上，需单独决策；`git::tests::note_git_history_supports_cjk_markdown_paths`、`git::tests::status_lists_non_markdown_files_and_diff_both_sides` 失败（`git.rs:1037/1071`，未细查）。Python `pytest sidecar/tests`（须让 `PYTHONPATH` 同时含仓库根与 `sidecar/`，否则 `test_sidecar_process_lifecycle.py` 收集失败）7 条失败：3 条 `test_logic_tool`/`test_async_exec` 因未装可选 z3；2 条 `test_deep_analysis_method_contract` 全局预算测试**空载下也**返回 `stage_model_timeout` 而非 `deep_analysis_time_budget_exhausted`；1 条 `test_vision_tool::test_read_file_redirects_image_to_read_image` 期望输出含 `read_image` 而实际文案已变（测试陈旧）。基线 1147 passed / 1 skipped。

- [2026-10-10] [用户·PLAN/BUILD·已排期] 协作浏览器开始开发，用户选择 **Trilobite 内置独立窗口，首轮只做显示与手动操作**。B01 手动原型 → B02 隐私/接管 → B03 Agent 同页工具 → B04 登录/恢复 → B05 选品验收；本轮不接入 Agent。见 `docs/design/2026-10-10-browser-prototype-tasks.md`，已新增 features 并更新当前阶段，旧未收口项保留。

- [2026-10-10] [用户·DESIGN·澄清] **真实可见的协作浏览器（Proposed / planned）**：不是无头镜像；用户和 Agent 共同使用同一真实网页/登录态，轮流接管，左浏览器右对话，macOS 优先、Windows 随后。上一版画面流主路径撤回；建议先做 Tauri 原生 WebView P0，核验原生输入仲裁、自动化、popup 与持久数据存储，不达标再评估 CEF，不自动换栈。保留私密接管与 runs.db 持久人工任务设计；交易/发信禁止。见 `docs/design/2026-10-10-shared-browser-implementation-plan.md` 顶部修订与 `.harness/registry/decisions/2026-10-10-visible-shared-browser.md`；未实现、未验证 1688、未切 Sprint/features。

- [2026-10-09] [BUILD/VERIFY] **SNN 自主取证原型已试跑（experimental，完整验收未通过）**：独立 Rust 循环策略/局部学习/回放/检查点/推理及增量训练 worker；5 种策略×5 种子夹具回放，SNN T2 可解项目37/40、网页38/40，旧技能下降7.5pp超过5pp门槛；线性对照均通过。7 项测试与严格 Clippy通过。真实教师/工具、跨工具长延迟、漂移及产品接入仍待做，见 `docs/testing/2026-10-09-snn-evidence-pilot.md`。整体目标 active，features/Sprint不变。

- [2026-10-09] [用户·DESIGN] **oxicuda-snn 分析前自主取证实验（Proposed / planned）**：按项目文件读取→增量联网学习→环境漂移→重启保持验证程序性肌肉记忆。取证阶段零 LLM，最终分析允许 LLM；加入足够证据不再查、失败改路与让渡反例，冻结/输出头/无回放/简单学习器对照及真实工具复核。建议目标 90% 自主成功、20pp 学习收益、旧技能下降≤5pp；尚未实施，详见 `docs/design/2026-10-09-snn-evidence-preparation-experiment.md`。不切 Sprint/features。

- [2026-10-09] [用户·DESIGN] **Rust SNN 轻量组件调查完成，接入待实施**：源码与发布包核查后优先 oxicuda-snn 0.5.5，irithyll-core 为备选；上层 SpikeNet 预测不推进神经状态、core reset 重置权重，neuromod 要求高于本机的 Rust。833+60 项上游测试及 2 项独立探针通过，仅证明基础可用，不证明肌肉记忆。见 `docs/research/2026-10-09-rust-snn-components.md`；不改产品依赖/Sprint/features。

- [2026-10-09] [用户·DESIGN] **SNN 持续学习与程序性肌肉记忆（Proposed / planned）**：目标是在熟悉场景从感知到多步行动与结果校验均无需调用 LLM。建议循环 SNN + 类型化技能 + 教师蒸馏/接管纠正 + 经验回放与巩固；独立于已退役 OrganismCore，不恢复旧探索模块。验收覆盖任务级零 LLM、学习收益、旧技能保持与漂移让渡。详见 `docs/design/2026-10-09-snn-procedural-memory.md`；未实施、未排 Sprint，features 不变。

- [2026-10-09] [VERIFY] **图片"消失"实为 Gallery 按活跃项目隔离；另有测试夹具写入真实数据根**。用户报告"之前保存的很多图片不见了、是不是存储目录搞错了"。核查运行态：数据根**正确**（`~/.trilobite-dev`，见 `<数据根>/run/instance-receipt.json` 的 `data_root` 与 `get_app_config`），不存在写错目录；但 `list_vault_resources`（`src-tauri/src/commands/notes/resources.rs`）只扫**活跃项目** `projects/{active_id}/`（`assets`、`scratch/*`）＋`<数据根>/materials`＋工作区 `ASSETS/assets/Materials/materials`。当前活跃项目是 **TuiCode `32dac39a7f664cf9`**（`get_app_state`/`get_app_config` 一致），Gallery 因此只显示它的 7 张粘贴图；用户大量图片（63 张）在 **Trilobite `e751948de788ab6a`** 项目下。另有历史遗留**两个数据根**：旧 `~/.trilobite`（Sep 5–Oct 1，其 `projects/e751948de788ab6a/assets` 另有 4 张真实图片）与当前开发根 `~/.trilobite-dev`（Sep 11 起），旧根图片当前实例不读取。附带真实缺陷：`~/.trilobite-dev/projects/e751948de788ab6a/assets/2026/09/` 仅有 2 个**测试夹具**（内容 `fake_png_fig1_bytes_0987654321` / `fake_jpeg_cover_bytes_1234567890`，出自 `sidecar/tests/test_epub_import.py:60`），说明该测试未隔离数据目录、把假资产写进了真实数据根。待决：① Gallery 是否需跨项目提示或汇总；② 旧根资产是否合并进新根；③ 修测试的数据目录隔离。本轮未改运行代码、未改 `features.json`。

- [2026-10-07] [用户·FIX] **A2UI 表格圆角、隔行底色与加粗表头（已落地）**。通用 DataTable 使用 10px 圆角描边、偶数行背景、700 表头字重；浅暗宽屏浏览器核对，窄屏仍可横向滚动。样式由主题令牌派生，未扩数据契约。提交 `4fe0b56`。

- [2026-10-07] [用户·BUILD] **A2UI 仅中央画布按 Stitch 黑白稿还原配色与构图（已实现固定样本）**。用户最新指令取代本日早些时候的 Indigo 主色要求；neutral/technical 中央画布改为绿/青/灰阶，分区、三列选择卡、统计进度与表格按设计稿布局，窄窗折列。固定样本浅暗宽窄、键盘与标签交互、52 项侧车契约测试、48 项前端测试、tsc、生产构建通过。真实模型多次生成与 Tauri 窗口验收仍待做，相关 features 不改 passes；见 `docs/testing/2026-10-07-a2ui-stitch-canvas.md`。

- [2026-10-07] [用户·DESIGN] **评估 A2UI 能否达到 Stitch 黑白稿效果**。中央画布可通过受控构图配方、富选择项和响应式布局接近设计稿；全图另含桌面应用外壳和静态示意指标，不能视作 A2UI 现成功能。评估时暂保留 Indigo 的假设已被用户随后明确的设计稿配色要求取代；固定样本已实现，真实生成待验收。见 `docs/design/2026-10-07-a2ui-stitch-black-white-assessment.md`。

- [2026-10-07] [用户·BUILD] **A2UI 控件改为 Indigo 蓝与灰阶文字（已落地）**。依据用户提供的官方界面截图，默认 neutral 种子与操作控件统一为 Indigo；标题、正文、辅助文字分三级灰阶，暗色同步适配。修复选择项 hover 覆盖选中蓝色的问题。浏览器浅暗样本、47 项测试、主题色板门禁、生产构建与设计检测通过。新闻等真实生成场景的整体观感仍待现有计划验收，相关 `passes=false`；证据见 `docs/testing/2026-10-07-a2ui-indigo-gray-palette.md`。

- [2026-10-07] [用户·FIX] **A2UI 卡片背景改为蓝白紫几何渐变（已落地）**。用户反馈原螺旋线稿和多边形装饰缺少科技赛博感。沿用宿主侧 SVG/CSS，以半透明折面和柔光替代前景螺旋；顶部限高渐隐，玻璃模糊降至 2px。4 风格档 × 明暗的装饰区域抽样，标题最低 6.51:1、副标题最低 4.95:1；TypeScript、37 项组件测试、生产构建与设计检测通过。详见 `docs/testing/2026-10-07-a2ui-cyber-background.md`。

- [2026-10-07] [用户·BUILD] **A2UI 装饰层已落地：抽象图形背景 + 磨砂玻璃卡片**。按用户要求加了多边形渐变抽象图案与**阿基米德螺旋**，卡片改为半透明磨砂玻璃（`backdrop-filter`）。架构上守住红线：**图形由宿主宿主渲染器提供，模型在 JSON 里看不到也控制不了**（模型不能自由描述图形）。实现要点：舞台复制 `data-a2ui-theme` 才能取到主题包色角色（CSS 变量只向下继承）；单层做不到"磨砂 + 看得出几何形状"，最终用"背景色晕层 + 玻璃上方清晰轮廓层"两层解决；8 视图 32 项文字对比度实测最低 12.62（门禁 4.5）。CSS +2,155 B、内联 SVG ~3 KB、无新依赖。**未做**：图形不可由模型按意图选择（若要开放只能走受控枚举）、无动效（缓慢旋转/视差需评估 reduced-motion）、面板透明度若继续调低必须重跑对比度表。见 `docs/testing/2026-10-07-a2ui-decor-glass.md`。

- [2026-10-07] [用户·BUILD] **A2UI 自带设计字体已落地**：实机没装设计字体，所以"换字体"必须先带文件——已随包四套 **Latin 子集可变字体**（Inter / Newsreader / Space Grotesk / JetBrains Mono，共 169,032 B，SIL OFL，许可随包），中文仍回退系统字。按四种风格档配对：neutral=Inter、editorial=Newsreader+宋体、technical=Inter+JetBrains Mono（元信息）、playful=Space Grotesk；CDP `getPlatformFontsForNode` 实测确认每档实际字体（含中文 Songti SC 生效），且**按需加载**（未用到的字体不下载）。**未做**：中文不随包（三平台中文不一致，需 CJK 子集，体积数 MB，待决策）；应用外壳字体栈仍是 `Space Grotesk/Inter` 空转，是否统一属全应用级决定。见 `docs/testing/2026-10-07-a2ui-design-fonts.md`。

- [2026-10-07] [用户·BUILD] **A2UI 正文族改系统 UI 字体已落地**：实测本机没有装 Inter——旧栈里的 `Inter` 是空转，拉丁字形实际来自 PingFang SC（DOM 宽度 190.08）；改成 `-apple-system / system-ui` 优先后拉丁字形切到系统 UI 字体 SF Pro（191.92），中文仍回退 PingFang。document.fonts.check() 对缺失字体也返回 true，**不能用它判断字体是否存在**，要用 DOM 宽度比对。顺带查明两件待办：① editorial 的 `Newsreader` 同样未安装，衬线标题实际回退系统 serif，要真得到该观感需随包字体或改用系统宋体；② **应用外壳**的字体栈也以 `Space Grotesk`/`Inter` 打头（同样空转），是否统一到系统 UI 字体是全应用级决定，需单独评估。见 `docs/testing/2026-10-07-a2ui-ui-font.md`。

- [2026-10-06] [用户·DESIGN→BUILD] **排版规范化已落地（用户判定"不是颜色问题，是排版问题"）**：按 Radix 字级令牌逐项对照后修掉五条——字号混着 rem×14px 零头（12.25/10.5/17.5）与手写 px；正文行高 1.65 比标题 1.22–1.35 还松；字距只有一处负值；三级标题一律 700；间距 3.5/7/10.5/17.5/24.5 不成 4px 阶。改造后字级为 24/20/16/14/13/12px，行高按"字越大越紧"排，字距成阶梯，字重收到 600，间距改 4/8/12/16/24，并把 **technical 档的标题族从 JetBrains Mono 改回正文字体**（等宽只留给代码与数字列）。纯 CSS 度量层 + `typography` 切片开关，可整体回退；CSS +3,512 B。**未做**：响应式字级缩放（Radix `--scaling` 机制）、正文行宽（measure）、正文族是否改用系统 UI 字体。见 `docs/testing/2026-10-06-a2ui-typography.md`。

- [2026-10-06] [用户·DESIGN] **"官网观感"（radix-ui.com/themes demo）怎么达到**：已做 dev-only 对照切片验证——**不引 Themes 组件 CSS 也能达到该观感**：右侧样张只用自有 CSS + Radix 色阶（`@radix-ui/colors`，8 个文件 8,248 B）复刻了同一区块，对照 Themes 组件 CSS 713,019 B（差 85 倍）。差距分解：**构图**（卡头/表单行/网格条目/左说明右控件列）与**组件形制**（头像、开关）是主因，配色不是——左侧用现有目录只能落成"名字 · 邮箱"文本行。三处与自有门禁冲突：实色按钮标签 3.26（已给过门写法 4.77/6.79）、输入框边界 1.53、关闭态开关 1.38（后两条待决：改色还是记录豁免）。建议下一步：① 把该区块写成"设置/管理页"受控模板（复用现有组件 + 文本占位，先验证模型能否跟随）→ ② 目录补 `Avatar`/`Switch`（展示/L1，不动授权）→ ③ 决定边界与开关的门禁取舍。证据与命令见 `docs/testing/2026-10-06-a2ui-radix-look-comparison.md`。

- [2026-10-06] [VERIFY] **R1 试点结论：Radix Themes 不接入生产（走方案 §3 的 fallback）**：按 §3 门槛做真实试点（`<Theme>` + 16 个 `--ink-*` 角色全量桥接，只接 neutral/technical）。卡住的三条：① **对比度结构性不过**——主按钮文字 8.59→3.26、激活页签 8.59→3.18、表头线 4.48→1.86，根因是 `--ink-primary` 一个角色兼作填充与文字，而 Themes 分成 step 9/11，A/B 实测两档都无法同时满足浅暗两侧；② **成本不划算**——CSS +713,019 B（自有 CSS 才 86,647 B），指标改善为 0；③ **需与库默认行为对抗**——3.3.0 公开 `Theme` 强制 `isRoot: true`（包裹层 `min-height: 100vh` + `:has()` 改 `<html>` 的 `color-scheme`），只能用 CSS 抵消。澄清：**隔离本身可做到**（抵消后 8 个视图外壳指纹零差异；`:root` 多出的 892/932 个变量是惰性污染、零重名），**Portal 通过**。结论：保留 Primitives + 自有令牌，Themes 留 devDependency；试点代码默认关闭（`VITE_A2UI_RADIX_THEMES=1` 才加载，关闭时零字节）。再评估条件见 `docs/testing/2026-10-06-a2ui-r1-radix-themes-pilot.md` §3。

- [2026-10-06] [VERIFY] **A2UI 样式静默失效的剩余项**：R3-3/R3-4 修掉了描边（`border-*` / `divide-*`）与本片组件自己的 hover/focus，但**纯文字与背景**的 `/NN` 透明度类仍不生成 CSS：`A2uiSurface.tsx` 的 `text-on-surface-variant/60`、`/80`，`A2uiActionRecord.tsx` 的 `text-on-surface-variant/70`、`/60`；`tokens.ts` 里还有三个同样失效且**已无生产调用方**的出口（`toneSurface()` 的 `bg-*/10`、`TONE_TEXT` 无碍、`ACCENT.overline` 的 `text-primary/70`），建议一并清理或改实色。处置方向：换实色令牌或改用元素 `opacity-*`；属表达层取舍，建议单独一片，不与形制混做。另有一条同类线索已一并修掉：R3-1 的 DataTable 表头线/行线此前从未渲染，本片首次落地。见 `docs/testing/2026-10-06-a2ui-r3-3-4-form-and-choice.md`。

- [2026-10-06] [VERIFY] **A2UI 全局描边首次真正渲染，需要你确认观感**：`borders` 作用域开关让 surface 面板、Card、TextField、DataTable 从「没有边框」变为「1px 描边可见」，这是原类名的意图，但属全局可见变化。本片已对 R0 四样本（宽/窄 × 浅/暗）做意外边框扫描与观感核对；若你希望某一类回到无框，翻 `A2UI_FORM_FLAGS.borders` 或按组件收窄即可。同片另留一个取向问题：ChoiceGroup 奇数项的末项现在占满整行（不留空洞），代价是轻微的主次暗示，可改为「奇数时单列」。

- [2026-10-06] [VERIFY] **OpenCode DeepSeek 偶发将推理过程显示为结果描述**：截图中模型只写出 `read_file` / `fetch_webpage` 的文字清单，未见实际工具块。已修复无工具收尾的 reasoning→结果兜底，并对伪工具调用文本进行一次结构化调用重试，失败后不复用行动旁白；相关回归 44 项通过（`c3914b1`）。仍待真实 OpenCode DeepSeek 新 run 复验，并从运行账本确认截图对应的原始字段。

- [2026-10-05] [用户·DESIGN] **A2UI 综合改造方案：Radix Primitives + Themes + React Icons**：已形成 R0–R5 分阶段设计，覆盖主题适配、现有组件形制、语义图标映射、有限新组件、任务总览/决策模板和真实生成验收。方案为 Proposed，仅文档；不改生产实现、Sprint 或 `features.json`。见 `docs/design/2026-10-05-a2ui-radix-integrated-renovation-plan.md`。

- [2026-10-05] [用户·BUILD] **评估 Radix Themes 3.x 给 A2UI 提供主题样式**：已安装 `@radix-ui/themes@3.3.0` 为开发依赖，交付同内容隔离对照页，验证浅/深与密度切换、选择交互和窄屏布局。组件细节更统一，但页面主次仍受场景构图约束；下一步可按表格/徽标/操作按钮局部映射，待真实生成验证后决定生产接入。详见 `docs/testing/2026-10-05-a2ui-radix-themes-trial.md`；`features.json` 不变。

- [2026-10-05] [用户·BUILD] **A2UI 改用 Radix、收紧组件视觉密度**：用户认为 daisyUI 在当前项目里过于松散。已先把 Tabs、ChoiceGroup 单选/多选迁到 Radix，并撤下 daisyUI 试验依赖；完整主题审美、场景构图与真实模型生成仍需按现有 A2UI Sprint 验收。见 `docs/testing/2026-10-05-a2ui-radix-preview.md`。

- [2026-10-05] [用户·DESIGN] **Reka UI 能否用于 Trilobite A2UI**：EdAgentOS 的 Vue 前端用 Reka UI 包装 Dialog、Tabs、Tooltip、Label，表格来自 PrimeVue，视觉效果由自有 tokens/design packs 与局部 DaisyUI 页面共同形成。Trilobite 是 React 18，不能直接复用 Vue 的 Reka 组件；若需同类无样式交互基础件，评估 React Radix Primitives 的单组件试点，并保持页面构图与主题配方由宿主控制。状态：Proposed，未改运行代码或功能状态。见 `.harness/registry/decisions/2026-10-05-reka-ui-compatibility.md`。

- [2026-10-05] [用户·DESIGN → BUILD] **A2UI 与 EdAgentOS 视觉差距及 CSS 页面模板**：用户反馈当前 A2UI 更像原始结构样品，并要求先引入一个版本看效果。对「A2UI Sprint 未收口项与下一步」真实快照核实为 6 节点、technical 主题、8 行表格和 6 个同权单选项；问题集中在场景级构图与成品组件状态。已引入 daisyUI 4 开发依赖并交付隔离的三档对照页（现状 / 仅套主题 / 主题 + 编排），不改生产渲染器。下一步评估受控「任务总览 + 决策」模板与真实模型验收。见 `docs/design/2026-10-05-a2ui-edagentos-visual-gap.md`、`docs/testing/2026-10-05-a2ui-daisy-trial.md`。

- [2026-10-02] [用户·DESIGN → BUILD] **继续提升 A2UI 新闻页设计感**：在 Impeccable 试跑后，优先以同一份新闻 JSON 改 editorial 的头条/栏目/次条构图、容器层级、中文字级、背景和品牌色预算；补可读时间并核实原文图链，再做宽窄明暗对照与真实模型稳定性验收。用户已授权按此方案实施；editorial 视觉与时间显示增量已交付，真实图链/模型生成验收未完。详见 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 10 节与 `docs/testing/2026-10-02-a2ui-editorial-refinement.md`，不重开 V0–V4 手测或新增组件协议。

- [2026-10-02] [VERIFY] **Impeccable 新闻预览试跑的可执行改进点**：个人技能已安装；源码检测 1 条，渲染页宽窄各 4 条。头条侧边线与层层卡片值得用固定新闻样本做视觉对照；字体占比为启发式判断，宽度过渡来自无关 Progress 组件。ISO 发布时间与图片相关性仍需人工/真实样本核验。试跑记录见 `docs/testing/2026-10-02-a2ui-impeccable-trial.md`，本轮未修改 A2UI 运行时代码或功能状态。

- [2026-10-02] [用户·DESIGN] **评估 Impeccable 辅助 A2UI 设计**：该项目提供设计批评、排版/布局/色彩修正指导及确定性前端检测，适合用于既有新闻 feed 的离线截图对照和前端质量门禁；安装开发技能本身不会改变 Trilobite 运行时组件。建议先以固定新闻样本试点 `critique` + 局部布局/字体改造 + `detect`，对目标视觉规范人工审核，不把当前缺陷写成 `DESIGN.md`；proposed，见 `docs/design/2026-10-02-a2ui-impeccable-assessment.md`。

- [2026-10-02] [用户·DESIGN] **借鉴 Google Stitch 提升 A2UI 设计感**：用户认为 Stitch 生成页面有较强设计感，询问工作方式及能否借鉴。公开资料确认其多模态参考输入、持续设计系统语境、变体探索与视觉迭代；完整内部算法未披露。建议先以固定新闻样本试点「持久视觉规范 → 受控 feed 构图 → 宽窄截图点评/修正」，不把 Stitch 自由 HTML/CSS 直接放入 A2UI 实时渲染；proposed，见 `docs/design/2026-10-02-a2ui-stitch-method-assessment.md`。

- [2026-10-02] [用户·DESIGN] **A2UI 新闻观感与 Material 官方展示差距仍大**：用户询问引入 `hamen/material-3-skill` 是否能改善。评估认为该社区技能适合作开发期 M3 审计参考，但以 Compose 为主、Web 支持有限，直接安装不会改变现有 A2UI 渲染；优先用同内容对照改造受控新闻 feed 构图、强调色分配、图片层级与时间/来源排版，再摘取适用规则写入本仓生成技能。方案为 proposed，未安装第三方技能或改 `features.json`；见 `docs/design/2026-10-02-a2ui-material-3-skill-assessment.md`。

- [2026-10-01] [用户·VERIFY] **A2UI V0–V4 人工测试反馈**：用户确认 V0、V1、V2、V4 已手测且没有明显问题，V3 现有布局此前也测过；不再重复索取同一轮视觉走查。视觉基线、标题层级、主题包结合机器回归已标记通过；三场景各 3 次生成留档、新闻原文/配图核实与 V5/L2 闭环仍按各自验收标准处理。见 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 9 节。

- [2026-10-01] [用户·PLAN] **A2UI 主题体验优先于双列细节**：用户指出生成内容的字体、样式、文字颜色、背景和品牌色系尚未形成统一设计感；现有 10 套色板与少量标题/圆角差异不足。优先用同内容截图建立对照，再将 editorial/technical/playful 的整套视觉配方落到标题、正文、元信息、容器和控件；具体顺序见 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 8 节，归既有 `feat-a2ui-theme-packs` / `feat-a2ui-expressive-tokens`，暂不新增功能项或更改 passes。

- [2026-10-01] [用户·VERIFY] **宽屏新闻栏目仍显单调**：16:38 截图曾因 880px 门槛未触发双列，现已降至 720px；17:03 同窗口截图确认旧快照双列。新快照仍单列是模型直接生成 `Section → NewsItem` 而未包 `List`，对应样式已补齐。用户判断该差异影响较小，后续优先继续 V4/V5；真实窗口复测仍待完成。已有配图时跳过发布时间补全的问题已修复，新样本 8/8 条有时间。

- [2026-10-01] [用户·VERIFY] **A2UI 新闻界面被压成窄列**：旧截图中聊天区宽度充足，但 surface 仅按内容宽度收缩。已定位外层 `items-start` 容器中的 A2UI 卡片缺少 `w-full`，同时内部有 760px 上限；16:25 新窗口截图确认宽度修复生效。

- [2026-10-01] [用户·VERIFY] **新闻 A2UI 信息不完整**：用户实测新生成结果仍像标题罗列，缺少逐条正文、原文链接、配图、发布时间和栏目区分。真实快照显示 17 条报道中 16 条被输出为纯 `Text` 列表，栏目副标题代替了逐条来源。已启动 `NewsItem`、原文元信息读取与 editorial 栏目形制改造；真实模型再次生成和链接/图片实机验收前，`feat-a2ui-news-rich-items` 保持 `passes=false`。

- [2026-10-01] [用户·VERIFY] **A2UI 生成结果缺少 M3 设计层次**：用户以「今日新闻速览」截图反馈，当前界面呈现为长摘要 + 等权重单列卡片，缺少主次、尺度、布局与形状变化。源码核查：`A2uiSurfaceCard` 把上下文 summary 当可见标题；`tokens.ts` 为聊天流收窄字体尺度；catalog 只有 Row/Column 而无自适应网格/列宽；主题包当前只覆盖颜色；生成技能固定推荐「一条一张 Card」。建议先以同一新闻数据做新旧构图对照和真实窗口验收，再决定是否增加受控布局模板/响应式原语；已实现组件与色板不能直接视为观感通过。`feat-a2ui-visual-baseline`、`feat-a2ui-expression-pack`、`feat-a2ui-theme-packs` 保持 `passes=false`。

- [2026-09-30] [用户·DESIGN] **Agent 实时生成界面（A2UI 协议 + Material 3 设计语言）**：用户希望 Agent 在判断"界面比文字更合适"时自动构建 UI，直接发送 JSON（A2UI）而非 Markdown 语法，设计语言基于 m3.material.io，并要求一并设计交互逻辑与后端。已完成设计：A2UI v0.9.1 四消息 + action、sidecar 工具 `render_ui` + 两道 schema 校验 + 标准校验错误回灌自纠、前端自有 React 渲染器与 catalog、复用 `--ink-*` M3 令牌并补齐 typography/shape/elevation/motion、L0/L1/L2 交互分层（L2 必须先留可见操作回执再触发新 run，绑定 revision 与幂等键，权限等同用户输入）、action 随 `/chat` 结构化字段回传以复用准入/授权/账本、增量事件 + 收口快照回放、默认关闭的能力开关。含 7 个增量与 9 项待确认决策点。22:05 补充：内容自适应主题包（10 个语义主题包、HCT 构建期预生成色板 + 对比度校验、白名单 themeId、可锁定统一主题）与交互四层 L0–L3（L3 持续协作型含节流与成本提示）；不引入 @material/web 的判断已核查（web 组件库已归档、M3 Expressive 新形制 Compose 优先）。Proposed/planned，未改运行代码/Sprint/features。见 `docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md`、`.harness/registry/decisions/2026-09-30-agent-generated-ui-a2ui.md`。

- [2026-09-30] [用户·DESIGN→PLAN] **伙伴三列工作台与目标/欲望分层**：左列用户↔B 会话列表，中列用户↔B 聊天，右列当前会话关联的 B↔A 消息、任务状态与 A 工具轨迹；取消「对话/自驱轨迹」互斥页签和右侧必填初始目标。每个 A/B 任务仍须有具体目标和验收信号，由 B 从用户方向形成；B 的长期欲望延后设计。已排入当前 Sprint，尚未改运行代码；见 `docs/design/2026-09-30-companion-three-column-workspace.md` 与实施计划。

- [2026-09-30] [用户·DESIGN→PLAN] **可插话的伙伴 A/B 三方对话**：用户始终与 B 正常聊天，B 调度 A；A/B 运行期间用户可向 B 问进度、补充或改变方向。A↔B 是持久双向自然语言消息交互，A 可中途回报/追问，B 可回复/修订，A 回报后自动唤醒 B 继续，A 不作为 B 的工具。当前 A/B 外层 run 占用伙伴会话单活动槽，B 不接收运行中用户消息；B 当前以 `ChatRequest(role=user)` 直接启动 A 并等待结束。两条持久消息流、独立唤醒调度、任务版本与过时指令门控已排入当前 Sprint，尚未改运行代码；见 `docs/design/2026-09-30-companion-interruptible-ab-conversation.md` 与实施计划。

- [2026-09-29] [用户·DESIGN → 2026-09-30 PLAN/UI DESIGN] **智能体帮我审批模式**：普通对话与伙伴 A/B 自驱循环可选人工审批/独立 ApprovalReviewer；复用工具审批入口，保持可信授权、不可变边界和审计。无人值守拒绝/超时返回真实失败供 A/B 有界重规划，无合法路径则阻塞目标，不回落到人工等待。已有六切片实施草案；UI 首版在普通对话输入区和 A/B 启动区提供会话级开关，设置页全局默认后置；任意脚本自动批准须等受限 worker/Host 边界通过。planned/待排期，未改运行代码/Sprint/features。见 `docs/design/2026-09-30-agent-approval-reviewer-plan.md`、`docs/design/2026-09-30-agent-approval-mode-ui.md`。

- [2026-09-29] [VERIFY·Windows 后续批次] 设备可见性 API 当前只控制 main 窗口，尚未证明伙伴窗口避让/恢复前可见状态/多 DPI；W08 已修 DirectShow 名称、错误/超时与截图取消恢复，契约回归通过但真实设备验收保持 false。后续独立适配，不以本轮 mock 或 CI 配置代替实机证据。

- [2026-09-29] [用户授权·BUILD/FIX] 自我改进误杀最小修复已实施：共享 shell 执行层拒绝可识别进程终止（含包裹/编码），返回失败/审计；自身源码 cwd 注入独立绝对 Cargo target/build 目录，取消沿用私有 Job。原生 178 项通过，含真实离线 Cargo 模拟宿主存活验证；需重启 sidecar，完整 Tauri/macOS 实机与 OS 权限隔离仍待验/待实施。不新增 feature、不改 passes，见 `docs/testing/2026-09-29-self-host-process-protection.md`。

- [2026-09-29] [VERIFY·菜单重规划] **快速录入的入口收敛待决**：应用菜单项已移除（其 `Ctrl+Shift+Space` 快捷键随之消失），现仅托盘菜单可打开该窗口；是否彻底下线该功能（窗口/命令/前端监听）需用户决定。见 `docs/design/2026-09-29-app-menu-rework.md`。

- [2026-09-29] [VERIFY·菜单重规划] **标题栏品牌徽标版本号硬编码**（**2026-11-02 已解决**）：`ui/src/components/AppTitleBar.tsx:286` 固定显示 `OS 0.4.2`，而设置-关于页用 `getVersion()` 读真实版本（`tauri.conf.json` 为 `0.1.0`），属虚假状态展示；建议改为读取真实版本或移除该徽标。本次未改。→ 已改为 `Trilobite` + `SA <version>`（项目名不变，仅后缀 `OS` → `SA`），版本来自编译期常量（真源 `version.json`，见 `docs/architecture/versioning.md`）。

- [2026-11-02] [用户·BUILD] **品牌命名口径（已明确）**：项目名保持 **Trilobite** 不变，界面徽标为「Trilobite + `SA` + 完整版本」（原后缀 `OS` 改为 `SA`）；系统全称/定位是 **Super Agent System（超级智能体系统 / 超级智能体）**，用于描述"这是什么系统"，不作为产品名替换 Trilobite。因此 `tauri.conf.json` 的 `productName`、macOS `.app` 名称（`scripts/package_macos_app.py` 的 `APP_NAME`）、`src-tauri/src/main.rs` 进程名、crate 名、bundle identifier 与 `~/.trilobite*` 数据目录**继续使用 Trilobite，不属于待迁移项**。若后续希望 Dock / 安装包名也带 `SA` 后缀，需单独确认后再改打包脚本并处理已安装应用替换。

- [2026-11-02] [VERIFY] **`.harness/VERSION`（0.5.4）与产品版本无关**：该文件是 harness 模板版本，未被任何脚本引用，因此未纳入 `version.json` 真源；排查"版本号对不上"时不要与产品版本混为一谈。如后续需要，可单独定义为模板契约版本。


- [2026-09-29] [用户·DESIGN] 自我改进宿主防护建议：先两个 shell 入口统一拒绝可识别进程终止、取消仅作用于登记任务，并隔离 Cargo target/build 输出目录；再以稳定宿主/broker + 受限 worker 验证 OS 权限边界，覆盖任意代码入口和不可变监督加载路径。关键词/提示词/Job 均不能单独宣称沙箱。Proposed/planned，未改运行代码/Sprint/features，见 `docs/design/2026-09-29-self-host-process-protection.md`。

- [2026-09-29] [用户·VERIFY] **自我改进误杀自身宿主**：用户以 no-watch 命令启动，账本确认 16:34:14/17:23:42 两次均停在 `taskkill /F /IM cargo.exe /T` 工具调用，意图清构建锁却把 cargo run 下的宿主一起杀掉；Tauri 随后清理 Vite，独立 Stop-Process 实测复现 `Exit status 4294967295`。需保护宿主/侧车/启动祖先，构建清理只作用于工具自身创建且验证归属的 PID；私有 Job 清理不能阻止命令主动杀其他进程。防护 planned，未改运行代码/features。见 `docs/testing/2026-09-29-dev-process-exit.md`。

- [2026-09-29] [用户·VERIFY → FIX] 截图反馈 shell_exec 固定 30 秒导致 Cargo/前端构建超时，`start /B` 仍被终止且 UI 误显示已完成。已修复为默认 120 秒、可配置 1–600 秒，超时保留日志并在普通/授权聊天分支发送失败状态；原生回归 217/前端 15 通过，需重启 sidecar 后实机使用，功能状态未改。证据见 `docs/testing/2026-09-29-shell-timeout-fix.md`。

- [2026-09-29] [用户·持续旁路语音/DESIGN] 希望语音侧拥有独立 LLM 对话上下文，定期观察主 Agent 后自行生成口语。建议在当前单句独立表达基础上增加每 run 有界解说状态，事件更新+定时判断，有新重要事实才调用；只读公开进展/动作状态，区分生成与实际播放，不回流主任务，不无变化重复解说。可改善连贯性属于推断，声音需单测；Proposed / planned，未改运行代码/Sprint/features，见 `docs/design/2026-09-29-stateful-voice-narrator.md`。

- [2026-09-29] [VERIFY·用户口语澄清/DESIGN] **优先口语措辞，不只是声调**：用户希望“收到、好的、我看看、咦、哦、哈哈”等随场景出现。11:42 新代码任务两条 commentary 全为自然、无标签/上述措辞，合成前文本已是执行汇报。建议独立无工具的口语表达步骤，基于可信公开进展生成短稿与 tone，再由豆包发声；可先复用有效文本模型，但增加异步调用成本/时延。该提案随后获得用户授权并实施（见已规划区）；真实口语/声音仍待证据。详见 `docs/design/2026-09-29-spoken-expression-layer.md`。

- [2026-09-29] [VERIFY·用户反馈] **文字和声音仍机械**：11:14 实际 DeepSeek 任务三条 commentary 均没有语气标签，全部降级自然；已确认 11:08 的新 sidecar 使用本仓源码。已修正为说旁白时必选白名单语气、直接对用户交流的正反例、系统上下文末尾注入及更明确的合成演绎指令；新增同正文五种语气试听，后端 151/前端 245、UI/桌面构建通过。真实模型遵循与听感继续 experimental，按 `docs/testing/2026-09-29-expressive-agent-commentary.md` 分开测试。

- [2026-09-29] [用户确认·旁白口语/语气 BUILD] **自然口语与适度情绪**：已实施文本提示口语化、五种可选白名单语气元数据→动态豆包 2.0 指令，替换固定“平静”；情绪跟随真实发现，字幕/语音正文剥离标签，不新增说话工具或逐句改写 LLM。后端 141/前端相关 64 项回归通过（experimental），真实声音效果待用户按 `docs/testing/2026-09-29-expressive-agent-commentary.md` 试听；截图不能代替音频 A/B 或完整云端验收。详见 `docs/design/2026-09-29-expressive-agent-commentary.md`。

- [2026-09-29] [用户确认·执行旁白 BUILD] **执行循环中的自然模型旁白**：已授权并实施 agent_narration 公共 content → 工具轮 commentary → 异步有界 TTS/字幕，移除固定开场，保留终态短解说；不播原始 reasoning 或最终全文。代码与自动验证完成（experimental），真实 DeepSeek/豆包生效率与延迟待用户按 `docs/testing/2026-09-29-agent-live-commentary.md` 验收。report_progress 仍为 content 不稳定模型的 planned 兼容候选，只在实测后评估，不等待播放。详见 `docs/design/2026-09-29-agent-live-commentary.md`；基础云端验收也待用户结果。

- [2026-09-28] [用户·语音设置位置/DESIGN] **明确语音配置入口与文本 LLM 的关系**：建议设置侧栏新增独立“语音”（LLM 后），含豆包共享凭据、语音输入、输出、解说；全局配置由主/伙伴共用，会话保留即时静音/停播。解说文本跟随 run 的有效 LLM，第二阶段同页增加本地 provider/资源；保存/待生效/测试状态区分。已补入语音实施文档 §8，仍为设计建议/未实现，不改 Sprint/features。

- [2026-09-28] [用户确认·语音两阶段/DESIGN] **先豆包云端 MVP，再 SenseVoice + Kokoro 本地化**：供应商与阶段顺序已确认；MVP 为按钮录音 → 转写预览/编辑 → 手动发送 → 现有 ChatRun → 开始/终态短解说 → 豆包 TTS 播放。下一阶段用 sherpa-onnx 本地音频 provider 复用同一契约；“小 T”唤醒、过程解说、自动发送和全双工后置。具体接口、凭据、文件拆分与验收见 `docs/design/2026-09-28-voice-cloud-mvp-and-local.md`；决策见 `.harness/registry/decisions/2026-09-28-voice-cloud-local.md`。**设计已产出，开发尚未排期/实现，不改 Sprint/features。** 下方两条为历史候选评估，供应商与排序以本条为准。

- [2026-09-28] [用户·本地语音补充/DESIGN] **语音识别与合成可完全本地化**：候选一为 sherpa-onnx + SenseVoice int8 / Kokoro v1.1 中文；候选二为 Apple Silicon 上 MLX-Audio + Qwen3-ASR-0.6B / Qwen3-TTS-0.6B 的量化模型。保留事件驱动短解说；ASR/TTS 本地化与 Agent/解说 LLM 本地化独立。尚未实测硬件、性能或音质，未定案、未实现。补充见 `.harness/registry/decisions/2026-09-28-voice-interface.md`。

- [2026-09-28] [用户·语音交互/DESIGN] **按钮/“小 T”唤醒输入与智能体简短口语解说**：语音输入经 ASR 接现有会话；待机唤醒优先本地 KWS。输出根据真实运行事件、公开分析检查点和结果生成一两句日常解说，而非朗读全文或原始 reasoning。建议先验证按钮 + 豆包 ASR 2.0 + 豆包/MiniMax 流式 TTS，再加中英 KWS 与打断；GPT-Live client delegation 作为更自然全双工前台的后续候选。须验证“小 T”误唤醒/漏检、回声、播放去重与状态接地。**Proposed，未排期、未实现**。见 `.harness/registry/decisions/2026-09-28-voice-interface.md`。

- [2026-09-28] [VERIFY] **OpenCode DeepSeek thinking 档位已生效但真实推理流在客户端适配层丢失**：运行账本确认 `deepseek-v4.1-flash` 的 `requested/effective=high` 且工具轮保持 `follow`；但 `opencode` 的 chat/completions 分支统一使用 `ChatOpenAI`，不会保留 DeepSeek/OpenAI-compatible 流式 chunk 的非标准 `reasoning_content`，而直连 DeepSeek 使用 `ChatDeepSeek` 可正常保留。当前 UI 所见“思考过程”还混入了工具选择轮普通可见文本，容易形成已输出 thinking 的假象。关联缺口：结构化 reasoning 解析只读取块内 `text/content`，会漏掉 Anthropic/Gemini/LangChain 新格式的 `thinking`、`reasoning` 与嵌套 `summary[].text`；Kimi 虽声明档位能力但没有请求参数映射；OpenCode 除 DeepSeek 外的 GLM/Kimi/MiniMax/Qwen 等模型能力尚未按实际协议登记。建议先修 OpenCode DeepSeek 专用适配、统一 reasoning 归一化与 provider/protocol 能力矩阵，并补 raw streaming chunk 端到端回归。

- [2026-09-28] [用户·SDK 统一/DESIGN] **评估把全部模型接入改为官方/推荐 SDK**：用户指出 OpenCode Go 对 DeepSeek V4.1 Flash 推荐 `@ai-sdk/openai-compatible`，希望提高兼容性与稳定性。初步结论：该包是 Vercel 的通用 OpenAI-compatible TypeScript 适配器，并非 DeepSeek 厂商 SDK；OpenCode 官方也按 endpoint 分别推荐 `@ai-sdk/openai`、`@ai-sdk/openai-compatible`、`@ai-sdk/anthropic`。现架构为 Python sidecar + LangChain `get_llm()`，且已使用 `langchain-deepseek` / `langchain-anthropic` / `langchain-google-genai` / `langchain-openai`，不宜仅为修 reasoning 引入 Node 模型网关或全量迁移。推荐建立 Python provider/protocol adapter registry，按协议负责请求映射、推理块归一化、历史回放、工具调用与 usage；只有在战略上决定把整个智能层迁到 TypeScript 时，再独立验证 AI SDK 方案。

- [2026-09-23] [用户·最小欲望自循环/DESIGN] **先用单一认知张力跑通伙伴的非用户驱动闭环**：不引入 SNN、多欲望竞争、Research 委派或新调度体系；欲望作为持久 `DesireState`，由薄 `CompanionLoopController` 自动串联“形成欲望 → 可公开思考摘要 → 复用现有 ReAct/工具链行动 → 结果评价 → 继续/满足/重构”，运行和事件重放复用 `ChatRunSupervisor`。前端在伙伴窗口新增独立“自驱轨迹”页签，按循环展示欲望、思考摘要、工具行动、结果证据和张力变化，且不把内部循环写成聊天消息。首版候选取舍：自循环占用当前 conversation 的单活动 run，人工继续对话前先暂停；待用户确认后进入 PLAN。见 `docs/design/2026-09-23-companion-minimal-desire-loop.md`。

- [2026-09-23] [用户·伙伴核心重置/DESIGN] **伙伴智能体从普通对话基线重新定位**：Research 委派不是核心，不应成为当前实现主线。保留独立窗口、`companion` 会话隔离与普通 ReAct 对话代码；旧的 OrganismCore/SNN、Concern/Direction/Workstream、Manager/Research 双角色、委派/Trace 和 UI 路线图全部归档，不作为新设计的上位约束或直接实施依据。新设计须从自驱感知、长期记忆、内在驱力、自主行动与真实结果适应的闭环重新论证。历史材料见 `docs/archive/companion-pre-reset-2026-09-23/README.md`。

> 2026-09-23 之前所有伙伴、OrganismCore、SNN 主动探索和 Research 委派相关待评估条目均属于旧方案背景；保留文字仅为历史追溯，不再进入计划，除非新设计重新论证后明确采纳。

- [2026-09-20] [用户·伙伴工具同构与协作可见性/DESIGN] **伙伴不做角色级工具限制，Agent 间完整协作轨迹待 PLAN**：Companion 与 Research Agent 复用同一 `AgentLoopKernel`、工具注册表和执行机制；伙伴可自行搜索、分析、修改和验证，也可把具体重任务委派给 Research，“优先委派”只作为提示策略。工具准入仍服从项目作用域、用户授权和不可变系统安全边界；活动执行租约、stale/revision 与幂等属于并发正确性，不是角色 ACL。两者实际自然语言往返、上下文清单、工具参数/脱敏结果、证据、阻塞、修订、Outcome 和 usage 持久化为只读 `DelegationTrace`，可从 Workstream 展开查看但不进入第三套可写对话；隐藏思维链、凭据和受保护监督指令不展示。见 `.harness/registry/decisions/2026-09-20-companion-tool-parity-visible-trace.md`。

- [2026-09-20] [用户·伙伴/Research 三方关系/DESIGN] **伙伴与 Research Agent 的交互边界待 PLAN**：用户侧保留两套独立对话——`main_agent` Research Conversation 与 `companion` Conversation；Companion—Research 不建立第三套可写 Conversation，而采用 `DelegationTask / DelegationMessage / ProgressEvent / BlockedRequest / TaskAmendment / ResearchOutcome` 协议，完整过程进入只读 Trace。Companion 是 Direction/Workstream 唯一 owner，Research 是单个 Delegation executor；后台阻塞先回伙伴，由伙伴利用长期上下文解决，确需用户时只生成一个 `needs_user`。同一冲突性作用域使用执行租约，前台用户修改使后台任务 stale，接管前先暂停后台 run；禁止 Research 反向委派或创建长期 Workstream。待实现候选 `feat-companion-delegation-boundary`，详细见 `.harness/registry/decisions/2026-09-20-companion-research-delegation-boundary.md` 与 `docs/design/2026-09-19-companion-agent-executable-design.md`。

- [2026-09-20] [历史归档·伙伴独立 UI/DESIGN] **伙伴采用独立悬浮入口、完整控制中心和独立对话列表**：此方案已被 2026-09-23 的伙伴核心重置取代，仅供历史参考。原设计入口保留归档跳转，概念图位于 `docs/archive/companion-pre-reset-2026-09-23/assets/2026-09-20-companion-ui-concept.png`。

- [2026-09-19] [用户·伙伴定位重对齐/DESIGN] **伙伴智能体统一可执行设计待 PLAN**：伙伴定位为跨时间的目标管理者与推进者（理解用户、持续感知、主动发现、排优先级、委派、验收、继续/转向/等待），Research Agent 定位为受结构化 `DelegationTask` 驱动的研究与执行智能体。用户可只给模糊 Direction；伙伴须通过 Orientation Loop 自主形成暂定目标树、选择 horizon 并做低风险探索，不能因事实/方法/一般优先级不清就等待用户。现有 discovery 从“问题卡片”升级为带目标/状态/证据/成果/下一步/唤醒条件的 Workstream；取证后必须再综合，同名问题的新证据更新 revision，伙伴在已有授权与低风险范围内无需用户说“继续”。Workstream 达成后强制 AchievementReview：冻结原成功标准，检查残余缺口/副作用/新机会，再创建 successor 或转入 maintaining，不能把 completed 当作整个长期方向终结，也不能无限移动目标线。SNN 保留为可选候选选择器而非伙伴本身；监督器、凭据、代际/回退、评测基线和不可逆授权边界不变。统一设计：`docs/design/2026-09-19-companion-agent-executable-design.md`；建议下一次 PLAN 按 contracts → context/store → orientation → shared AgentLoopKernel → ResearchExecutor → manager/outcome/achievement loop → workbench → optional SNN 拆分，当前未修改 `features.json`。

- [2026-09-18] [VERIFY·用户截图] **未绑定对话的“按文件名阅读项目文档”未进入项目选择/绑定流程，反而调用已收起的 workspace 工具**。截图中用户只给出 `2026-09-10-human-centered-intent-reasoning.md` 并要求分析；会话保持“未附加项目”（正确），但模型仍按旧的通用工作区策略调用 `search_files` / `list_dir`，运行时返回“未知工具”。根因：未绑定策略只覆盖修改/开发等写入意图，且与更早的 full-tier “明确文件名→查工作区”提示词冲突；目录摘要也不能以文件名消歧项目。修复应让未绑定态优先规则覆盖通用工作区规则：文件名/项目文档读取请求在未点名项目时说明边界并展示/请求选择项目；已点名或目录可唯一匹配时先发绑定确认，确认后的下一轮才读取。补充行为验收：无可消歧项目时绝不调用 workspace 工具。

- [2026-09-17] [VERIFY] **自我迭代期间同一工具调用被 UI 重复显示**：运行 `63e84f7b-c681-41eb-a1df-adc76256640b` 的账本中，截图对应的后台 `npx vite build` 仅有一条 `tool_start`（seq=405），但 sidecar 访问日志显示该 run 在原始 `/chat` 流之外又出现两次 `events?after_seq=0` 订阅（22:06:05、22:06:12），最终形成三个消费者；同期 UI 日志明确记录 `MessageBubble` Fast Refresh invalidate 与两轮 `AgentPanel` hot update。现有 `feat-opt-chat-run-no-duplication` 修复只在单个 `chatRunClient` 模块实例内维护 `activeRuns`、`restoreInFlight`、`lastSeq`，HMR 生成新模块实例后这些保护状态互不共享；旧消费者也未被 abort，且重连 `fetch` 未绑定保存的 `AbortController.signal`。因此三个消费者会各自接受同一个 seq 并向共享消息追加三次。需将 run 消费者所有权/lastSeq 提升到 HMR 稳定的单例状态（或 HMR dispose 主动 abort），重连从已提交 seq 增量续传，并补跨模块重载的真实 HMR 回归测试；关联 `feat-opt-context-verify`。

- [2026-09-17] [用户反馈·过程指导缺口] SE runtime 只交付了执行基质，缺"什么时候该新增需求/拆任务/写文档/写日志/请验收"的过程指导与运行纪律，也缺强制规范。已出详细设计 `docs/design/2026-09-17-process-guidance-and-discipline.md`：四层 A 过程指导提示词（软·可进化）/ B 阶段技能 SKILL.md（软）/ C 运行纪律（开工 brief + 终态自动 run_summary 兜底）/ D 完成与阶段门控（硬·不可进化）；明确 harness `SESSION_START/END` 靠 Hook 拦 CLI agent、sidecar 非 CLI session 只能原生等价。**核对后收敛**：C 运行纪律、D 完成门控、开发日志（原增量 2/3）**已实现并通过**（`feat-proc-*` 8 项全 `passes=true`，含 brief/`run_discipline.py`/verifier gate/dev log UI）；**实际待做仅 A/B 指导层**——`feat-process-guidance-prompt`（步骤规则 + 当前阶段注入）+ `feat-process-skill`（1 份 `project-process` 手册技能），纯提示词 + 技能、无 DB 变更。§15 已定：A 层管"当前阶段+紧凑步骤规则"，**B 层只做 1 个 `project-process` 手册技能（不拆 7 份）**；`run_summary` 工具概览级、**仅异常运行才写**（与既有降噪实现一致）；brief 上限 合约 5 / 日志 5。待 PLAN。
- [2026-09-16] [用户确认·PLAN/BUILD] **Agent 对话上下文用量计**：在输入框下方提示行右侧（截图红框处）显示电池式上下文占用条，绿→黄→红渐变，悬停/聚焦显示最近调用输入/输出、窗口、run 累计、会话累计与精确/估算来源。上下文窗口按本地运行时有效值→Profile 覆盖→Provider 元数据→内置模型表→未知解析；token 统计由 sidecar 在完整 prompt/tool schema 装配后完成，Provider `usage_metadata` 优先、tokenizer/启发式估算兜底。**已排入当前 Sprint，追踪 `feat-chat-context-usage-meter`；本次仅实现窗口配置、计量事件、UI/持久化（Slice A–C），token 预算压缩保护保留后续 Slice D**，见 `docs/design/2026-09-16-chat-context-usage-meter.md`。

- [2026-09-16] [VERIFY] 连接中断后前端误判为空闲，导致后续发送被 `conversation_busy` 拒绝（**待修，2026-09-16 记录**）。根因：`consumeRunStream` 在未收到终止事件（done/error/cancelled）时也走 `finally → finalizeRun → clearPendingRun`，把用于重连的 pending 记录删掉；而 sidecar 设计为"订阅者断开不取消运行"，run 继续执行 → UI 显示 IDLE、发送键可点，发出去即被 `chat_admission` 拒。实测触发：Vite HMR 重载（对照 `runs.db` 中 run 仍在流式产出但前端已 IDLE）。修复方向：①仅终止事件或用户主动停止才 finalize/clear；否则保留 pending 并按 `/chat/runs` 状态重连或标记中断；②发送前若该对话有活动 run 则先重连跟随；③`conversation_busy` 改为瞬时提示，不落成助手消息、不写入历史。关联 `feat-opt-context-verify`（该收口验收应覆盖"断连后不丢失运行态"）。

- [2026-09-16] [VERIFY→FIX·已完成] **对话流式输出导致 WebView 主线程卡顿**：已在 `984bc33` 修复——客户端以 50ms 窗口合并连续 token/thought，结构化边界立即 flush；历史 `MessageBubble` 使用 memo 隔离，Markdown 去掉同一内容的 effect 二次解析。回归测试证明 200 个连续 thought chunk 至多产生 3 次助手消息更新；UI 166 项测试与生产构建通过。原始证据：本机 `~/.trilobite-dev/trilobite-chat/runs.db` 最新运行在 28.4 秒内产生 803 个 `thought` 事件（1496 字，平均 1.9 字/事件、14.2ms/事件，738 次间隔小于 16.7ms）。

- [2026-09-16] [用户·定位重定/DESIGN] **已排入当前 Sprint（2026-09-16），追踪 id `feat-opt-tool-history-context`**。长程智能体跨回合工具调用历史与结果必须进入上下文：诊断确认同回合内 ReAct 正常，但跨回合被前端 `toSidecarChatHistory` 剥离（仅回传 content/thought/deep_analysis/mentions/attachments），导致模型每轮重复读取（如 `.harness` 协议）、重复执行与证据链断裂；原决策 `docs/design/2026-09-10-chat-timeline.md`「不回传 toolCalls」为 InkNote 轻量问答遗留，已标记 superseded。**要求**：`ChatMessage` 扩展支持 assistant `tool_calls` + `role=tool`；有界化（近 N 回合原文 + 更早回合摘要/丢弃结果，单条上限、总预算）；改造 `_maybe_compress` 感知 tool 消息；大产物落工作区 artifact；保持调用/结果配对完整；反转 `convStorage.test.ts:123`。**未排期**，待确认：N 与字节上限、早年摘要 vs 只留调用、是否与"项目规则按会话缓存"合并为同一增量。决策记录见 `.harness/registry/decisions/2026-09-16-tool-history-in-context.md`。

- [2026-09-15] [用户·过程实现设计] 用户给出七阶段映射想法并要求写详细实现文档。已出 `docs/design/2026-09-15-project-process-implementation.md`：①七阶段**域无关**（discover 需求/分析、design 设计、plan 拆任务、build 执行、**verify=用证据确认验收而非仅单测**、release 集成打包、retro 回顾），阶段**可选/可迭代**；②产出落点=扩展现有 `materials` 承载设计/验证/发布/回顾产物（正文存工作区文件、DB 只索引）+ 新 `project_dev_log`；③完成合约（`evidence_kind` programmatic/semantic/manual + `completion` 只前进 + 执行者不可置 verified）+ 分层验证；④指导技能（可进化）与运行时门控（不可进化）分离；⑤过程 Profile 首批软件/数据/金融/写作。交付切片：增量1=开发日志+完成合约门控（**已排入当前 Sprint，见「已规划」**），增量2=阶段+方向区+资料扩展，增量3=阶段技能+Profile，增量4=发布/回顾产物。§13 已裁决：①产物落点=**扩展现有 materials**（参考材料栏）+origin/phase/kind；②`run_summary`=**运行时自动兜底 + Agent 可补充**；③`phase`=**需求级**（requirements.phase 为 owner，任务经 req_id 关联，项目为派生视图）；④Profile=**开放可配置**（非枚举、不授权限）。仅 Profile 字段结构留待增量3。
- [2026-09-15] [用户澄清·harness-kit] 用户明确：只**借鉴 harness-kit 对项目流程的管理方法与思想**，不搬运 `.harness/` 文件/hooks/install/vendor pack 等产物。据此重写为过程模型总纲 `docs/design/2026-09-15-project-development-process-model.md`：五层关注点（方向/规划/执行/证据完成/留痕学习）+ 项目级生命周期阶段 + 完成合约（验收标准+证据+不可自评+完成标记只前进）+ 决策/约束注册表 + 需求池方向分区，含 6 条不变量。上一版 `harness-kit-product-integration-kiss.md`（vendor pack/ensure/投影、按执行者分层）**已作废**——其前提是把 `.harness/` 文件真正铺进项目，与用户意图不符。5 条增量方向待 PLAN，4 项待确认见新文档 §11。
- [2026-09-15] [KISS 设计·harness-kit 产品侧整合]（**已作废**）原定：Trilobite 管理用户软件项目，完成状态按执行者分层、不做双向同步。设计落笔 `docs/design/2026-09-15-harness-kit-product-integration-kiss.md`：内置钉扎 pack（离线）+ `harness.status/brief/features/record/ensure` 工具（复用 `change_proposals`/`delegation`/capability 授权，ensure 同意门控且不写 CLI 配置）+ 产品 DB↔`.harness/` 单向投影（trilobite 模式产品 DB 权威、external 模式 `.harness/` 权威）；明确不照搬 tuicode 的 supervisor/autopilot（~50 模块），执行内核复用 SE runtime KISS。已确认本仓 `.harness/` 与 harness-kit-v2 逐字节一致，仓库研发流程无需再整合。4 项待确认见文档 §12。
- [2026-09-15] [KISS 设计·软件工程智能体运行时] 收窄版设计已落笔 `docs/design/2026-09-15-software-engineering-agent-runtime-kiss.md`：四处小改动（AGENTS/CLAUDE 分层发现与注入、`read_file` content_hash + `edit_file` expected_hash、`search_files` ignore+regex、`shell_exec` 进程组终止）+ 修改后验证提示词；零新增表/模块/Rust 端点，复用 `chat_run_events`。原 6 项待确认均给出建议（全部收敛），仅剩一项范围问题待用户拍板：`shell_exec` 输出是否必须流式到时间线（建议不进，另立工具进度事件通道）。确认后进入 PLAN。
- [2026-09-15] [KISS 评审·软件工程智能体运行时] 用户判断原设计过度复杂。评审结论：方向正确，但把 Codex 最终形态当第一版；收窄为单增量——指令发现 + hash 乐观并发写 + search 升级 + 命令边界，不新增模块/表。两个关键修正：① 复用 `chat_run_supervisor` 既有 `chat_runs`/`chat_run_events` 账本，不建 §12 的 `coding.db`；② 保留 shell 语法，边界放 OS 沙箱层，不采用 §10 的 typed argv。§13 代码图谱/LSP、§16 评测平台降为未排期。评审见 `.harness/registry/decisions/2026-09-15-se-runtime-kiss-review.md`，含 6 项待确认，确认后进入 PLAN。
- [2026-09-15] [用户·软件工程智能体设计提案] 新增旁路 `SoftwareEngineeringRuntime`：先治理项目文档真相源，再实现 AGENTS/CLAUDE 分层指令发现、RepoSnapshot、revision-aware patch、Host typed command/Git capability、编码 Run 状态机与固定仓库评测；MVP 为 Sprint A+B+C，代码图谱/LSP、多 Agent/worktree 后置。设计见 `docs/design/2026-09-15-software-engineering-agent-runtime.md`；**范围已被上一条 KISS 评审收窄，以评审结论为准**，待确认 6 项边界后再进入 PLAN。

- [2026-09-14] [用户·伙伴定位修订] 伙伴能力的核心可见纵向用例前移到自主探索 INVESTIGATE：基于 research_agent 执行内核，结合用户明确目标、实际处境和可追溯记忆，实际取证、判断并推进问题；结果回流 frontier 后仍由 SNN 决定继续/转向/等待。伙伴上下文需跨 chat 与后台共享，不能只改一段调查提示词；价值取舍、权限扩大与不可逆动作交还用户。评审见 `.harness/registry/decisions/2026-09-14-companion-investigator-boundary.md`，待确认后修订主设计。

- [2026-09-14] [用户·伙伴定位/设计提案] Trilobite 优先理解用户目标、处境、约束与习惯，帮助提出关键问题和下一步；增量接入所有模型档位的精简用户背景、历史会话无损归档与证据检索、Concern 当前事项、对话策略及纠正/时机反馈。保留 OrganismCore 的实验性探索角色，后续用用户目标关联候选，不把脉冲/检索命中/聊天 done 当作伙伴有效性。已核对 tiny 跳过用户记忆注入、save_conv 超 200 条删除原始会话等缺口；仅 Proposed，未实现/未排期。详见 `.harness/registry/decisions/2026-09-14-user-companion-context.md`。

- [2026-09-13] [用户·闭环方向修订] INVESTIGATE 复用 research_agent 实际取证与综合，用户主题贯穿探索方向；结果更新原问题，并把有证据关联的未解决问题/新线索生成派生 frontier，再由 SNN 决定继续、转向或等待。区分现有行为反馈与尚未完成的认知研究闭环，避免研究报告自我刺激。提案见 `.harness/registry/decisions/2026-09-13-directed-research-loop.md`；未实施/未排期。
- [2026-09-12] [用户·首版要求/设计提案] 内生探索首版必须在应用中可见SNN主动选对象、实际尝试、反馈学习与后续选择变化；设计为snntorch CPU混合策略，同版交付真实工作区探索+实验室，补独立学习测量、过程UI、持久化和闭环对照。具体设计为Proposed，未切换Sprint。详见 `docs/design/2026-09-12-organism-core-v1.md`。
- [2026-09-12] [用户·方向纠正] “灵性中心”不是可由提示词/规则覆盖的习惯快捷方式，而是持续的 `OrganismCore`：在无用户指令时仍由预测惊讶、学习进展、能力欲、未完成张力、挫败/厌倦和资源状态产生内生探索冲动；允许有预算的试错与无用功，以真实 Outcome 塑造世界模型、偏好和技能，必要时唤醒 LLM 形成假设与最小实验。先在可控微型生态验证发育现象，再接真实工具。详见 `docs/requirements/2026-09-12-intrinsic-agency-developmental-exploration.md`。
- [2026-09-12] [用户·用例分析] 习惯神经反射优先覆盖低风险的“熟悉情境→注册技能”：修改后选择验证器、测试失败诊断准备、重复事件习惯化/异常升级、只读上下文预取、工作台恢复和自主循环停滞识别；明确排除外部通信、交易、删除、授权、开放式推理与坐标回放。详见 `docs/requirements/2026-09-12-habit-reflex-use-cases.md`。
- [2026-09-12] [用户·架构复议] 建立独立“直觉系统”：固定反射处理先天/安全规则，`HabitCore` 从多次成功的“情境→动作→结果”中形成程序性习惯和动作块，LLM 负责陌生、低置信或高风险情境；SNN 可作为 HabitCore 的时序关联与动作选择后端，先用 snnTorch + Brian2 参考模型验证奖励调制学习、再视影子评测决定是否实现最小 Rust 常驻核心，不把 PyTorch 打入默认发布包，也不直接绕过确定性授权。详见 `.harness/registry/decisions/2026-09-12-snn-intuition-center-reassessment.md`。
- [2026-09-11] [用户·架构提案] 增加“协作浏览器工作区”：左侧为用户可见且可直接操作的持久浏览器会话，右侧为 Agent 对话；用户与 Agent 共享同一页面、标签页和登录态，遇到登录/验证码/高风险动作时可暂停并由人工接管，再原位恢复。建议先作为一等应用视图 + browser capability 实现，后续再抽成可安装插件。详见 `.harness/registry/decisions/2026-09-11-shared-browser-workspace.md`。
- [2026-09-10] [用户] 增强对话 Agent 的以人为中心意图理解：除字面问题外，结合前因后果推断用户为何现在提出、希望获得的直接结果及其下游目的，并据此优化完整用户体验；未确认动机只能作为可修正假设，不得心理诊断或越界。建议先做核心提示词 + 正反例行为评测。详见 `docs/requirements/2026-09-10-human-centered-intent-reasoning.md`。
- [2026-09-10] [用户] 增加“做梦”模式：在夜间或可配置周期内增量回顾历史对话、世界观察、Outcome 与反馈，形成带证据和反例的经验候选，再生成可评测的自我改进/进化提案；第一版只产出提案，不直接自改，后续接入隔离 generation 评测与回退。详见 `docs/requirements/2026-09-10-dream-reflection-mode.md`。
- [2026-09-10] [VERIFY] source candidate 隔离 `TRILOBITE_DATA_DIR` 后不会继承正式 `~/.trilobite/config.json` 的模型 profile 与 `api_key_providers` 标记；需要实现“复制非敏感配置快照 + Host 只读凭据代理”，不能通过共享正式数据根解决。
- [2026-09-10] [用户·架构提案] 建立智能体动态工作流运行时：Agent 按目标生成声明式 WorkflowSpec，流程可混合 Agent、注册工具、外部 API、受限代码和持久化人工任务，并支持手动/定时/事件触发、跨重启恢复、版本、预算与审计；短剧和电商维护作为领域工作流。详见 `.harness/registry/decisions/2026-09-10-dynamic-agent-workflow-runtime.md`。
- [2026-09-10] [用户] 评估将现有媒体工具与自主闭环扩展为 AI 短剧生产智能体；不仅接入视频生成 Provider，还需设计剧本/分镜、角色与场景一致性、异步任务编排、配音口型字幕、成片合成、质量评估、预算和人工审批闭环。
- [2026-09-09] [用户] 评估接入 SeedRealtime 类原生音视频全双工模型，将持续摄像头/麦克风感知作为 physical 通道接入情境图，并经既有受监督动作协议驱动智能体工作；正式排期前需确认第三方 API、实时会话协议、隐私留存、成本与区域可用性。
- [2026-09-08] [用户·方案修订] 官方定期发布开箱即用的 Seed Runtime；基础版从 GitHub/Gitee 拉取验签源码、按需安装开发环境，并管理 Python/React/Rust 全栈本地代际与 baseline 回退；详见 `.harness/registry/decisions/2026-09-08-official-seed-runtime-and-local-evolution.md`。
- [2026-09-08] [用户·第一批已完成] 分阶段清理旧笔记域：已删除生产入口不可达的 BlockNote/手写 UI/旧右栏与退役图谱前端；下一步把快速录入、PlanCard、聊天引用和项目 note id 迁移为工作区文件语义，并清理后端手写生成与图谱空壳。详见 `docs/design/2026-09-08-legacy-note-dead-code-cleanup.md`。
- [2026-09-07] [用户] 知识图谱后续以内部可调用组件/工具重新设计，不恢复为默认预加载或面向用户的笔记图谱入口。
- [2026-09-06] [用户] 工作区 Markdown 文件支持安全的预览/编辑切换；接入前确认切换式或分栏式交互。
- 从真实失败聚类形成 prompt、skill 和工具路由变体。
- Generation Manifest、隔离工作树、固定评测、晋升与健康回退。
- 在积累真实时序轨迹后比较规则积分器、bandit、普通时序模型与 SNN。
- 自主目标跨多个工作区/项目的统一管理页面。

- [2026-09-17] [VERIFY] **未附加项目的普通 Agent 对话仍隐式加载当前 vault 的代码项目上下文**。前端在无绑定时正确发送 `project_id=null`，项目敏捷数据/专属工具也会关闭；但 `run_chat` 仅以全局 `TLB_VAULT_PATH` 是否存在为条件，无视 `req.project_id`，仍发现并注入 `AGENTS.md`/`CLAUDE.md`、Git/manifest/验证命令并广播 `project_instructions_loaded`/`repo_status`。同时 `list_dir`、`read_file`、`search_files`、`write_file`、`edit_file` 属于 always-on 工具，未绑定对话仍可作用于当前 vault。结果是 UI 同时显示“未附加项目”和“项目规则/代码仓库”，并造成跨项目上下文泄露与意外文件操作风险。修复应建立单一显式作用域：未绑定时默认不注入 repo 规则、不暴露 workspace 文件工具；若保留独立“当前工作区”模式，则必须在 UI 明示其根目录/权限，且与“附加项目”区分，不能静默继承。

- [2026-09-17] [用户·DESIGN] **未绑定对话的项目发现与绑定建议**：未绑定默认不加载项目/仓库/工作区内容，仅保留按需调用的低权限 `list_projects`（有界摘要，不含物理路径/正文）与 `suggest_project_binding`。用户询问项目时可展示摘要；用户明确要求修改、开发或需要读取项目正文时，Agent 必须先发出结构化绑定建议，由用户确认后调用现有会话绑定能力，禁止自动绑定或把当前 vault/最近项目当默认。无关对话不自动查询全部项目。设计见 `.harness/registry/decisions/2026-09-17-unbound-project-discovery-and-binding.md`。

- [2026-09-17] [VERIFY→FIX·已完成] **“项目规则/仓库上下文按会话只注入一次”在 sidecar 重启后失效**。已在 `45167fa` 修复：将 conversation + context key 的 fingerprint 持久化到现有 `trilobite-chat/runs.db`，用事务保证比较与更新原子性；sidecar 重启后旧对话仍能识别已注入状态，规则/仓库内容 fingerprint 真正变化时仍会重新广播；SQLite 异常时降级为进程内缓存，不中断聊天。新增重启恢复回归测试，相关 sidecar 17 项测试通过。`feat-opt-context-verify` 保持 false，待真实应用重启冒烟收口。

## 已规划

- [2026-10-23] 伙伴自主迭代 I01–I08 已列入当前阶段的 planned 任务，全部未完成。旧“用户目标可推进时默认目标只让位”的策略由公平调度需求取代；现有运行行为未改，旧 G01–G06 验收记录不追改。计划见 `docs/design/2026-10-23-companion-autonomy-iteration-plan.md`。

- [2026-10-19] [用户·伙伴三方恢复实施/PLAN] 原 C01–C07 的功能验收保留并重新成为当前 Sprint；依据现代码调整为先消息身份/权威账本、再分离执行 lane 与父会话授权、接 B 入口和三列纵向切片，最后 A/B 往返、插话门与实机验收。上一浏览器 Sprint 的未完成项转为独立跟进，未取消或置通过。见 `docs/design/2026-10-19-companion-three-party-rebaseline.md`。

- [2026-10-12] [用户 OK·C0 BUILD/VERIFY] 用户批准独立 CEF 可行性实验，不代表批准 C1–C3 或直接替换主入口。已实现 macOS Rust/CEF 原生测试宿主与专用 profile；5 项测试/构建/Clippy，以及显示、点击/粘贴/缩放、虚构 Cookie 重启与退出清理通过。中文 IME、有效 sandbox、可信 UI 分离、Windows 最小启动仍待验，`feat-browser-cef-feasibility` 保持 false，WK 入口及 Agent 不变。上方 Proposed 条目为授权前历史，当前以本条为准。见 `docs/testing/2026-10-12-cef-c0-feasibility.md`。

- [2026-09-30] [用户确认·Agent 生成界面 PLAN] 用户就三处关键决策给出结论：**自建 React 组件 + 令牌 + 主题包**（不引入 `@material/web`）、**内容自适应主题默认开**、**L3 先不做**。已登记 6 项 `feat-a2ui-*`（contract / renderer-core / action-l2 / theme-packs / expressive-tokens / verify，均 passes=false）+ 1 项 `feat-a2ui-l3-continuous`（`status: deferred`）。**Sprint 已切换（用户 2026-09-30 决定：立即归档当前 Sprint）**：当前 Sprint 改为「Agent 实时生成界面（A2UI 协议 + Material 3 设计语言）」；「伙伴三方对话与三列工作台」8 项 `passes=false` 未收口（原因是排期切换、非验收失败），已写入 `current-sprint.md` 的「上一 Sprint 交接」段，**待本能力收口后切回**。其余决策点（生成方式、L2 默认、文字摘要、组件范围、高风险操作、总开关）暂按设计文档推荐值执行，I1 开工前可低成本调整。见 `docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md`、`.harness/registry/decisions/2026-09-30-agent-generated-ui-a2ui.md`。

- [2026-09-30] [用户确认·伙伴三方对话 PLAN] 采用三列伙伴工作台及可插话的用户↔B、B↔A 持久双流；首版同一用户↔B 会话仅一个活动 A 任务，B 基于用户方向建立具体任务目标与完成信号。七切片 C01–C07 已进入本 Sprint，均未完成。B 的长期自主驱动欲望、无用户输入时自发产生新目标延后设计和排期；旧的独立必填“初始目标”交互由 B 的会话任务机制替代。见 `docs/design/2026-09-30-companion-three-party-implementation-plan.md`。

- [2026-09-29] [用户·共享 Hook 约束] 共享 Hook 脚本与调用配置跨系统共用，当前不可为 Windows 直接改写；本轮 W13 的全部未提交改动已恢复到原样，延期 W13 并从 W14 当前依赖中移除。今后若适配，应另行提出独立平台入口和 macOS 验证方案。

- [2026-09-29] [用户·范围调整/BUILD] Windows 适配中的 TikZ/LaTeX 导出与视频生成当前不用，本轮延期 W09/W10，保留遗留实现和 passes=false；从 W14 综合验收移除视频依赖。其余路径、搜索/编码、下载、设备、环境上下文、链接、Hook 与 CI 按原优先级继续。

- [2026-09-29] [用户授权 PLAN/BUILD·Windows 智能体工具] 已登记 14 项 feat-win-*，复用 feat-runtime-node-windows；W01–W04 已实施：共享 shell 执行/私有 Job 树清理/退出码与输出编码、逐段免授权判定、同步异步 worker UTF-8、CRLF/BOM 局部编辑。303 passed、1 deselected，原有 145 项状态不变；从锁文件已有本地缓存补齐 pathspec，ignore 回归恢复。余下路径/搜索/下载/设备/媒体/提示/链接/Hook/CI 与真实应用/macOS/分发验收继续 planned。见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`、`docs/testing/2026-09-29-windows-tools-adaptation.md`。

- [2026-09-29] [用户授权·独立表达 BUILD→VERIFY] 在前两次旁白代码基础上实现公开进展 → 隔离口语稿/text+tone → 豆包 TTS，经现有播放请求异步调用运行有效 LLM，主任务不等待；移除执行模型强制选标签要求，保留解析/合成指令/试听/队列。后端 184、前端 248、TypeScript/生产 UI 通过；真实口语、音色和延迟仍待 `docs/testing/2026-09-29-spoken-expression-layer.md` 复测。授权优先于前述“不逐句 LLM”的历史设计限制。

- [2026-09-28] [用户授权·云端语音 MVP / BUILD→VERIFY] 豆包云端实现与自动检查已完成，用户接手真实账号与桌面音频验收；步骤见 `docs/testing/2026-09-28-voice-cloud-mvp.md`，状态以 features 为准。前面语音 DESIGN 条目为历史背景，开发排期以当前 Sprint 为准。下一阶段 SenseVoice/Kokoro，唤醒词仍后置。

- [2026-09-22] [用户确认·伙伴独立对话 MVP] 从 `d9f2062` 重新开始，当前 P3 原型保存在 `codex/archive-companion-p3-prototype`。本 Sprint 只交付真实 Tauri 独立伙伴窗口、严格隔离的 `companion` 对话列表和复用 `/chat/runs` 的完整 ReAct；不接 Research 委派、Workstream、自主调度、事件触发、Orb 或 Quick Panel。按 window shell → conversation namespace → chat UI → ReAct runtime → real-app verify 五项实施。规格：`docs/design/2026-09-22-companion-chat-mvp-plan.md`。

- [2026-09-15] [用户确认·项目开发过程模型 Sprint · 增量 1] **当前 Sprint**。按 `docs/design/2026-09-15-project-process-model.md`（总纲）+ `docs/design/2026-09-15-project-process-implementation.md`（实现）交付 8 项 `feat-proc-*`：开发日志 store/api/tools → 运行纪律（brief + 运行时确定性兜底 run_summary）→ 完成合约字段（evidence_kind / completion 只前进 / evidence_refs）→ 运行时门控（执行者不可自评 + programmatic 证据新鲜且退出码为真）→ 开发日志 UI → 收口。分支 `feat/proc-model`。**已裁决**：①门控 v1 仅 programmatic + 不可自评，语义档（独立验证运行）推增量 2；②任务↔需求沿用 `task_links` 分离表，不加 `tasks.req_id` 列，零迁移；③UI 纳入本增量。后续增量：增量 2=阶段+方向区+资料扩展、增量 3=阶段技能+Profile、增量 4=发布/回顾产物。
- [2026-09-15] [用户确认·软件工程运行时 Sprint] **当前 Sprint**。按 `docs/design/2026-09-15-software-engineering-agent-runtime-kiss.md` 交付 9 项 `feat-code-*`：文档真相源修正 → AGENTS/CLAUDE 分层发现注入 → git/manifest 只读探测与建议命令 → `read_file` content_hash → `edit_file` expected_hash → `search_files` ignore+regex → `shell_exec` 进程组终止 → 验证提示词 → 收口验收。分支 `feat/se-runtime`；`shell_exec` 输出流式明确不进本增量。**下一阶段**：项目开发过程模型（借鉴 harness-kit 思想，`docs/design/2026-09-15-project-process-implementation.md`，增量1=开发日志+完成合约门控）。
- [2026-09-15] [用户确认·可观测性 Sprint] 统一日志与可观测性：Host/Python/UI 三层以统一 JSONL 契约落盘到 `<数据根>/logs/`，跨层关联 id（session/run/conversation/project/generation）与统一脱敏；提供只读查询 API 与 Agent `read_logs` 工具；error/fatal 日志有界去重接入自主事件。共 8 项（`feat-log-*`），分支 `feat/observability-logging`。
- [2026-09-14] [用户确认·Chat 并行运行 Sprint] 不同 conversation 可并行执行、同一 conversation 单活动回合；新建独立 Sprint 交付 Slice A（进程内并行：per-conversation store、应用级 ChatRunClient、独立授权队列、Host 历史原子写、sidecar 准入）+ Slice B（可重连后台运行：ChatRunSupervisor + SQLite 事件账本、可重放 SSE API、重启 interrupted 语义），共 11 项。**Slice C**（工作区写冲突、JSON store 并发、Provider 限流诊断）延后待评估。详见 `.harness/registry/decisions/2026-09-14-multi-conversation-parallel-runs.md`。
- [2026-09-14] [待评估·Slice C] 共享资源并发安全：工作区路径锁或 expected_hash/revision 冲突检测、JSON/JSONL 全局 store 进程级共享锁、Provider 速率限制/退避/诊断 UI。 — 依赖 Slice A+B 的 run_id 审计与 supervisor。
- [2026-09-11] [用户确认·Phase 5] 自主事件迁入 sidecar 自有 SQLite（`<数据根>/trilobite-autonomy/events.db`），保留 `min(2 年, 10 万条)`；新增游标分页的观察详情全屏页（仅自主面板入口）；`consult_world` 支持按 `days` 查询历史观察。详见 `docs/design/2026-09-11-autonomy-event-store.md`。
- [2026-09-11] [用户·方案记录] 可安装应用采用「不可变信任根 + 外部可演进代际」分层；落地需补三块：①平台安装包（macOS `.app`/`.dmg`、Windows NSIS、Linux AppImage，自用可先 ad-hoc）；②Host 启动路径内建 Supervisor 自动代际解析（不依赖环境变量，含 bundled baseline 注册）；③bundled CPython sidecar 与 Python 蓝绿代际。详见 `docs/design/2026-09-11-installable-app-and-external-generations.md`（尚未进 features.json）。
- [2026-09-11] [用户确认·Phase 4] 发布运行时采用「Node 只服务进化构建」：baseline 用 Rust 内嵌 `ui/dist`，不随包携带 Node；仅首次 UI 进化时按签名 catalog 按需下载受管 Node + 构建依赖层。功能集为 node-artifact / node-ui-build / baseline-generation / ui-build-catalog / release-bundle-verify / node-windows。平台：先 darwin-arm64，windows-x64 随后。**Linux 平台支持推迟待评估**（不进 features.json）。
- [2026-09-10] [用户确认·Phase 3 分两段] 先做遗留清理（文章采集、Agent 手写、退役图谱、note_operations）与 `crates/trilobite-protocol`；后续再做 `trilobite-runtime`/`trilobite-capability` crate 迁移与 `src-tauri` 收敛，Note CRUD 移入 `trilobite-legacy`。详见 `.harness/registry/decisions/2026-09-10-phase3-legacy-cleanup-scope.md`。

- [2026-09-10] [用户确认·Phase 0 已完成] 预编译 Rust source Host 已支持随机端口 UI、源码 Python sidecar、隔离数据目录和候选快捷键隔离；后续实施 RuntimeInstanceManager、代际 UI dist 晋升、Rust crate 边界迁移和受管 Node/CPython 发布层。详见 `docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`。
- [2026-09-08] [用户确认] 对话接地：领域/实体检索注入少量观察 + consult_world；本地任务不注入。详见 `docs/design/2026-09-08-chat-world-grounding.md`。
- [2026-09-08] [用户确认] 自主主对象改为情境图：事件默认记录当下世界，聊天噪声不进议程；第一版只编译已有 PerceptEvent，网络/工作区/物理通道标为未接入。详见 `docs/design/2026-09-08-autonomy-situation.md`。
- [2026-09-08] [用户确认·待排期] 历史会话作为独立情景记忆：不按数量自动删除，以无损归档管理活跃列表；补充消息 ID/时间/actor，建立独立对话向量索引，并提供候选搜索与受控原文回读两阶段工具。详见 `docs/design/2026-09-08-conversation-memory-retrieval.md`。
- [2026-09-07] [用户确认] 当前 Sprint 仍按测试失败传感器 → 有界观察 → Outcome。之后补第一只轻量外感受器（显式订阅源）以及反射门的兴趣相关度（词表 + fastembed，不上 SNN）。详见 `docs/requirements/2026-09-07-lightweight-external-perception.md`。
- [2026-09-07] [用户确认] 智能体自操作采用交错迭代：Goal Agenda 后插入类型化动作协议与 L0 应用内控制；主动消息 Outbox、设置变更提案在 Scheduler 与 Outcome 具备后再进入当前开发队列。详见 `docs/design/2026-09-07-agent-self-operation-control-plane-design.md`。

## 已知约束与坑

- [2026-12-24] 主动搭话的最近上下文用于避重与理解语境，不能据此续办已收住的工具任务；有session_id也只走无工具闲聊，不刺激user_spoke或对占位判用户态度。浮动X-Bot参考仅为口吻与主动找话题，保留现有静默次数/夜间规则，真实模型的自然度与重复率须另行实测。见 `docs/testing/2026-12-24-voice-proactive-topics.md`。

- [2026-12-24] 机器人生命感小动作只改变画布内姿态，不改变原生窗口位置、对话气泡或命中层；不得用自动动作刷新用户活动/休息时钟。头部、减少动态、菜单/按下/影片需收稳，隐藏恢复不补播积压动作。见 `docs/testing/2026-12-24-robot-body-motion.md`。

- [2026-12-24] 语音首答不读取执行器原始工具证据，任务完成、当前界面状态与更早记忆须回完整流程核对；工具任务多一次轻量语义请求，首句和整任务延迟需分别实测。承接话只说明意图，播放失败/插话不执行依赖工具。见 `docs/testing/2026-12-24-voice-first-response.md`。

- [2026-12-23] 协作终端设计中，接管只能阻止之后的 Agent 写入，不能撤回已发送的字节或停止已启动的命令；SSH 重连不等于旧 shell 恢复。libghostty-vt 提供终端解析/状态，不能当作完整跨平台 GPU 控件。仅设计约束，未进行终端实测。见 `docs/design/2026-12-23-collaborative-terminal.md`。

- [2026-12-20] 分布式节点发现提案中，首次跨网入网至少需要一条可用线索。查到签名记录只说明曾公布过路径，实际可达性和对端身份须通过连接验证。仅适用于该独立构想。

- [2026-12-18] 订单明细的身份、内容变更和目标表粒度要分别核对。同一 SKU 可能有多个历史价格，同一订单也可能有多条同 SKU 明细。旧发货单方案的键与价格不能直接用于采购订单表。见 `.harness/registry/decisions/2026-12-18.md`。

- [2026-12-16] 语音分工按实时耦合/独立交付，不按事实/非事实或工具数硬派单。普通步骤复核必须允许互动讲解继续，选路不能绕过首个实际动作的承接口播/播放ack；未知动作交接先核对，不复制程序原文或将B accepted冒充完成。脚本模型测试不能证明真实语义分流准确率。

- [2026-12-15] macOS 单窗口选择器按整个应用的 bundle ID 排除自身，连主窗口也会被排除。伙伴工作台收起时独立观察停止。日程的自然语言说明不能证明触发时刻，需核对结构化规则和执行回执。

- [2026-12-15] 整屏观察可能把预览、提醒和时间线本身反复识别为变化。macOS 原生版本遮挡伙伴工作台所在矩形，也会遮掉矩形内被其他应用覆盖的内容。多屏、缩放和移动时的效果仍需实机验证。浏览器兼容路径无此遮罩，宜使用单独显示器。模拟时钟不能证明真实长稳或调用费用。

- [2026-12-14] 当前挂件隐藏或语音所有权变化可能关闭语音，会话关闭会清理工具任务和待审批项。关麦仍需值守时，独立观察必须具备自己的授权、停止入口及清理逻辑。不能借此保留旧语音审批。见 `docs/design/2026-12-14-observation-and-voice-plan.md`。

- [2026-12-14] 更新 9 月 9 日 SeedRealtime 可用性判断。火山引擎已提供 Doubao-Seed-Realtime-1.0 开发者接口和费率，账号权限未验。工具结果回填与操作后画面提交在协议中分开，需用只有新画面才提供的参数验证第二次调用。详见 `.harness/registry/decisions/2026-12-14.md`。

- [2026-12-11] 双远端（github/gitee）分叉同步时，版本真源取较高迭代号（本次 0.4.152 高于 0.4.149），派生清单与 Cargo.lock 一律以 version.json 为准并用 `pnpm version:check` 复位，不手工拼接两侧版本行 — 两侧各自 bump 会产生同一文件的必然冲突。`.harness` 三份清单（backlog/_index/constraints）都是双方在顶部追加，冲突必须保留双方条目并按时间排序，不能整段取一侧，否则会丢掉另一台机器上的决策与坑记录。

- [2026-12-09] 跨发言保留工具上下文必须保留来源轮次：全部旧ToolMessage不能拼在最新用户之后；旧动作晚到不等于本轮结果，自动恢复沿用原request_id，本轮显式查询才产生本轮回执。旧上下文应保留为带来源的证据，不用删历史或末尾重复用户消息掩盖顺序错误。

- [2026-12-09] 语音正常窗口内保留完整工具证据，接近模型窗口才压缩；摘要失败/取消保原文，未知动作保留保护且不重放。回读副本必须继承来源scope，查询TTL过期或仅句柄回执不得覆盖已读正文；仅恢复任务句柄时不为普通时间/闲聊增加Host范围往返。原始记录目前随运行中语音会话驻内存，不等于重启持久恢复。见 `docs/testing/2026-12-09-voice-mcp-codex-audit.md`。
- [2026-12-07] Windows适配须沿真实调用入口核对：主Agent通用文件工具已适配不代表语音descriptor worker可用，CEF启动分支存在不代表文件选择/打包完成；资源/硬件空实现与未知能力不得视作通过。安全边界需要Windows实现，不能直接去掉POSIX闸门。版本校验对生成TS逐字节比对会将CRLF检出误报漂移，官方sync只修本次检出，长期换行契约待修。— 见 `docs/testing/2026-12-07-windows-adaptation-audit.md`。

- [2026-12-03] 语音转写名称不是精确拼写，近音候选必须来自真实项目并与匹配结果分开；只在语义有歧义时用少量选项确认，不能变成切换授权口令。not_submitted预检查失败不能查询不存在的Host动作或污染为unknown，纠正前提后允许新调用首次提交；已提交未知动作仍只查回执。

- [2026-12-03] 执行前承接是意图说明而非授权或完成声明；运行时补充口播须经真实播放确认，被打断不执行后续工具。工具装载可跨发言恢复但不恢复已停止任务，文件回执元数据不能代替当前Host范围/界面状态。0.4.142已实施审查中的主要增量，完整持久任务接续仍planned；见 `docs/testing/2026-12-03-voice-react-optimization.md`。

- [2026-12-03] 语音UI历史可见工具轨迹不代表模型收到工具历史；跨发言重建context且只恢复最后6任务会丢掉先前打开回执。当前react覆盖上游system会丢附件上下文；app整包后加载files会卸载document_control。已复现、未修复，见 `docs/testing/2026-12-03-voice-react-integration-audit.md`。

- [2026-12-03] 已读正文不能仅因超过三批调用而在尚有预算时丢弃；异步终态应更新原任务，折叠索引必须保留分页与非空证据。next/prev相同参数在确认完成后代表新步，同调用重放仍须幂等，未知结果禁止盲目再翻页。见 `docs/testing/2026-12-03-voice-file-context.md`。

- [2026-12-02] 用户明确：项目切换、列目录和读取文件无需额外授权口令；不应在统一审核之外另加切换动词识别。具体危险命令/代码沿用已有审核。项目/路径合法性校验与授权弹窗是两回事；目录不存在须回明确错误，不能一律 query_failed。

- [2026-12-02] 有界工具目录必须支持卸载/换包，不能只追加到固定上限；本例常驻11＋files10＋app10超过28，重复加载不会自动腾位。worker succeeded 不等于业务操作成功；需解析内层回执，running与failed也不能默认画成完成。

- [2026-12-02] file-viewer 的统一 page/pageCount 类型不代表每个格式都实现分页；PPTX 3.1.2 的通用 applyViewState 忽略 page。放映桥需穿透 Shadow DOM，按真实计数器和 slide 确认，并在依赖升级后重验。语音异步任务 running/succeeded 与 UI 动作 completed 必须区分。

- [2026-11-24] [VERIFY·experimental] 两版真实短规范的自动抽取图在人工核对案例下24/24，自动提问9/24，直接阅读15/24。模型漏掉版本和案例前提且有把未知填为否定。保留确认案例入口，下一批资料要单独验证自由提问的事实解析与纠错。见 `docs/testing/2026-11-24-graph-cognition-document-pilot.md`。

- [2026-11-24] [VERIFY·experimental] 已知规则变更时重新学习 B 的前期及末尾均低于沿用旧参数，重置 Adam 收益不足 1 点。真实顶层包留出仍可复用完全相同的 pandas/NumPy 边，案例检索 8/8。继续寻找同边档位下由其他依赖链导致不同结局的真实组合，再评价图推理的增益。见 `docs/testing/2026-11-24-graph-cognition-online-revision.md`。

- [2026-11-24] [VERIFY·experimental] 在线局部反馈更新提升合成新组合，逐反馈比每八条按顺序等步更新早期差异不足 0.3 点。规则再修订后前 32 条反馈的快照均值低于冻结组，B→A 撤销仍未达标。在线服务要另测真实反馈时延、恢复和语义检索/规则基线。见 `docs/testing/2026-11-24-graph-cognition-online-feedback.md`。

- [2026-11-23] [VERIFY·experimental] 变化证据路径上的节点分类监督对 B→A 撤销几乎无独立增益，且六题低于同档只训答案。普通节点对照与变化节点约54%重叠，等量监督下须同时报告重叠、恢复、联合敏感和最差种子。完整R与E未通过，详见 `docs/testing/2026-11-23-graph-cognition-r-trace-supervision.md`。

- [2026-11-23] 四组等预算新图对照发现练习 AC/CA/BC/CB 可提高留出 AB/BA 合计六题，AB 达本小试标准。BA 撤销均值仍约70%–72%，最差种子未过；额外一致性损失没有稳定收益，完整 R 和 E 未验收。

- [2026-11-23] R 撤销后冷重算能修复部分历史依赖错误，原深层AB仍低于80%，新BA亦有残错。局部清状态可能损害反向组合或恢复，父节点读对不保证下游可组合。下一候选分别验证最终事实一致性与组合语义，E 待 R。

- [2026-11-23] 在新规则族、两种学习顺序下用等预算多分配48步给B，深层组合增益随顺序变化，均分/定向皆未整体过R。单规则纠正通过不代表同一规则在多步组合、撤销与恢复中也通过；保留本确认结果，下一方法需新留出，E待R通过。

- [2026-11-23] 深层B内容替换用真值参考可修复先前30/30，在原注意力保留时仍有效。诊断带特权信息。等预算48步查询继续训练优于本次额外消息监督；定向B续训在新开发图有效，跨规则族、训练预算重分配和原E3b独立协议待验。

- [2026-11-23] NumPy迁移四族先导所选档位标签一致，检索与图均在PyArrow留组全对，顺序检索领先。图结构增益需在同档位不同结果、多边依赖和独立运行库上验证。深层A→B原30误判的单边消息替换未修复，已圈定目标读出处，尚需区分关系转换与聚合。

- [2026-11-23] pandas 2.1.1 与 NumPy 2.0.0 在两组独立 macOS arm64/Python 3.12.7 环境中通过 pip check 后导入失败，运行标签须来自独立实际探针。图同类消息替换能修复部分开发图，但对覆盖子群中的深层 A→B 没有修复。参见实验报告。

- [2026-11-22] 依赖演示只读直接基础元数据，模型无参数更新；三个真实包/五模型重复和假设分支不可混算独立任务。未声明兼容性规律须靠独立真实测试标签，当前无领域学习/价值证据；E3c-D内部读出差异不等于因果定位。

- [2026-11-22] E3b证明取得/保持/纠正子门槛同时通过仍可能在未共同训练关系组合的单种子失败；关系隔离保护来自外部冻结。旧J7最终回归通过不能掩盖中途退步，须另报时间线；全核心/全部回放最终仅中性变化率1.15%>1%失败，不等于所有旧逻辑失效。原E3a文件保持，完整步续训160/160不能外推任意切点或驻留h/dirty缓存。

- [2026-11-21] E3a原复核按设计遇续训不一致即停止；补充audit收集所有切点结果而不把失败转通过。模块隔离的冻结参数仍可能有残留.grad并参与clip_grad_norm_，单存state_dict/Adam/RNG不足；须读verification的完整布尔结果，不能因文件存在宣称恢复通过。A2相对恒等敏感题普通16/长图5，纠正变化题另147/66，分母不能混用。

- [2026-11-21] J7拒绝采样在combined/24耗尽20000次上限，正式预测前仅扩大尝试上限并重新冻结，保留种子/任务/门槛及失败日志，旧J6源码不改；AST和旧/新开发数据/权重一致。softmax成对变化门槛约束五种子均值，个别种子最高2.34%仍须披露；等分数推断干预不替代重训均匀注意力对照。

- [2026-11-20] LLM写图的结构/版本校验不证明陈述为真；来源陈述、临时假设、演绎和神经预测须区分，生成结果不能自举为独立反馈。修订须失效相关派生结论；局部空查询不能解释为全图事实不存在。— LLM图工具设计。

- [2026-11-20] softmax注意力共同归一化不保证重复/零值/语义中性输入不变；注意力权重不是可信度或证明。关系注意力仍须测合取前提覆盖、撤销、旧有效知识保持，以及参数更新后的隐藏状态/KV缓存版本一致性。— Transformer图认知候选设计，尚无新实验结果。

- [2026-11-20] 若下一轮仍声称仅二/三输入训练，成对增强后实际入度也须≤3，不能二输入加两条或三输入再加边后仍把四输入算作未见；早期归档清单键为files_sha256，J5/J6为files，按实际结构验证。— 研究手册方法整理。

- [2026-11-20] J6 max的完全重复向量不变是结构保证，仍须独立测中性/冲突/正确性；事件前缀重放不是运行中状态保存恢复，事件控制写入也不证明实际稀疏执行或节能。训练覆盖因素同时改变训练/开发分布，固定图数与epoch不等于固定FLOPs。— `docs/testing/2026-11-20-graph-cognition-arity.md`。

- [2026-11-20] J5中性/重复前提须在相同事件及全图真值的成对图上检验；精确边去重的正确性来自人工结构处理，不能计作神经学会语义。消息缩放只降低当前错误，推理干预未达1%门槛，也不能替代重新冻结的重训对照。

- [2026-11-20] J4保存当前入边内容改善双输入撤销，但不保证输入数变化时的组合语义；三输入父节点读出正确仍可目标错误。辅助全节点监督时，保留组合必须全图排除，不能仅排除查询祖先；unknown是任务真值而非模型置信度，撤销后高unknown占比须用分层指标防止清空取巧。— `docs/testing/2026-11-20-graph-cognition-evidence.md`。

- [2026-11-19] 归档hash负向测试应先断言被篡改的数据集键实际存在；J3旧train键使首次归档探针失效，复核副本仅改train_short并完整重放通过。冻结源码须保留，辅助校验器修正应独立留hash/提交，不据此修改训练或成绩。见`docs/testing/2026-11-19-graph-cognition-holding.md`。

- [2026-11-19] J3事件保持/支撑约束是人工先验，短宽事件版预测一致、权重差约3.58e-7，不能视为额外独立种子。宽训练持续版静默变化多为更晚算对，不能一概称遗忘。J3受控通过不替代完整E1/E2或应用准入；冻结归档脚本旧键train在独立review副本更正为train_short后全部重放。— `docs/testing/2026-11-19-graph-cognition-holding.md`。

- [2026-11-19] J2显式支撑位把无支撑状态屏蔽为unknown，该误报为0是结构保证，不等于学会置信度或真值维护；更晚开始观察可成功，不保证观察后长延迟保留。课程和约束的收益未稳定叠加，单加约束最难四题均分0.5240但最差种子0.1172，不能据均值宣称可靠。— `docs/testing/2026-11-19-graph-cognition-revision.md`。

- [2026-11-19] J1普通联合计算成功不能替代长延迟/修订可靠性；门控组合外推推理F1 0.7598、四题全对0.4620。unknown传播及首次晚到写入失败；无任务梯度的Adam参数也可受正则显著变化，权重范数变化本身不是学习证据。— `docs/testing/2026-11-19-graph-cognition-joint.md`。

- [2026-11-19] 静态图组合成绩不能替代流式记忆验收。E1b脉冲电位增益在最难组均值约0.0005，种子区间[-0.2543,0.2554]，不满足±0.03等效；E2a脉冲记忆2/5种子满分，其余失败。连续状态可在先导中保留/修正，但实验实体银行由拓扑隔离、E1b/E2a为不同网络，不能宣称统一思考或真实长期记忆。— 冻结续验，见`docs/testing/2026-11-19-graph-cognition-followup.md`。

- [2026-11-19] E1a仅抽象三状态、六种固定关系和单有效路径；3000训练图只有180种唯一短查询程序，最难组一个LIF种子仅0.7531，关闭膜电位后同深度均分仍0.9471。通过平均门槛只支持受限图计算，不能声明通用思考、稳定跨时间记忆或真实节能。— 五种子冻结实验，见`docs/testing/2026-11-19-graph-cognition-e1a.md`。

- [2026-11-19] [官方资料核查·DESIGN proposed] 图谱实现选型须区分论文复现、检索框架与产品运行时：Microsoft GraphRAG README 已声明主要维护模式，不新增功能/接受新PR，保留缺陷与安全更新，且代码非官方支持产品；ToG/ToG-2主要提供Freebase/Wikidata实验管线，ToG-3 README仍将ReAct/Agentic查询列为planned。LightRAG有REST/WebUI/增量与删除能力；Graphiti有时间/来源/混合检索，但参考MCP/REST明确不具备生产部署的认证授权。上述为2026-11-19文档核查，未部署或性能验收，不代表已决定引入。来源：https://github.com/microsoft/graphrag 、https://github.com/DataArcTech/ToG 、https://github.com/DataArcTech/ToG-2 、https://github.com/DataArcTech/ToG-3 、https://github.com/HKUDS/LightRAG 、https://github.com/getzep/graphiti 。

- [2026-11-18] Excalidraw 0.18.0 即使设了本地资源路径仍会为 `FontFace` 注册 CDN 回退，引发隔离页 CSP 诊断。固定该发行版并在受管构建中将其回退变为包内地址，真实浏览器验证包外请求和错误为 0。— `docs/testing/2026-11-18-excalidraw-whiteboard.md`。

- [2026-11-17] 修复前语音用户开口无条件取消工具轮次、TTS总20秒deadline包含yield下游入队，不能只增加sleep或仅凭timeout认定供应商故障。0.4.89已接显式等待输入回送/屏障与独立网络预算；真实供应商/麦克风待验。— 见 `.harness/registry/decisions/2026-11-17-voice-user-response-wait.md`、`docs/testing/2026-11-17-voice-user-response-wait.md`。

- [2026-11-16] 动态展示首版使用Blob opaque iframe和包级资源lease；仅macOS隔离探针/Chromium验证，Windows与真实语音/完整重启独立验收。独立Node工具链按固定官方SHA获取；无在线服务/SharedArrayBuffer，WASM需显式声明，ZIP需要宿主。工程adapter探针不能计为真实Agent自主选库验收 — 见 `docs/testing/2026-11-16-presentation-runtime.md`。

- [2026-11-16] 真实记忆也可能来自选择性叙述；单条有来源不保证信息集合代表性，同源摘要和助手复述不能视为独立佐证。通用事实判断须限制无关画像影响，重要建议评估背景依赖，不能以用户满意或同模型多次同意替代事实验收。— 用户实际体验与本轮研究；防偏向机制仍为拟议方案。

- [2026-11-16] 当前`memory/context.py`兼容概览入口实际读全局core，scope不参与决策；日记检索同为全局，core无逐条来源映射。项目/组织情境必须另走可信范围与失效校验，不能把私有断言晋升至全局Markdown后宣称权限或删除可级联保证。— 本轮源码核对；拟议修复设计见`docs/design/2026-11-16-situational-context-architecture.md`，未改运行行为。

- [2026-11-16] 动态展示库不得通过修改产品package/lock、打包或库名专用Host分支实现；实际库字节属于任务触发后下载的运行时数据。浏览器ready/函数值正确不证明曲线已绘制，需实际画面、交互与恢复证据；Chromium探针不替代原生/真实Agent。— 用户约束与本轮探针，见第二阶段计划。

- [2026-11-13] 当前file-viewer 3.1.2通用handle存在getViewState/applyViewState/subscribe，但无具名放映/工作表公开控制契约；不得把extra或渲染选项视为已支持命令。应用动作兼容须版本协商，按需包须硬排除自动预加载并与档位装配一致，不能只靠文档声明。— 自操作方案源码复审，未运行时验证，见`docs/testing/2026-11-13-app-self-operation-design-review.md`。


- [2026-11-12] 不能由模型支持video或stream=true推导原生连续媒体输入、音轨理解与工具组合可用；相同GLM模型的托管端点与自部署文档所列模态不同。模型适配须按实际端点验证video/audio/tools/Realtime及限制。— 连续视频Agent选型官方资料核对，未实测。

- [2026-11-12] 语音历史目前ThreadTurn/详情主要含文字和工具轨迹，尚无稳定turn_id与结果引用，_scan会过滤空text；新增可先于语音完成的展示结果时，须补稳定轮次关联并保留结果型/中断轮次，不能只存临时URL、当前文件路径或依赖回复播完才归档。— 当前源码核查，拟议改造未实施，见语音结果设计。

- [2026-11-11] MCP修复以通用能力与已核验工具语义为依据，WPS只是案例；不得把其AX/截图/语音/串行规则传播至其他服务。兼容性矩阵含传输、旧配置、内容类型、并行、权限、故障隔离及性能，专项成功不代表整体通过。— 用户明确补充。

- [2026-11-09] 连续接收视频不等于无人说话时持续分析/告警，也不等于无限历史记忆；Qwen实时WebSocket图像输入存在先发音频与响应触发条件，Live会话需处理上下文和连接生命周期。视频观察必须独立验证触发、长期状态与漏检；现desktop截图每次隐藏/恢复窗口，不适合直接高频轮询。— 源码及官方文档调研，见连续视频理解提案。

- [2026-11-07] PCM播放完成以本段实际节点ended为准，AudioContext.currentTime与排程结束时刻可能有毫秒级偏差；末次onended漏掉marker后没有后续事件可补发。传输heartbeat只保持HTTP活动，绝不能用来确认播放或代替任务进度。受控原生复现见 `docs/testing/2026-11-07-voice-playback-ack-fix.md`。

- [2026-11-06] 演示讲解的完成必须以播放器ended并返回playback_completed=true为准，Host accepted或TTS合成成功不表示播完；打断后同批后续操作跳过、重载不重放声音 — 避免讲解尚在播放就翻页、已停止却晚到发声或重复朗读。

- [2026-11-03] 用户要求A/B实际过程由模型自主判断：不能把对话轮数、管理分类、B执行理由或恢复复选框变成停工门槛。刚性检查应有明确的去重、控制权、权限、真实证据或资源依据；提示词仍要求核对中断副作用、避免无进展往返。源码回归不代替真实模型行为验收，需重载sidecar生效。见 `docs/testing/2026-11-03-companion-dialogue-guidance.md`。

- [2026-11-03] B已读取的引用仍可能在最终结果中被模型抄错，读取时可恢复不等于提交时可恢复；必须拒绝无效决定并允许纠正，不能移除来源/权限核对或删去无依据事实后照常执行。A/B正文精简后原始证据仍须独立保存；源码与离线测试通过不证明当前长驻sidecar已加载或真实模型表达已验收。见 `docs/testing/2026-11-03-companion-reference-recovery-and-dialogue.md`。

- [2026-11-03] 多A的任务名额与模型服务容量必须区分：现有cloud共享池默认3/local1保持，等待模型的已准入任务仍占目标名额。共享项目只读并行须用持久access_mode和Python/Host共用工具声明强制限制，不能靠模型自述；B失败须用run→node映射回收，不能再选择第一个running节点。— R04实施与六A会话重叠集成测试。

- [2026-11-03] R04默认6是每目标执行上限和用户资源偏好，不代表吞吐最优或强制开满；共享服务容量/公平性及资源互斥仍生效。设置调低不强制终止已有任务，暂停/取消尚未退出的worker不能提前释放名额；A完成释放执行容量，依赖仍待B验收。— 用户确认并发与设置需求。

- [2026-11-03] 用户要求伙伴改造参考 `sidecar/skills/taoup-design-philosophy/SKILL.md`，以理解成本和变更局部化衡量简单，交付前减法审查；复用现有表/消息/Host门，不为重构新增状态真源或框架。目标快照的一致读不等于所有动态材料都在同一事务，实际提交仍须校验控制/契约；节点提交原子化也不代表全目标收口等所有入口已迁完。

- [2026-11-02] 功能测试/成功工具回执不能自动证明使用体验；模型评语、模拟用户操作证据和真人反馈须区分。静态截图不能独自证明输入/等待/取消/恢复体验；耗时/点击数不能脱离任务成为唯一目标。体验反馈只在适用场景参考，不能扩大授权或制造无限优化任务。— 用户对A/B交付体验缺口的反馈与设计讨论。

- [2026-11-02] 复审输入预算是估算装配目标，不能丢当前验收契约/权限/真实要求；超目标须显式标注。移出当前输入的资料必须持久可回读且受权限/任务等版本校验；系统取过的页不等于模型已核验。流首片段/空角色帧不等于持续进展，诊断须区分总期限、空闲、供应商超时与用户取消，不保存思考正文。— 全复审预算与超时修复。

- [2026-11-02] 结构化超时不等于供应商不支持function calling，不能不计次后切JSON重放并刷新120秒期限；格式兼容路径共享总预算。空闲检测须计工具参数等传输活动，原始思考不作为诊断持久正文。B上下文精简须保留有效节点验收契约/权限/用户要求，退役信息保留可按目标和阶段核对的原文索引。— 本次约360秒失败与工具参数静默流回归。

- [2026-11-01] 历史记忆注入与检索结果必须标明仅供参考，仅在当前任务相关时采用；不得因历史目标/计划/命令增加无关操作、恢复旧任务或覆盖当前要求/权威状态。仅写提示词不能证明不干扰，需装配边界及真实模型工具轨迹对照。— 用户对事件记忆方案的明确补充，运行实现待完成。

- [2026-11-01] B复审输入/结构化结果是独立审计，不是provider原始HTTP或业务验收证明；复审轨迹不能自动回灌执行对话，交接须有事实引用与有效版本，等待不能转成重复派单。companion_runs按新到旧返回，取最近三轮后按旧到新装有界证据；失效复审不可重开已完成节点。

- [2026-10-30] 语音B委托不能发到只读companion:b:home或冒充B/A；需Host登记独立会话、冻结明确项目并使用可信用户入口。提交回执未知先对账，不因插话/关麦重派或撤销。语音首版仅管理独立委托，已建立A任务才沿原控制核对revision；既有自驱目标和整个B调查轮的停止不在该控制范围。

- [2026-10-29] [语音V03] 文件查询依赖Host当前应用项目/可信根，不能从B目标或进程cwd猜范围；旧文件回执只自动给元数据，按需再核对原文，避免拖慢无关语音和跨项目泄漏。固定只读Shell不是通用OS隔离；POSIX文件描述符边界、根.gitignore及常规Git目录先实现，Windows/嵌套忽略/特殊Git工作树明确留验，不静默回退通用Shell。— 见语音阶段2验证记录。

- [2026-10-26] 能量门不能区分环境声与人声，静音自适应基线也不可无限衰减。使用ASR文字确认插话可减少杂音误停，但真实停播受ASR首字延迟影响；不等于声纹/指向性识别，也不能屏蔽所有电视/旁人语音。— 流式对谈实机反馈后的修正。

- [2026-10-26] Three.js RoundedBoxGeometry将radius限制为最短边/2，薄面板不能靠调大radius获得平面大圆角；应使用圆角Shape挤出并独立设置细倒角。— 伙伴前框方角修复。

- [2026-10-25] R05首版仅macOS source模式的已有单个UTF-8 UI/可进化Python文件；固定和现有专项测试从Git父版本冻结，开发中的UI/Python改动不能被应用覆盖。Windows/Linux、新建/多文件、主动发布启用重启仍未接通；Mac隔离器测试须在Codex外层沙箱之外验证，嵌套sandbox_apply会拒绝。

- [2026-10-24] 周期目标须按 work_round 隔离同名任务，保留历史完成状态；流程修订冻结旧 A 版本并重新核对，账本/保存流程不能冒充验收或实际定时器。— 通用 I05–I07 第一版，见 `docs/testing/2026-10-24-companion-ledger-procedures.md`。

- [2026-10-23] SQLite WAL 下循环读取 SELECT 游标未结束就升级写事务，可能在并发初始化时立即报 database is locked；目标会话注册先读完缺失映射再幂等插入，稳定映射不重复写入。旧 A parent/grant 不可直接随 UI 会话迁移，须按可信目标链接投影并保持原始作用域。

- [2026-10-23] I02 的完整验收需要真正受限 worker；当前通用 shell/Python/安装及启用产物均拒绝执行，自身源码等还需 I07 隔离变体。工具次数/有效期不等于费用和全局预算；I03 原生审批恢复需完整重启 Rust/sidecar 后验证。见 `docs/testing/2026-10-23-companion-i01-i03.md`。

- [2026-10-23] B 调度和 A 队列都严格按用户来源优先，仅改一侧仍可能饿死默认目标。历史语义搜索不等于增量阅读游标；即时 request_auth 的120秒进程内等待不等于持久用户待办。技能/工具名称不能证明低风险，实际执行、安装和核心改动仍须同一目标策略门。— 下一轮自主迭代源码核对。

- [2026-10-22] 伙伴目标页与协作对话切换时，授权队列须在共享外壳内，不能置于被 `hidden` 的聊天容器；隐藏父节点会使普通 fixed 弹层一起不可见。— 独立目标页集成回归已覆盖 awaiting_auth 与无隐藏祖先。

- [2026-10-22] 长期目标设定是元数据操作，不需要先绑定项目，也不能顺带执行项目工作；聊天目标先建议再确认。默认目标仅根据主 Agent 真实运行证据发现子目标。A 的交付终态与目标验收分离；中断先对账，不重放未知副作用，队列领取必须在持久事务内校验并发/目标版本/用户开关。

- [2026-10-22] B 的系统信封同时包含当前触发、历史任务与全局欲望，不能用整包文本判断本轮项目访问意图；应由服务端独立传递当前触发文本，且不改变 Host 项目工具权限校验。— 日常产品比较被长期目标中的项目操作词误拦截。

- [2026-10-21] 项目资料记录与本地工作区不是同一授权：未配置本地目录的已登记项目可以签发仅项目资料的 A 任务作用域，文件工具只能使用任务独立草稿根；项目文件端点必须拒绝空/相对项目路径。B 的启用/停止是用户意图，等待 A 或新证据是内部运行状态。— 避免 404 后永久等待、错误地要求手动继续，以及空路径解析到进程工作目录。

- [2026-10-21] B 全局 home 不能通过永久绑定来实现跨项目调查：A 新任务必须显式指定已登记项目，Host 固定项目 ID、原始工作区根和任务版本；A 续轮从任务作用域取工作区，不能沿用父会话绑定。项目根变动须拒绝；B 自己的跨项目写入轮次和内容/授权变更时的完整 C05 版本门仍待完成。— `docs/design/2026-10-21-companion-global-project-scope.md`。

- [2026-10-21] B 的长期欲望必须有独立持久身份、环境依据、状态和唤醒条件；仅把目标写进聊天提示词或恢复旧单 run 自驱轨迹不能跨重启持续运行。未绑定项目时，项目发现目录与结构摘要本身不授予项目文件权限；B home 的新增跨项目文件读取由独立 Host 端点逐次校验项目和路径，写入与 A 委托仍受原项目绑定和审批门约束。— 用户将 B 的自主定位提前纳入当前阶段。

- [2026-10-20] `backdrop-filter`（含 `-webkit-` 版本）会让该元素成为子孙 `position: fixed` 的包含块。侧栏 `<aside class="glass-pane">` 在 glass 主题下带此属性，任何直接在侧栏内渲染的 fixed 浮层（菜单、模态）都会按侧栏原点定位，垂直偏移一个标题栏高度。浮层必须 `createPortal` 到 `document.body`。— 文件树右键菜单偏移（147e108）；最小复现：backdrop-filter 祖先内 fixed 由 (100,200) → (100,321)，body 直属仍 (100,200)。

- [2026-10-20] Tailwind 颜色 token 是 `var(--ink-…)`，未声明 `<alpha-value>`，因此 `text-on-surface-variant/60` 这类带透明度修饰的类不会生成任何 CSS；需要弱化文字时用基础色类 + `opacity-*`，或 App.css 里的 `color-mix`。FileTree 等现存 `/50`、`/70` 同样是无效类。— REQ-128 构建产物核实：dist CSS 中不存在 `.text-on-surface-variant\/60`。

- [2026-10-20] macOS 上 `killpg` 对“只剩未回收僵尸成员”的进程组返回 `EPERM` 而非 `ESRCH`，两者都必须视为“清理已完成”，否则 `shell_exec` 正常退出路径会抛异常。EPERM 发生时 `ps -g <pgid>` 已无成员，可据此确认无活动进程泄漏。— 后台子孙清理用例稳定失败的最小复刻。

- [2026-10-20] B 的执行工具权限不得因协调角色而强制剥离；用户希望从提示词层面让 B 优先委托 A，允许 B 自行执行。提示词不能保证每次派单，真实模型验收需分别检查 B 的工具行为、B→A 消息和 A→B 回复。— 用户对伙伴分工的明确修订。

- [2026-10-20] 伙伴已开始的未绑定会话允许首次绑定项目；已绑定且有消息后不可改绑。此前无项目作用域的 A 任务不能因后续绑定而隐式换项目，必须由用户在新作用域下重发任务。— Host 绑定与消息作用域边界。

- [2026-10-20] A/B 任务“停止”是安全轮次边界：已开始的 ReAct 工具可能完成，状态先显示 `pausing`，A 收尾后才变 `paused`；进程异常退出时状态为 `interrupted`，先核对已完成 run/实际环境后才能继续，不自动重放未知外部副作用。— C04 实验实现；C05 仍需工具级版本门。

- [2026-10-20] 伙伴 B/A 并行必须把准入 lane 与父会话分开：准入按 `(kind, id)`，run/工具仍以 Host 验证的父伙伴会话取项目作用域；A 任务的项目绑定版本变化后不可继续按旧任务启动。Provider 并发容量仍共享，旧 run 账本需将缺失 lane 列迁移为普通 chat。— C02 实现与回归。

- [2026-10-19] 伙伴 Host→sidecar 可信消息入口使用进程内 Host 令牌鉴权；模型可调用的 shell 与 Python/solver 子进程必须剥除 `TLB_HOST_TOKEN`，不能从普通请求体接受 sender/channel。此令牌仍不是针对同一 OS 用户下恶意进程的隔离边界，共享主机部署需另行设计进程级保护。— C01 可信入口实现与威胁边界。

- [2026-10-19] A/B 新消息的发送者不能来自客户端 `ChatRequest.origin`/`role` 或 HTTP `Origin`；父 `session_id` 同时关联 Host 项目绑定、浏览器会话与普通 ChatRun 单活动槽，派生执行 lane 必须单独建模。通用工具在实际调用前及人工审批返回后都要检查 task revision。— 9 月计划不能照旧文件映射直接施工，见 `docs/design/2026-10-19-companion-three-party-rebaseline.md`。

- [2026-10-19] 预训练感知权重、公共识别数据与个人注意力价值标签应分开验证；代码公开不等于checkpoint即用，ANN2SNN不等于参数压缩/CPU节能，外部大SNN权重不能直接装进当前64单元Rust策略。— `docs/research/2026-10-19-snn-pretraining-options.md`。

- [2026-10-19] SNN感知注意力设计须区分变化/新奇与用户价值，以及保存/认知唤醒/通知；兴趣不能凭网络结构自动产生。旧autonomy/Organism已退役不作现存能力，工具路由权重不可直接复作多模态模型；本轮方向讨论不授权采集。— `docs/requirements/2026-10-19-continuous-perception-attention.md`。

- [2026-10-19] SNN中途采集片段不得清空前置证据后伪装启动示范；仅给教师started_mid_task标签不改变SNN输入。现有32动作/34含控制候选上限可先于256库上限阻塞；既有训练回放不能临时改称未见留出集。— `.harness/registry/decisions/2026-10-19-snn-improvement-review.md`。

- [2026-10-19] SNN相关性筛选不能直接当奖励；执行后复盘必须有实际结果引用，超时/取消/不确定不处罚。负面反馈暂缓标记独立于权重回退，同场景旧在线标签可失效但冻结种子基线不可改；奖惩候选仍须验证真实权重及概率方向和回放。— `docs/testing/2026-10-19-snn-outcome-feedback.md`。

- [2026-10-19] SNN总开关必须独立于学习偏好，关闭再开启不能恢复旧在途请求；“剔除无效上下文”须实际不构造对应工具消息对，不能只靠提示词宣称已删除。判断请求本身仍消耗一次模型调用，审计不删除，筛选理由不直接当纠正训练。— `docs/testing/2026-10-19-snn-switch-evidence.md`。

- [2026-10-19] SNN只读权限和离线回放通过不等于当前任务适用；未有同项目/同任务晋升前缀的预测不得执行，宿主限步/上下文摘录不能冒充SNN学会停止或执行后纠错。SNN审计正文与模型上下文必须隔离，历史保留来源但不重放正文。— `docs/testing/2026-10-19-snn-execution-guard.md`。

- [2026-10-19] SNN示范审查通过只代表模型教师判断，不代表用户满意或语义绝对正确；局部取证片段必须以defer交回大模型，禁止删除中间不支持动作后伪装完整ready轨迹。新增候选需随版本晋升/回退并额外验证旧选择不受干扰。— `docs/testing/2026-10-19-snn-teacher-review.md`。

- [2026-10-18] 小型SNN的稠密词法输入不能无限累积长中文正文特征，重复计数会造成发放饱和和停止决策漂移；适配器需限制特征数量，并按编码版本+模型哈希加载。原始正文独立传给分析模型，不能用特征摘要冒充完整证据。— `docs/testing/2026-10-18-snn-real-tool-integration.md`。

- [2026-10-16] 不能用“当前是否 running”作为旧快照能否替换内存消息的唯一判断：磁盘读取可能晚于 run 完成，仍会删掉完整回复。导航只负责选择和首次初始化；修改消息须明确走 setMessages。见 `docs/testing/2026-10-16-chat-switch-message-loss.md`。

- [2026-10-16] asyncio.Task 独立不代表跨会话无阻塞：Agent 共享事件循环，直接 requests/subprocess/SQLite 操作会暂停其他任务；准入当前按全局设置而非实际会话模型分池。优化不得删除项目权威校验、ContextVar 隔离或账本先持久化后广播语义。见 `docs/testing/2026-10-16-chat-concurrency-investigation.md`。

- [2026-10-16] CEF Overlay 的 CDP renderer 点击通过不代表原生 OS 点击可用；本机原生浮层会导致整窗无法点击，can_activate=false 亦未解决。— 控制改用系统菜单，真实命中/拖动由用户实机确认，保留 observer/签名日志另查。

- [2026-10-15] 受管 Chrome 的 CDP 端口仅绑定 loopback、用随机非零端口并隔离 Profile，但 CDP 本身没有鉴权，本机其他进程在会话期间仍可能访问。— 只对独立 Chrome 内容进程开放，不对含可信 UI 的 CEF 进程开放；远程/共享机器部署前须重新设计。CDP 模式若只断开 Playwright 就终止 Chrome，会丢失尚未落盘的 Cookie，正常关闭须先发 `Browser.close`；CDP 导航采用响应提交 + 后续 observe，不将 DOMContentLoaded 超时直接当访问失败。见 `docs/testing/2026-10-15-visible-browser-cdp.md`。

- [2026-10-15] Playwright 1.61 内置的有界面 `chromium` 为 Chrome for Testing；官方 `playwright install chrome` 安装到系统默认全局路径并可能覆盖现有 Chrome。— 不得把它当作“独立安装普通 Chromium”的实现，不能在未经明确选择隔离发行版/位置/维护方式时执行；`executable_path` 外部运行时需要专项兼容验证。

- [2026-10-15] 旧 CEF/Ozon 截图最终 URL 为 `seller.ozon.ru/`，新 Playwright 拒绝测试针对 `seller.ozon.ru/ch/`；不能只据两张不同路径的截图断言 CEF 同路径永不触发风控。— 需同 URL、同网络出口、登录状态与明确 HTTP 结果的受控对照；不把一次 UA 覆盖造成的连接关闭判成安全策略的确定根因。

- [2026-10-15] Ozon 实站验证中，普通 Chrome 无痕和既有 CEF 可打开入口，Playwright 驱动的系统 Chrome 155 却返回 HTTP 403 `Antibot Challenge Page`。— 同内核/同版本不等于同站点兼容性；H5 不能仅靠更换 Playwright 的 browser channel 判通过，也不能把 CEF 手动可访问外推为安全的 Agent 操作桥。

- [2026-10-14] 现有项目选择 UX 会把附带网页中的“项目/仓库/文件名”误判为工作区操作；浏览器只读模式须显式限制工具并跳过此 UX，不绑定活跃项目。新 sidecar 行为需完整重启主应用。CEF 私有管道线程需在 framework shutdown 前停止并 join；退出验证曾有 watchdog exit 2，最新无/有管道 exit 0，仍需压力复验。不得把源码/编译通过当作正常退出证据。

- [2026-10-12] CEF Retina 图标资源不能只放大画布：实际图形也须按 scale 绘制，否则 2× 图标显示为半尺寸。本次修正现有生成脚本与六个资源，18pt 中等线宽、22pt 图标框；未新增图标套装。— 见 `.harness/state/constraints.md`。

- [2026-10-12] **更正 22:57 标题栏结论**：此前检查/打包未重编译浏览器，可执行文件仍为 16:21，不能据旧截图断言 CEF 合成层不支持背景。CEF 在控件加入 Window/主题切换时会重置 View 背景；已用窗口级主题色与主题回调修复，保留原生窗口按钮和现有 `assets/icons`，暂固定 WK 浅色工具栏。暗色系统实机输入/前后退/刷新/zoom 已验；运行中系统主题切换未验。每次源代码修改后须先 `cargo build --locked --bins` 再运行 bundler，`cargo check` 不产生新可执行文件。— 见 `docs/testing/2026-10-12-cef-c0-feasibility.md` 23:07 记录。

- [2026-10-12] CEF C0 中 Rust wrapper 的原生窗口能力默认返回 0，需显式启用标准按钮/resize；macOS 粘贴快捷键还需原生 Edit menu/first responder。双视图改造后，Alloy window frame 在实机截图呈现紫色自绘胶囊，违背“原生 macOS 控制”约束；已改为 `RuntimeStyle::DEFAULT`，但因 Mac 锁屏尚未完成实机复核。中文粘贴不是中文 IME 证据，seatbelt 参数不是有效 sandbox 审计。CEF 默认后台组件下载/网络仍存在，无 Agent 不等于离线；产品接入前须审查隐私、组件/安全更新与签名，不以关闭安全更新/禁用 sandbox 换兼容。Windows 当前未实现。— 原生实验记录 `docs/testing/2026-10-12-cef-c0-feasibility.md`。

- [2026-10-12] Codex `workspace-write` 沙箱仅允许工作区写入时，默认开发数据根 `C:\Users\Administrator\.trilobite-dev` 不可写；同一数据库在沙箱内执行零行 UPDATE 返回 `SQLITE_READONLY`，沙箱外读写句柄及同一 SQL 均成功（回滚、无业务数据变化）。启动报错中的“迁移 projects.db”实际来自 `open_trilobite_db` 对 `trilobite.db` 的 schema 初始化，旧错误名称会误导排查。— 真实数据启动应从普通终端或获准的沙箱外进程进行；隔离冒烟可指定工作区内独立 `TRILOBITE_DATA_DIR`。原报错进程的启动来源尚待确认，不能仅据此认定所有只读错误都来自沙箱。

- [2026-10-10] WK 原生浏览器 P0：wry 0.54.4 的新建 WebView `.url()` 在 WK URL 尚未初始化时 panic；须用加载事件缓存。自定义 UI 协议的 opaque origin 不可作相等比较，shell 导航校验应保持 nonce/authority/path；macOS 原生父 frame 与 CSS 视口存在标题栏高度差，须测量换算，不写死 DPI/高度。完整宿主测试可能被既有 Keychain 流程阻塞；只用无凭据 smoke host 验浏览器，不批准额外凭据访问、不修改凭据边界。见 `docs/testing/2026-10-10-browser-manual-prototype.md`。

- [2026-10-10] 协作浏览器不能把 SSE 重放、120 秒 auth_gate 或 RuntimeInstanceManager trait 当成已具备持久人工续办/浏览器回收：需显式 checkpoint/suspend/resume、输入 drain/fencing。原生视图需宿主生命周期管理；独立浏览器子进程路线才需扩展目前仅 sidecar/local_ai 的实例 receipt。详见 `.harness/state/constraints.md` 与协作浏览器实现方案；当前未实施。

- [2026-10-10] 真实原生网页不能只用 Agent 队列或 React 遮罩保证接管；人工原生输入也需宿主屏障。锁定 Tauri 2.10.3 与 latest API 不同，WK 持久数据存储标识要求 macOS 14+，不能擅自提高最低系统版本或承诺旧系统的独立 profile。— 见真实可见协作浏览器 ADR，待 P0 验证。

- [2026-10-09] Gallery 跨项目视图下 `VaultResource.relative_path` 不再唯一（不同项目可有相同的 `.inknote/agent-scratch/...` 逻辑前缀）。任何消费 `list_vault_resources` 的调用点都必须按 `(project_id, relative_path)` 组合处理，否则会出现 React key 冲突、预览串图、误删。— 跨项目资源只提供预览/打开/删除，不提供「复制路径嵌入笔记」；解析与删除按归属项目数据目录，白名单仍严格限制在数据根内。

- [2026-10-05] Radix Themes `styles.css` 含 `:root` 色变量，`<Theme>` 包裹或页面级动态 import 本身都不能证明 CSS 只作用于 A2UI；Tailwind 3 的 reset/导入顺序也可能覆盖按钮外观。— 生产接入前须做 CSS 选择器审查、应用外壳回归和浅暗 Portal 核对；不通过则仅吸收局部形制到自有样式。

- [2026-10-05] 替换前端依赖后，仍在运行的 Vite 进程可能保留旧的依赖预构建缓存，使 A2UI 预览 HMR 失败并显示空白；重新启动 Vite 并强制优化后页面正常。— 验证新依赖时需使用干净开发进程，不能只在旧标签页刷新。

- [2026-09-30] Host 会话索引可作为模型请求参数之外的模式来源，但当前同 OS 用户权限的任意脚本仍可能改写其存储或访问 Host API；自动审批不等于隔离。任意代码执行类工具须在受限 worker/Host 边界实机验收后开放自动批准，预览版须标示范围。— `docs/design/2026-09-30-agent-approval-reviewer-plan.md`。

- [2026-09-29] 受管 shell 的 `start /B` 等后台命令仍属于该调用的 Job/进程组，可能持有输出管道；外层退出 0 不代表编译完成，调用结束会清理后代。长构建应直接执行并设置 `timeout_seconds`（默认 120、最高 600），超时必须传播失败并保留日志。— 截图同类原生复现与 31 秒前台回归通过，见 `docs/testing/2026-09-29-shell-timeout-fix.md`。

- [2026-09-29] Windows cp936、Unix 清理 API、复合授权和 CRLF 问题为改造前基线；对应四项 P0 已修复并有原生回归，路径大小写/组件边界仍待 W05。外部命令先检测 UTF-8/常见 UTF-16，再按 Windows ANSI 页解码，任意程序编码不能保证自动识别。— 基线见 `docs/testing/2026-09-29-windows-agent-tools-audit.md`，实施证据见 `docs/testing/2026-09-29-windows-tools-adaptation.md`；不以沙箱启动失败或可选依赖缺失冒充平台缺陷。

- [2026-09-29] 合并后 Tauri/Vite 开发端口为 31420，但语音入口来源校验硬编码 1420，导致 get_voice_context 被拒绝、设置页只显示泛化的“桌面服务未启动”。已改为 debug 模式匹配 Tauri 有效配置 devUrl 的本地同源；其他端口/外部来源继续拒绝，生产/源码 nonce 和窗口边界保留。Rust 来源校验变更需完整重启桌面进程，不能只刷新 UI。 — 源码/运行进程核对及两项 Rust 回归、前端相关 22 项与 UI 构建通过。

- [2026-09-15] Windows 当前 TCP excluded port range 包含 `1385–1484`，固定 Vite 开发端口 `1420` 在其中，绑定 `127.0.0.1` 和 `::1` 都会报 `EACCES`。 — 开发端口必须避开当前保留范围；项目统一使用 `31420`，并已验证可监听；修改时同步 `ui/package.json`、`ui/vite.config.ts` 和 `src-tauri/tauri.conf.json`。
- [2026-09-15] `ui/node_modules` 不能作为 Git symlink 跟踪；Windows 在 `core.symlinks=false` 时会把 symlink 目标检出为普通文本文件，导致 pnpm 创建 workspace 链接时报 `EEXIST`，且 `.gitignore` 不会忽略已跟踪条目。 — 已从 Git 索引删除旧 macOS 路径 `/Users/wuguirong/sourceCode/inknode/ui/node_modules` 的条目；未来不要重新跟踪生成目录。

- [2026-09-29] 独立表达每条选中进展增加一次文本调用与延迟，过程最多等待 4 秒、run 最少间隔 8 秒、原进展 10 秒有效；快任务可能在声音准备好前结束，届时静默丢弃过程句。格式校验不保证语义无幻觉；真实口语与听感仍需实机证据，不能据 mock 示例置实机验收为 true。 — 本次用户授权实施的 MVP 取舍。

- [2026-09-29] 新 sidecar 启动后，11:42 真实任务仍未产生语气标签或用户期望的口语承接词；直接 TTS 链路无法从书面进度自动得到口语表达稿。可确认文字生成缺口，不能由此证明 TTS 不支持自然演绎或 DeepSeek 本身不能口语。 — 只读公开事件 `f5c61936-0621-4038-b8fa-bf5399349d00`、进程时间与源码核对。

- [2026-09-29] 可选语气标签未被真实模型遵循，三条旁白全部自然回退；参数测试不能证明模型会选语气，也不能证明当前音色会响应。加强提示与独立试听后仍需真实新任务/音频证据，不按技术关键词强行推断情绪。 — 只读运行账本 `0aa4ad64-d86d-4ea3-9f24-b9bbf293cb04` 和进程启动/目录核对，详见口语旁白设计。

- [2026-09-29] 改造前豆包 TTS 对所有旁白发送固定“自然、平静”指令；本次已按旁白事件动态映射五种语气。2.0 指令仍需要匹配支持的音色，不能直接套其他版本 emotion/emotion_scale 参数。动态语气与文字口语化需分别验证，截图只能证明字幕，不证明真实合成听感。 — providers.py 请求体与官方文档核对，参数回归通过，尚未真实音频 A/B。

- [2026-09-29] 工具选择轮的 agent_narration 公开 content 不保证每个模型/轮次都有，无工具最终答复也会经过相同来源；必须在工具解析后分类，不能将所有 thought chunk 送 TTS。当前只接受短文本并设置 10 秒时效，快速完成或慢合成时可能只播放终态解说；需用真实多步任务测旁白生效率和延迟，再决定是否增加显式 report_progress。 — 本次流契约与调度回归；尚未获得真实 DeepSeek/豆包音频证据。

- [2026-09-28] 首次启动与 onboarding 重启可能并发生成 sidecar，令牌/端口不匹配造成 `/voice/status` 401。已用共享启动锁串行化、一次返回匹配端口与语音 token；修复后实机连接待用户复测。重新构建的 debug 包可能等待系统钥匙串访问确认，本次线程栈停在既有 `load_all_keys` 的 Security.framework 读取；由用户完成系统确认，不改凭据边界。 — 真实桌面冒烟与进程采样证据。

- [2026-09-28] 豆包录音文件极速版当前公开契约要求音频 URL；云端语音 MVP 改用一句话识别 WS 的实时 PCM 上传，结束后必须等最终包。TTS V3 是 chunked JSON/base64 音频，不能直接当 PCM body 播放。新增 `/voice/*` 须独立鉴权：现有 sidecar CORS 允许任意来源，而 `TLB_HOST_TOKEN` 是 sidecar → Rust 的高权限凭据，不能暴露给 UI。 — 官方接口与现有源码核对，详见语音实施文档。

- [2026-09-17] `pnpm tauri dev --no-watch` 只关闭 Tauri CLI 对 Rust/宿主侧源码的文件监听，不会关闭 `build.beforeDevCommand` 启动的 Vite watcher/HMR；本仓 `beforeDevCommand` 为 `pnpm --filter ui dev`，且 Vite 仅忽略 `src-tauri/**`，因此自我迭代修改 `ui/` 仍会热更新并重挂 React 边界。 — 排查自我迭代期间重复消费者时确认，不能把 `--no-watch` 当作“整个开发栈禁用监听”。

- [2026-09-15] 新增 Agent 领域状态（如"编码 Run"）时不要新建独立 SQLite 账本：`sidecar/tlb_agent/core/chat_run_supervisor.py` 的 `chat_runs`/`chat_run_events` 已提供 `(run_id, seq)` 事件主键、断线重连、取消与重启 interrupted 语义；建第二套库会带来两套恢复语义、两套重连逻辑和 schema 漂移。 — 原软件工程智能体设计的 §12 `coding.db` 即此坑，已在 KISS 评审中否决。
- [2026-09-15] 用"结构化 argv + 禁止 shell 解析"做命令边界会砍掉大量天生 shell 形态的开发命令（管道、`&&`、循环、重定向、环境变量前缀），导致工具轮数与 token 暴涨；且模型在 argv 形式上的表现弱于 shell 字符串。边界应放在"进程能写到哪"（OS 沙箱 / 进程组 / cwd），而非"命令长什么样"。 — 原设计 §10.2 的 typed command 方案已据此修正。

- [2026-09-11] 源码运行时的自定义协议 URL 带 per-instance nonce 前缀（`trilobite-ui://localhost/<nonce>/`），UI `dist` 必须用相对 base（`vite build --base ./`）构建；直接复制 `pnpm --filter ui build` 的绝对 `/assets` 产物会丢掉 nonce → 403 白屏。 — 打包/晋升 UI 时必须走 `build_ui_dist` 或相对 base 构建。
- [2026-09-11] 受管 UI 工具链在 Windows 用目录联接（`mklink /J`）回退，尚未在 Windows 实机验收；工具链 zip 归档对 pnpm 符号链接/junction 的保真也待验证。 — 本机为 macOS，Windows 分支只能静态审查。
- [2026-09-11] 发布运行时整包端到端验收（无 Node/Python/Rust 机器安装、进化时按需拉取、失败回退）需要签名密钥与 bundled CPython，开发环境无法完成，须在受信原生 runner 执行。 — 与 `feat-release-bundle-verify` 对应。
- [2026-09-11] 受管 `ui/node_modules` 工具链依赖 pnpm 安装布局（内部符号链接）；若改用 npm 或不同包管理器，链接/归档逻辑需重新验证。 — 发布流水线目前假定 pnpm workspace。
- [2026-09-10] 同一数据根同一时间只允许一个宿主实例：RuntimeInstanceManager 启动时若在 receipt 中发现存活的 host_pid 会拒绝启动；force-quit 后 PID 复用可能造成偶发误判。并行实例必须使用不同 `TRILOBITE_DATA_DIR`（source runner 已保证）。 — 这是防止 candidate 与 baseline 共享数据根/子进程的强隔离代价。
- [2026-09-10] 崩溃残留的进程组跨进程回收目前仅在 Unix 实现；Windows 依赖 Job Object 与句柄销毁，不读取 receipt 回收。 — 平台差异，待后续补齐。
- [2026-09-10] 端口改由子进程自绑定 `127.0.0.1:0` 后回报：Python sidecar 经 `INKNOTE_PORT_FILE` 写端口文件，llama-server 由 Host 从其自身日志解析实际端口。 — bundled sidecar 必须用本仓库新版 `sidecar/main.py` 重建，否则旧 sidecar 不写端口文件，Host 会等待上报超时；Phase 4 重建发布运行时需同步。

- [2026-09-10] 以 Node API 启动候选 Vite 时必须把进程工作目录切到代际 `ui/`；只设置 Vite `root` 不足以让 Tailwind 3 的相对 content glob 扫描到源码。 — 否则手写 CSS 会生效，但 `flex`、尺寸和 overflow 等 utility 不生成，整个界面表现为挤在左上角。
- [2026-09-10] source Host 为随机 loopback UI 开放 Tauri remote capability，窗口导航已锁定到启动 origin，但最终仍需每实例 token/nonce；不能把任意本机 HTTP 页面视为可信 UI。 — 动态端口无法在编译时逐端口列入 ACL，本机恶意服务是需要继续收紧的边界。
- [2026-09-10] React/TypeScript UI 不能像 Python 一样由 WebView 直接解释源码；源码运行模式仍需要 Node/Vite 转译，或在切换代际前执行 UI-only build。 — “只编译 Rust”可以避免 Cargo 重编译，但不能消除前端构建/runtime 依赖。
- [2026-09-09] SeedRealtime 尚未向开发者开放实时音视频模型 API，官方建议以 RTC + 视觉抽帧 + Seed LLM + 工具调用替代。 — 当前不能把 SeedRealtime 作为可调用 Provider，实时物理感知层必须保持供应商可替换，并允许级联与原生全双工两种实现。
- [2026-09-08] 普通 `pnpm build` 不是可分发的开箱即用构建：release 编译必须提供运行时清单公钥，且仓库内 `resources/sidecar` / `resources/runtime` 默认只有占位文件；完整构建还需签名私钥并通过 `scripts/build-local-release.py` 生成 bundled CPython、sidecar 与 Chromium。 — 避免把能编译 Tauri 外壳误判为可脱离开发环境运行的完整 Agent。
- [2026-09-08] 全文与语义索引是项目级可重建投影，分别放在 `projects/{id}/retrieval/lexical-v1` 与 `vector-v2`；语义索引仅收录自然语言文档，源码/配置由全文与代码工具处理。不得迁移旧索引，路径必须使用工作区相对路径并排除隐私/生成目录。 — 通用文本 embedding 不适合无结构地向量化整个代码仓库，且权威文件与派生索引必须分离。
- [2026-09-07] OpenCode Go 请求必须带 `x-opencode-session` 和自定义 User-Agent，否则返回 400 `MissingSessionID`。 — 官方要求按对话稳定会话 ID 做路由和缓存；LLM 工厂已对 `opencode` provider 与 `opencode.ai/zen/go` 端点自动注入。
- [2026-09-06] 空间即项目 (1 Space = 1 Project)；项目敏捷与工作区元数据统一收敛至全局 `app_data_dir/trilobite.db`，禁止向用户外部工程目录写入 `.inknote/projects.db` 等二进制持久化文件，以兼容源码安装自进化与 Git 回退。
- [2026-09-05] Codex 项目 Hook 必须使用 `.codex/config.toml` 与 `.codex/hooks.json`，JSON 包含顶层 `hooks`，首次加载或内容变化后还需在 `/hooks` 中信任。
- 新自主能力必须旁路接入，不阻塞现有 `/chat`。
- 文档和 UI 必须区分 implemented、experimental、planned，不得展示虚假自主状态。
- 路径与持久化状态不能依赖当前工作目录。
- 主动外部观察必须归属于明确问题、预算和停止条件。
- Git 只能回退代码，不能撤销消息、交易、删除等外部副作用。
- 迁移期保留 `inknote_agent` 包名及旧产品域；删除前必须先画清依赖并验证替代入口。
