# 机器人半句停播：读流与播放解耦（0.4.43）

状态：implemented修复；用户真实模型/麦克风复测待验。版本0.4.42 → 0.4.43。仅改语音前端读流和诊断日志，不改模型、导航/语音工具协议、12次调用/12轮/90秒/1200字限制或后台B。

## 实际日志

来源是debug数据根`~/.trilobite-dev/logs/{ui,sidecar}/trilobite.jsonl`与指定轮次的`memory/events-v1/voice-turns.jsonl`，不是默认release数据根。

- 21:28:41的用户“继续啊”对应`935f6759-2959-4cad-b563-d50057c46378`；5.476秒后开始播放，21:28:50声音队列归空，麦克风/AudioContext仍running。
- 之后10秒、20秒日志一直停在tts_stream；sidecar已产生sentence_end，未见playback/ack。直到21:29:09用户结束/打断，旧请求才取消。此前另外两轮也在停播几十秒之后，才由用户“继续”取消。
- 因此最初卡住不是这几次后续插话触发，也没有“12次额度耗尽”的证据。已有完整文字不等于音频播放完成。

## 隔离原生复现

使用独立WKWebView、真实仓库VoiceDialogue/PcmPlayer与真实本机HTTP语音路由，模型替换为单次speak_text，TTS替换为8个静音PCM包（每包48000字节，24000Hz单声道16bit，共8秒）。只操作自建测试窗口来启动AudioContext，不访问真实麦克风/模型/用户任务。

原始HTTP客户端读到8包+sentence_end，并可正常ack；旧前端在相同服务中仅调度前3包，约3.1秒后无声，10秒仍tts_stream、无ack。这与用户日志形态一致。只测试PcmPlayer或内存ReadableStream不能暴露该HTTP交互问题。

持续读取网络、独立顺序播放后，仓库正式修复代码在WKWebView读完8包，约8.071秒后输出speech_ack/playback_completed=true、reply_completed和FINISHED。另一次在约2秒插话：PCM立即停止，旧流结束，没有完成ack或旧声音复活。

结论限定为：WebKit真实HTTP路径中，原先“消费事件时等待PCM背压，同时暂停网络read”的耦合触发了停滞；不声称已确定WebKit内部实现缺陷或所有环境都会复现。新增工具等待播完使HTTP连接保持打开，暴露了旧读流方式的缺口。

## 修复与验证

- 在dialogueEvents持续读取原始HTTP分包，解析/播放仍按原顺序消费；原始预读队列最多8MiB，超出直接失败并取消，不无限积压。原单条JSON残片限制保留。
- 中断时立即取消reader，唤醒等待、丢弃预读数据并释放锁；网络失败如实传播。PCM实际播完后才ack的门槛不变，不用合成完成/超时伪造播放完成。
- 增加sentence_end与speech_ack日志，区分网络等待、audio_playback和实际播放完成等待，不记录音频正文或凭据。
- 前端相关178 passed（新4项：消费者暂停仍读流、无EOF取消、积压上限、暂停期间网络失败）；后端语音工具10 passed。既有插话测试同时验证更早关闭底层流、无旧音频/旧回执复活。
- TypeScript/UI构建、版本/diff与最终原生debug包均通过；仅既有Rust/Vite警告。包Info.plist实读0.4.43，二进制内包含最终UI构建的`assets/companion-DPX0GyPe.js`及全部companion页面JS依赖键，避免交付旧前端资源。

```sh
rtk proxy pnpm --config.verifyDepsBeforeRun=false --dir ui exec vitest run src/lib/voice src/lib/appActions.test.ts src/lib/appControl.test.ts src/components/agent/chatRunClient.test.ts src/components/companion/useCompanionVoiceSession.test.ts --silent
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice_speech_tool.py -q --tb=short
rtk proxy npm --prefix ui run build
rtk proxy ./node_modules/.bin/tauri build --debug --bundles app --config '{"build":{"beforeBuildCommand":""}}'
```

独立探针服务已停止；用户Trilobite没有被重启、录音或重放原任务。原生静音协议通过不等于真实TTS音色、模型连续讲解和麦克风回声全部验收；feat-robot-speech-tool仍false。需完整加载0.4.43后重试工作区/Gallery/项目三页演示和插话。
