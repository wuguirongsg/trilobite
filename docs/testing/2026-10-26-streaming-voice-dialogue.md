# 流式三段式语音对谈：实现与短测

日期：2026-10-26；分支：spike/fullduplex-voice。
状态：experimental。用户授权的第二步代码已交付，原生真音频、真实模型时延和外放插话听感待短测，不把模拟测试计作原生验收。对应 `feat-voice-streaming-dialogue` 保持 false。

## 本轮范围

机器人窗口内持续 ASR → 无工具文本对话模型 → 分句 TTS → PCM 增量播放。复用既有语音设置、凭据和鉴权，以及设置回声自检的已有实测证据。

本次只保留当前语音会话内的多轮记录（最多20条、每条2000字符）；结束会话后清空。尚未连接 B 任务执行、完整历史检索、长期记忆或工程上下文。系统提示明确说明此范围，不声称读过项目或已执行任务。不向 B inbox 投递语音聊天。

## 已实施

- 同一 `/voice/asr` 增加 `continuous` 模式，旧一次性录音契约默认保持不变。连续模式使用豆包 `bigmodel_async`，开启分句和二遍结果，600ms判停；partial 可修订，只有 definite 分句进入回答。按 end_time 游标过滤重复 full 结果。
- 连续采集实际50ms/800样本分包，单会话不受原worklet30秒上限限制；ASR 一路识别锁由整段会话持有，不再每句连接/释放。停止、断线、配置/窗口归属变化释放；上游连接异常明确停止，暂不自动重连或重放。sidecar会话上限一小时。
- 新 `/voice/dialogue` 经原voice Bearer token鉴权；使用既有 `get_llm()` 和全局模型配置，关闭可关闭推理，最多512输出token，未绑定工具。LLM文本按标点/短语或80字符上限分段，不再经过完整B ReAct、结构化决策与独立表达重写。
- 模型生成和TTS用有界队列并行；`synthesize_stream`逐块校验/输出24kHz PCM16，原 `/tts` 仍收集为WAV供设置试听及旧旁白使用。
- 对话HTTP使用NDJSON：sentence → audio（多个块）→ sentence_end → done；响应及句子均有identity，服务端输出有界，取消会关闭模型和TTS流。HTTP响应头之前预留job，避免并发合成占用竞态。
- 前端增量解码网络分包，AudioContext共享采集时钟并播放PCM；节点按时间连续排队，约1秒预排背压，stop同步停止全部节点。打断还发 `/cancel` 并abort旧HTTP请求；新回合等待取消处理，迟到内容无法进入播放器。
- 播放状态传入 VoiceLoop/VAD；用户开口会取消当前前台回答（包括仍在生成、尚未出声的回答），继续采集。下一轮只记入完整播放的句子，未播放全文不作为已告知内容，部分播放标注被打断。
- 媒体Hook位于CompanionWindow层，缩放挂件不依赖工作台挂载；语音活跃时后台任务旁白不抢播，其他窗口检测capturing不抢占。禁用后台旁白本身不取消前台对谈。
- 新增connecting可见状态；启动取消、mic断开、窗口隐藏、config/owner变化清理资源，错误真实显示。控制台 `[voice] sentence.elapsed_ms` 为服务端首短句耗时，`first_audio.reply_ms` 为前端开始回答到收到首PCM耗时，不是端到端声学首音，也不是实测承诺。

## 自动化证据

- 后端语音六文件组合：121项通过（dialogue/providers/service/duplex/expression/commentary）。
- 前端语音/设置/会话定向最终组合：95项通过。
- 伙伴组件＋语音扩大回归：182项通过（随后补充两个测试和无接口变更修正，最终定向95项）。
- TypeScript与生产UI构建通过。
- `git diff --check`通过。

关键用例验证：首PCM早于LLM结束、TTS首块早于上游结束、奇数字节跨包拼接、UTF-8跨包、ASR同一连接多句及确定句去重、生成/TTS阻塞取消关闭、HTTP鉴权/合成互斥/任务释放、真实调度器已播句确认与停播清队列、过期结果不复活、会话内历史连续、Hook无工作台仍完整接线、启动期间停止及设备/归属变化清理、连续采集超过30秒。

旧旁白测试替身缺少现有 remember_lane_run 所需的 run_id，补齐替身字段后回归通过，未为此改变旁白来源规则。

## 官方协议依据

- ASR优化双向流、show_utterances、definite与end_window_size：
  https://docs.volcengine.com/docs/DoubaoVoice/bidirectional-streaming-automatic-speech-recognition-websocket?lang=zh
- 单向输入、流式音频输出的TTS V3：
  https://docs.volcengine.com/docs/DoubaoVoice/HTTPChunkedSSEUnidirectionalStreaming-V3?lang=zh

