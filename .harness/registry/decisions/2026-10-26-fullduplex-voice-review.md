# 实时全双工语音架构审查

日期：2026-10-26 20:33（Asia/Shanghai）
分支：spike/fullduplex-voice；审查基线：ef6fc76。
状态：PROPOSED；2026-10-26 20:48 根据用户偏好重新评估，当前建议优先验证级联流式 ASR＋文本 LLM＋TTS，替代下文首次审查的端到端优先建议。未授权实施，未改运行代码或 features 状态。

## 用户目标

1. 持续、自然的实时语音对话，播放过程中仍能听用户插话。
2. 语音机器人可委托现有伙伴 B 执行任务，任务运行期间仍可继续交谈。
3. 随时查询可信任务状态与进展。

## 结论

当前分支实现的是常驻麦克风、逐句识别、B 消息投递与任务旁白的组合，还不是完整实时语音会话。核心问题同时包括串行关键路径和未接通的运行链路。不能据此判定 Tauri、React、Python、LangChain 或豆包整体选型错误，也不能把 ASR/TTS 分离方案一概判为不能支持全双工。

推荐保留桌面层、现有 B/A 工作流和可信任务账本，新增独立实时语音会话层。优先验证端到端实时语音服务，任务通过异步工具桥交给 B；不让每一句闲聊都跑完整 B 工作流。

## 当前路径（implemented / experimental）

麦克风 → AudioWorklet → RMS 能量门判句尾 → 每句话建立 ASR WebSocket → 最终转写 → submitCompanionUserMessage → B inbox → B ReAct → B 结构化决策 → 工作台轮询运行事件 → narration → 可选独立口语表达 LLM → 全段 TTS → WAV/base64 → Audio 播放。

- `ui/src/lib/voice/loop.ts:88`：每句话新建 `/voice/asr`；到 ready 前缓存音频。
- `sidecar/tlb_agent/voice/providers.py:25`：ASR 使用 `sauc/bigmodel_nostream`；当前路由只向前端交付最终 transcript。上行流式上传不等于完整对话流式。
- `sidecar/tlb_agent/voice/routes.py`：收到 finish、上游最终包后才返回 transcript；一路 ASR 全局锁直到清理结束才释放。
- `ui/src/lib/voice/pcmCapture.worklet.js:26`：3200 个 16kHz 样本才 flush，实际采集分包 200ms；前端再切成 50ms 不会消除已有采集等待。
- `ui/src/lib/voice/vad.ts:40`：12×50ms 的约 600ms 静音判停，再叠加分包、ASR 收尾、网络与后续工作。
- `sidecar/tlb_agent/core/companion_b.py:173`：同一 conversation 一个 drain worker，消息串行处理；通常先 observe_chat ReAct，随后 `decide` 再做结构化模型调用（480 行起，120 秒是超时上限，不是实测时延）。
- `ui/src/components/companion/CompanionRunTrace.tsx:13`：1500ms 轮询可再引入 0–1.5s 的事件发现等待；不是每次固定增加 1.5s。
- `sidecar/tlb_agent/voice/service.py:202`：done 分支可能再调用 generate_expression，然后等待完整 TTS。
- `sidecar/tlb_agent/voice/providers.py:156–174`：上游虽然流式返回，应用将所有 PCM 汇集完再包 WAV。
- `ui/src/lib/voice/controller.ts:234`：实际 narration 路径等完整 JSON/base64 后播放。

没有本轮真实音频时延测量，不能把以上配置值相加宣称某个真实首音时延。

## 已确认的实现缺口

### 1. 播放状态没有接到打断链路

`VoiceLoop.playing` 初始 false，只有 `setPlaying()` 能更新；检索其生产调用没有调用方。`beginUtterance` 仅在 playing=true 时回调 interrupting=true，而 Hook 仅在 interrupting=true 时调用 interruptVoicePlayback。当前语音回路不能依靠这条链在开口时停播；播放期自适应基线也没有生效。

这是一处直接接线缺口，与更换模型无关。修复后仍须验证播放回声不会触发打断，以及真实人声在播放期间不会被声学处理压掉。

### 2. 挂件模式没有回答播报触发器

