# 机器人几步后停滞：播放完成回执链路核查

状态：VERIFY，2026-11-07。用户询问截图中逐页讲解几步后卡住的原因。本次仅只读日志、源码和隔离条件模拟；未改运行代码、模型/TTS配置、版本、真实任务或UI，未启停用户应用。当前源码版本0.4.52，前台取消整轮预算的0.4.50代码仍在，feature保持false。

## 实际日志

来源：debug根 logs/ui/trilobite.jsonl、logs/sidecar/trilobite.jsonl、memory/events-v1/voice-turns.jsonl。下列时间均北京时间2026-11-07。

1. `a736a765-f155-481a-bfc0-e4e66c6f19d4`：22:29:15开始；前两次主动语音正常ack。segment5在22:29:58.897收到sentence_end（playback_id=335d5b197de34d899508ad0442566c2f、has_audio=true），同一时刻播放器变为playing=false，但之后一直没有speech_ack；22:30:15/45仍speech_playback。22:31:08用户后续讲话打断，约113秒后才取消。不是整轮90秒到期或5次工具限额。
2. `e2f04c0c-406d-4376-b662-d47b5029df19`：22:31:09开始；仅get_app_state/open_view两条记录。普通回答音频22:31:30停播，22:32:10仍tts_stream，22:32:11被用户继续讲话取消；后端取消时last_event=sentence_end。不能把工具少解释为模型已正常结束整轮。
3. 截图展开的 `fcc1d952-1e2b-4719-af5f-b4796a8a8ccc`：22:32:15前端开始；gallery段22:32:30、projects段22:32:47已ack，随后各导航约166/162ms返回completed。第三段Git讲解22:32:50后端开始、22:33:03前端playing=false；其后前端没有segment3的sentence_end/speech_ack，22:33:45仍tts_stream，22:33:51关闭语音才取消。后端取消时last_event=sentence_end，说明最新段结束事件已走到encoded_reply，现有日志不能区分它在路由队列、HTTP/WebKit交付或事件消费中的确切停滞位置。

5条工具记录只表示get_app_state、两次speak_text和两次open_view已经返回。第三次speak_text在等待播放确认时尚未返回，所以不在这5条轨迹内。无对应工具预算耗尽或模型请求超时错误；插话/关闭发生在此前静默之后，不能把插话当作最初停滞原因。

## 源码与隔离条件模拟

机器人speak_text等待真实PCM播放ack才继续，因此确认缺失会阻塞后续ReAct工具。PcmPlayer.markSentence登记tail时刻；onended用marker.end <= AudioContext.currentTime + 0.002判定。若最后一个onended执行时，时钟比tail差值大于2ms，marker未完成，而nodes已空；之后没有新onended，时钟前进也不会重新检查marker。

使用当前仓库PcmPlayer通过esbuild编译到/tmp，伪AudioContext两包排到tail=0.21，在最后onended时设currentTime=0.207333333333。结果playing=false且acknowledgements=0；再把时钟改为1仍为0。这验证了给定时序条件下存在漏回调路径，不证明真实WebKit该轮实际采用了这一时序。未将其宣称为所有现象的唯一根因。

## 修复定位与验收入口

- 播放完成应依据已结束的实际节点/本段播放边界，不能只依赖当前时钟一次比较；仍不能用无声、空队列或任意等待时间冒充完整播放。
- 补充后端sentence_end生成/路由输出、前端读到/消费、PCM标记注册/节点结束/ack的有界元数据，复现多段真实HTTP/WKWebView连续播放，区分结束事件传输与播放器标记问题。
- 验证多段/切页/插话/关闭/晚到回执，不能通过自动确认、盲目重播或继续放宽预算掩盖故障。

本轮未实施以上修复，未重跑与诊断无关的全量测试。既有Cargo.lock工作区版本同步改动保留。