## 原生短测步骤

1. 完整退出并重启本分支应用/sidecar，确保Python加载新路由；只刷新前端无法加载后端改动。沿用已保存且应用的豆包语音配置、全局文本模型配置。
2. 切到桌面机器人，轻点开始，先显示“正在连接”，成功后“我在听”；说“你好，请简单介绍你现在能做什么”，应直接出声回答而不派发B任务。
3. 说“我叫小吴”，下一句问“我刚才说我叫什么”，核对本次会话多轮记录；询问工程资料时应明确尚未接入，不编造已读取。
4. 要求说三句话，在播放中说“等等，换个话题”，核对旧声音停止、开始听新话、旧音频不再返回；再在模型思考但没出声时插话。
5. 连续聊天超过30秒，再切换工作台/挂件；语音不中断，无需重新开麦。
6. 再次轻点结束；尝试结束后立刻重开、启动中再点停止、切换语音归属/隐藏窗口，核对资源释放、状态无假收听。
7. 观察10分钟连续会话及错误恢复：网络/服务断开应显示原因并停止，重新轻点可重试，不静默假在线。

已有回声自检不从零重做。但本次生产播放从 `new Audio(WAV)` 改为共享 `AudioContext` PCM增量调度，与原探针输出路径不同；必须在步骤4顺带核对当前设备外放不自触发、人声不被压制。耳机可作为声学对照。此回归针对新播放路径，不否定既有测量。

记录设备/外放音量、中文停顿、首音及停播实际体验。建议门槛：说完到首音P50≤1.2s/P95≤2s，开口到停播P95≤250ms；当前没有真实音频测量，不声称已达标。流式模型本身的首token、供应商服务权限及网络仍会影响延迟。


## 21:40 实机反馈后的误打断与首句优化

用户反馈：原生已基本达到准实时双工聊天，但轻微环境声就会停播，第一次回答等待仍偏长。此为用户实测证据，不等于所有延迟/长跑标准已满足；feature保持false。

### 本轮修复（implemented，听感待复测）

- 本地VAD开口仅作为候选；持续ASR返回有时间戳的有效文字后才触发取消，partial即可确认，无需等最终二遍结果。标点、旧时间戳、已消费分句和不在当前本地开口区间的结果不触发打断。ASR先于本地三帧确认的partial会暂存，避免漏掉单字“停”。
- 未经识别确认的环境噪声不会改变播报/思考状态。安静时自适应底噪增加0.001 RMS下限，防止长期静音后门限衰减到零，微小环境声被放大。
- 首个输出短句上限由80改24字符，首句允许更短的逗号边界，提示模型首句8–16字直接回答；后续仍80字符，避免全部碎片化。未用固定“收到”填充假首音。
- 单次回答的TTS短句复用同一个httpx.AsyncClient，结束/取消关闭，减少重复建连。没有发送额外预热或付费试探请求。
- 分段日志补齐：recognition_final.audio_tail_ms为音频时间轴上的识别收尾估计；sentence.model_first_token_ms为服务端模型首字；sentence.elapsed_ms为首短句就绪；first_audio.tts_ms为首块合成等待，reply_ms为前端本轮首PCM等待。只记录耗时，不记录语音正文/凭据，不能把这些值当作实际声学播放延迟。

### 验证

后端语音六文件122项通过；前端语音/Hook/设置定向91项通过（含新增噪声/标点/旧partial拒绝、有效单字插话、安静后门限、24字首片早于模型结束、TTS client复用与关闭）；TypeScript及生产构建通过。未重新采集用户环境或测量本次真实首音改善量。

### 复测

重启sidecar并加载最新前端，机器人说话时分别敲键盘、挪椅子和正常开口说“停一下”；前两者应继续播报，后者应在识别到有效词时打断。安静一段时间后重复，核对门限不再过敏。再比较第一次问候和后续回答的等待。

此方案以ASR确认换取较少误打断，真实插话反应受ASR首字延迟影响，不声称仍满足纯音量150ms的响应。它不能做用户身份识别，也不能保证屏蔽电视/旁人的可辨识讲话或ASR幻听。若首音仍明显偏慢，应根据分段耗时判断是模型首字、识别收尾还是TTS；本轮保留600ms判停和二遍识别，避免单纯缩短中文停顿造成抢话。

## 22:05 偶发漏答排查与诊断补齐

用户反馈有时说话后没有回答，要求区分网络超时与识别遗漏。读取本机开发实例 `~/.trilobite-dev/logs/`：21:47–21:50多次 `/voice/dialogue`、模型网关及豆包TTS请求返回HTTP 200，21:49:09有取消请求；该时段sidecar JSONL未见warning/error。HTTP 200仅证明请求/响应头成功，不能证明流完整或实际播放，也不能解释没有发出请求的那句话。不能据此确认漏答原因或排除网络问题。