`CompanionWindow.tsx:101` compact 分支不渲染 CompanionWorkspace。实际 narrationCues → narrateRun 位于 `CompanionWorkspace.tsx:280`。窗口级 useCompanionVoiceSession 虽轮询语音目标的 B run，却只更新 task 状态，没有触发播报。

expanded 模式的工作台使用自己的 selected conversation；语音 Hook 独立 resolveVoiceConversation，两者也没有共享可信目标绑定。不能保证工作台播的是刚才语音投递的会话。

### 3. 分段播报器尚未用于生产播放

`speaker.ts` 的 speak/splitForSpeech 只在对应测试中使用；实际 controller 仍走旧 narration 整段响应播放。分段器测试通过不能证明线上首音已改善。

### 4. 会话状态缺少单一运行事实源

语音 Hook 自有 idle/listening/thinking/speaking/task；controller 另有 generating/playing 等状态。Hook 未订阅播放状态，也忽略 VoiceLoop.onState；reply_start 没有实际播放事件驱动。标签不能用作已经收听、已经播报或全双工成立的证据。

### 5. 停播不等于完整轮次打断

interruptVoicePlayback 清队列、停 Audio 并推进本地 epoch，但不直接 abort 当前 job 或调用后端 cancel。它也不记录用户实际听到哪里，更没有为对话上下文同步未播放内容。应分别管理停止音频、取消过期语音生成、保留/撤销后台任务、修订任务意图，不能将用户插话自动视为取消 B/A 任务。

## 架构建议（planned，未实施）

用户音频 ↔ 独立实时语音会话（持续输入、流式输出、插话、轻量会话上下文）

实时语音会话 → Host/sidecar 类型化工具桥 → 现有 B → 现有 A/工具

现有 B/A 的可信账本/事件 → 工具桥 → 语音会话的状态查询与有选择的结果通知。

工具桥建议语义：

- submit_task：接受指令后迅速返回 task_id 和 accepted/queued，不等待任务执行完。
- get_task_status / list_tasks：读取可信任务及公开进展，带作用域、时间、版本；不调用慢模型猜进度。
- revise_task / cancel_task：对当前任务修订或停止，复用现有版本门和实际取消能力。
- 任务结果通知按会话/任务绑定、去重、有界排队；用户说话期间不抢播；过期回复不得穿插进新回合。

以上是新增适配契约，不声称现有同名接口已存在。现有 companion_task_status 等能力优先复用，语音层无须重新实现任务系统。全局任务查询范围需在可信桥明确，不得因语音入口扩大权限。

媒体会话应独立于工作台组件挂载。持续采集与播放可并发；用户轮次、回答代次、任务身份分别管理。持久任务跨语音断线继续存在，重连不重复派单。复用现有鉴权、凭据和外部副作用授权边界。

## 路线比较

A. 首选验证端到端实时语音 + 工具桥：减少 ASR→文本 LLM→表达 LLM→TTS 的串行装配；仍须实测中文、工具决策、工具等待时继续对话、外放 AEC、Tauri 兼容、费用与接入可用性。

B. 保留独立 ASR/文本 LLM/TTS：可实现全双工，但必须做持续识别、低延迟文本生成、真正流式 TTS/播放及统一打断调度；每句不再必经完整 B ReAct。仅调整 VAD 或增加一个 WebSocket 不足以解决。

不建议继续以任务旁白 controller 作为实时对话主循环，也不建议为本需求重写 B/A。

## 官方能力核对（2026-10-26）

- 豆包官方全双工端到端页面给出持续音频、流式音频输出、response.cancel 与 Function Calling/工具结果回传；与本分支的独立 ASR/TTS 接口不同。当前已用豆包，可优先验证这个产品，不能推断现有 Key/套餐自动具备权限。
  https://docs.volcengine.com/docs/DoubaoVoice/endtoend-realtime-voice-full-duplex-version?lang=en
  页面直接抓取仅返回 JS 壳，本轮通过官方域搜索索引取得文档正文；参数和权限在实施前应再次核对。
