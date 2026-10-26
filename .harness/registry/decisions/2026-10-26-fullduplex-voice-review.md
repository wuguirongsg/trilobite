# 实时全双工语音架构审查

日期：2026-10-26 20:33（Asia/Shanghai）
分支：spike/fullduplex-voice；审查基线：ef6fc76。
状态：PROPOSED。事实核查已完成；推荐路线未获实施决定，未改运行代码或 features 状态。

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