确认缺口：主窗口安装了UI日志桥，但独立伙伴入口未安装，因此伙伴的 `[voice]` 控制台日志没有落盘；最终识别被本地VAD/时间戳拒绝也没有记录。

本轮 implemented：伙伴入口安装既有日志桥；采集记录连接、ready、VAD候选、文字确认、最终接受/拒绝原因、停止和错误，每5秒记录累计采样时长、ASR partial/final/accepted计数、AudioContext及WebSocket状态。回答按request_id记录开始、响应头、句子、首PCM、播放调度状态、流结束、播放队列结束、取消和错误；每10秒记录未结束请求的当前等待阶段。sidecar以相同request_id/run_id记录开始、句子/首字耗时、流完成、取消和安全的异常类型/VoiceError代码。生成与合成并行，后端last_event只表示最后输出事件，不武断认定错误发生在哪个worker。日志不保存正文、PCM或provider错误正文。

定位方式（重启应用/sidecar后复现，记下大致时刻）：

- UI：`~/.trilobite-dev/logs/ui/trilobite.jsonl`；后端：`~/.trilobite-dev/logs/sidecar/trilobite.jsonl`，正式实例默认使用 `~/.trilobite`，均随5MB轮转。
- `capture_health.audio_ms`不增长：采集/AudioContext线索；持续增长而partials/finals没有增长：ASR未产出识别线索，仍需结合实际开口时刻与socket状态判断。
- `recognition_dropped.reason`：已识别但被本地过滤；例如no_local_onset、after_local_end、before_local_onset、already_consumed。当前只加诊断，没有改变过滤策略。
- `recognition_final`之后应出现`reply_started`；`reply_pending`区分取消等待、HTTP请求、模型流、合成流或播放队列等待。stage为当前消费侧等待位置，不能单独证明供应商故障。
- `reply_error`对照后端同ID的`Voice reply failed`与异常类型判断TimeoutError等；HTTP200内流错误也会记录。
- `first_audio`表示已收到PCM；`playback_state`表示排入播放/节点结束并附AudioContext状态，`reply_completed`表示队列结束，均不是声学出声测量。`reply_cancelled`可检查是否被新插话取消。

自动化：前端voice及uiLogger组合83项、后端对谈9项、TypeScript及生产构建通过；新增验证识别拒绝原因/采样心跳/停止清理与日志不含私密正文、后端异常关联ID与provider正文不泄漏。实际漏答根因仍待带新日志的原生复现，feature保持false。

## 22:24 漏答根因已定位：结束时间严格比较

用户报告说5、6句话只答一次。新日志的实际会话为22:19:14–22:21:21（capture_id `ca48bf74-4639-4525-abd9-763e8cfad77d`）：32次partial、7条最终识别、accepted=1。六条拒绝均为 `after_local_end`：

| UI落盘时刻 | ASR结束ms | 本地VAD结束ms | 超出ms |
|---|---:|---:|---:|
| 22:19:18 | 2642 | 2550 | 92 |
| 22:19:34 | 18601 | 18550 | 51 |
| 22:20:07 | 51071 | 51000 | 71 |
| 22:20:20 | 65471 | 65450 | 21 |
| 22:20:34 | 78241 | 78200 | 41 |
| 22:21:09 | 113491 | 113400 | 91 |

整段AudioContext=running、WebSocket=OPEN、buffered_bytes=0，采样持续增长。唯一接受的结果触发回答 `3aae1b99-26bd-4b3a-8349-37e199f38b32`，流/播放队列完整结束。故这六条漏答已确认发生在前端识别结果过滤，未进入模型请求，不是这些请求等待网络超时。唯一回答的模型首字2000ms、前端首PCM3240ms，是另一项已有时延问题。

FIX（implemented，原生复测待确认）：本地50ms帧能量边界与ASR时间估计不能逐毫秒相等；仅在结束边界匹配加入200ms有界容差。它不增加实际等待，不改变VAD阈值/600ms判停、ASR有效文字确认、旧结果/重复游标过滤。没有去掉整个上界，明显不属于当前候选区间的文字仍丢弃。

测试先复现旧代码7条只接受1条，再验证修复后7条均且仅接受一次；覆盖六个实测偏差、延迟到达、重复final、200ms边界接受、201ms拒绝、无开口/标点/新开口后旧结果拒绝。前端voice及uiLogger组合85项、TypeScript及生产构建通过。尚未由自动化替代真麦克风验收，feature保持false。