- OpenAI Realtime 官方文档说明语音会话、function calling、流式输出与打断；WebRTC 管理输出缓冲，WebSocket 客户端需要停播并同步截断。可作为对照验证方案，不能据文档保证 Tauri WebView 的媒体兼容性或实际延迟。
  https://developers.openai.com/api/docs/guides/realtime-conversations
  https://developers.openai.com/api/docs/guides/realtime-webrtc

供应商协议不同，不能把 OpenAI 的截断事件直接用于豆包。端到端服务也不自动保证设备 AEC 或用户实际听到的内容同步正确。

## 最小验证次序（建议，未实施）

1. 在真实 Tauri 环境只验证语音，不接 B：持续对谈、外放时插话、正确停播、恢复、10 分钟稳定性；耳机作为声学对照。
2. 加只读任务状态工具，验证 FC 与可信状态来源。
3. 加异步委托 B：接受立刻返回 task_id，B 运行期间继续闲聊、问进度、修订、停止。
4. 加结果主动回传，验证不抢话、同会话绑定、旧结果不串回合和重连不重复派单。

建议验收目标（待确认，非供应商承诺）：说完到首音 P50≤800ms/P95≤1.5s；开口到停播 P95≤250ms；记录起音、判停、ASR final、模型首输出、首音频、实际播放和打断时间。分别记录耳机/外放、网络条件和失败率。

## 本轮验证与限制

运行现有前端定向用例：loop、vad、speaker、controller、voiceSession、companionNarration，共 6 文件 56 项通过。

这些用例主要是纯函数/模拟依赖验证。loop 测试只覆盖切帧和 RMS；没有覆盖真实 VoiceLoop 与 controller/Hook/compact 挂载链路。未使用麦克风，未调用付费模型，未做云端真音频或原生全双工验收。功能 passes 保持原值。


## 20:48 补充评估：优先保留级联路线

用户偏好：如果独立 ASR＋文本模型＋TTS 可走通，优先采用；必须复用用户历史聊天、长期记忆和工程上下文，并能委托 B、查询进度。

### 修订后的建议

优先验证级联流式路线。此前把端到端接口作为首选推荐过早；已确认的代码问题不能证明级联路线不可行。LiveKit 的官方 AgentSession 和轮次管理文档明确支持 STT–LLM–TTS、VAD、打断及工具编排，证明这是一条有工程实现参考的路线，并不保证本项目无需集成验证即可达到同等效果。

https://docs.livekit.io/reference/python/livekit/agents/voice/
https://docs.livekit.io/agents/logic/turns/

### 能达到什么

可达到持续收听、边合成边播放、说话插入时快速让出声音、B 后台执行且前台继续交谈、基于历史与项目上下文问答。按这个产品定义，全双工不依赖端到端语音模型。

若进一步要求双方长时间同时讲话仍完整理解重叠内容、连续利用语调/情绪/嗯啊等细节作出自然反馈，纯文本中间层会丢失部分声学信息，需要额外声学特征和更复杂的轮次判断，难度明显上升。这应与首期可打断语音助手分开验收。

### 必要改动

1. 媒体层持续采集，缩短实际分包；本地播放停止优先执行，不等待 ASR 最终结果或云端取消确认。现有自适应 RMS 门只作基线，评估语音 VAD 与真实设备 AEC，不能用提高门限代替回声消除。
2. ASR 边输入边识别，支持结果修订/最终句边界；避免每句重新连接的冷启动及旧句收尾占锁导致下一句 busy。若上游必须短会话，至少设计预热/交接，不承诺任意服务支持无限长连接。
3. 语音文本模型经现有 get_llm() 获取，复用可信上下文装配与权限；轻量有界摘要、最近对话与按需历史检索。测实际首 token 和首个可朗读短句，不能只看 token 吞吐。常规语音回答不经过完整 B ReAct＋结构化决策＋独立表达重写；复杂工作异步交 B，返回 task_id。
4. 文本生成到首个可朗读短句即启动 TTS，后端音频块透传，客户端增量播放；不等整段 LLM 文本、整段 TTS WAV 或完整 base64 JSON。当前单向流式 TTS 可先验证短句输出块透传；双向流式 TTS 是候选优化，不作为能做全双工的必要条件，具体协议/资源/音色需实施前核对。
5. 统一语音 session/turn/response 代次、队列、播放游标、取消传播和错误恢复，媒体会话不依赖工作台挂载。过期音频立即丢弃；生成文本与已播放文本分开记录，被打断时不能把未听到的全文作为已告知事实；后台任务只有用户明确停止/修订时才相应处理。
6. 将 B 的事件通知与用户对话调度合并，复用可信账本/作用域和任务版本，不用轮询慢路径驱动每句首音，不引入新的一套历史或任务系统。

### 难度与取舍

基础 ASR/TTS 调用不是主要难点；主要风险是外放双讲时的 AEC/VAD、中文停顿与句尾判定、全链路取消及实际模型首句延迟。持续说话时可用 partial 提前检索/推理但应支持撤销，不能基于可修订 partial 提交有副作用的任务。首期不必引入推测生成。

不预设必须引入 LiveKit 服务端或其他新基础设施；框架是实现参考或可验证候选，不是本次架构评估已决定的新依赖。现有本地 sidecar WebSocket 也可承载 PCM/控制事件；更换传输不自动解决 AEC。

### 实施前验证顺序

A. 原生媒体闭环：不接模型，播放期间持续采集、说话停播；耳机/外放分别测，确认真实用户语音未被压制，也没有播放自触发。
B. 真 ASR＋轻量文本模型＋流式 TTS：不接 B，完成连续对谈、中文停顿、短句插话、旧音频不复活、长时间运行；记录分段时延。
C. 接入同源上下文：验证继续昨天项目、引用历史决定、项目切换和上下文更新；快问题使用常驻摘要，慢检索明确等待，不伪造已查资料。
D. 异步委托 B＋状态查询＋结果回传：B 运行中继续聊天/问进度/修订/停止，断线重连不重复派单。

首轮把结束说话到首音 P50≤1.2s/P95≤2s、开口到停播 P95≤250ms 作为建议实验门槛，非实测或服务承诺；如果未达到，按采集/判停/识别收尾/首短句/首音频/播放分别归因。此前较激进的 800ms/1.5s 可保留为后续优化目标。检索重任务单独统计，不能以无依据的立即回答充当达标。

本轮补充为文档与官方能力核对，未新增或重跑测试，未做真音频实验。上一轮 56 项通过的范围不扩大。


## 20:54 历史证据核对：复用既有回声自检

用户指出设置中的原生媒体验证此前已做。逐项查看提交正文和现有代码后确认：此前评估遗漏了已有实测记录，不应把声学可行性再次列为从零开始的阻塞步骤。

- f8bd92a5（12:38）：新增 AEC 探针，当时仅纯逻辑、未接 UI。
- c4f0efcb（12:52）：设置页接入真实 getUserMedia＋AnalyserNode＋new Audio；先合成后测量，避免合成等待被误算为播放期静音；提交明确会话循环尚未接入。
- f9db4bcf（13:01）：记录实测播放能量约底噪0.3倍，因无法据此区分 AEC 与整段压制，补齐底噪/播放静默/播放说话三段检测和 muted 状态。
- b6bfaa10（13:16）：提交记录回声约底噪0.2–1.7倍、人声约2.2–4.1倍，说明已有真实播放期间的人声测量，并据此实现自适应 VAD。
- 当前 SettingsVoiceTab.tsx:127–148 仍有回声自检按钮、播放期间开口指引和结果比值展示；echoProbeRuntime.ts 使用与现有 controller 相同的 new Audio 输出路径及同样的麦克风处理请求。

修订验证次序：将“并行采播/回声/人声穿透探针”作为已有前置证据复用，下一步直接打通 VoiceLoop 播放状态→开口检测→停播/清队列的真实集成链路，再验证 ASR＋文本 LLM＋流式 TTS。若之后改变音频输出方式或设备，仅做相应声学回归。

范围：上述证据支持已做声学前置实测，不证明已经完成真实 VoiceLoop 的语义打断、停止音频时延、连续对谈、ASR识别质量或跨设备验收。设置中的 EchoReport 仅 React 状态，未见持久化完整报告，不能从 Git 恢复当时每次自检结果。本轮没有重新采音或重跑测试。
