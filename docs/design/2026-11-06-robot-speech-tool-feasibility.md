# 机器人主动语音讲解工具可行性

状态：experimental，用户确认的短程试接已实施，原生效果待验。保持12次调用/12轮/90秒/1200字及原精简工具范围。证据见 `docs/testing/2026-11-06-robot-speech-tool.md`。

## 改造前事实

- `voice/react.py`绑定精简工具并串行调用已有VoiceReadTools；已有get_app_state/open_view/open_settings_tab等应用感知与导航。
- 自然语言回答经SpeechFragment进入原TTS/PCM播放通道；模型返回无工具调用的回答后该ReAct回合结束。语音工具的参数则不会被作为正文朗读。
- `_MAX_TOOL_CALLS=12`为单轮累计工具调用上限，同时`_MAX_ROUNDS=12`；`voice/dialogue.py`还存在单轮90秒期限及1200字符输出上限。新增发声调用会占工具额度。
- 主Agent版speak_text绑定主用户ChatRun身份，排除companion；主窗口播放器还避让realtimeActive。不能只把该工具对象添加到机器人工具列表或移除身份检查。
- 机器人自己的VoiceDialogue/PcmPlayer已有播放完成、排空及插话取消能力，但当前未将每段主动发声的实际播放结果回送给语音工具循环。

## 本次实现

保留精简工具与机器人自身当前ReAct。新增机器人适配的speak_text，按语音session/turn revision/段落ID校验、去重，复用机器人自己的TTS/PCM输出并将实际播放完成/打断回执返回工具。不得把合成完成当作播完，也不得借主Agent身份发声或另开执行Agent。

VoiceSpeech只在当前dialogue存活，复用VoiceService运行清理；输出进入原有TTS队列。NDJSON的sentence/sentence_end附playback_id，PcmPlayer标记实际播完后调用受原语音token保护的`/voice/playback/ack`，同时核对window/session/request/turn revision。合成结束并有音频只是允许接收回执，不自行完成工具。稳定segment_id重试共享原结果；中断/断流/关闭清掉在途等待，重启不重放。

同批导航通过现有查询句柄等到实际completed后才讲解；语音未确认播完，剩余调用记录为skipped并收束本轮。12次调用/12轮不重置，显式讲解计入1200字，等待播放沿用本轮90秒剩余时间。演示到限仅提示停下/可询问下一部分，不形成B转交提议；普通查询的原B提议不变。

顺序为感知/打开页面 → 核对completed → speak_text → 实际播完 → 下一页。补提示：用户明确要求整体演示时在授权范围内连贯完成，不逐页询问；被打断先响应用户，未播完不继续派生页面操作。保留现有输入、输出归属与取消边界，普通主窗口页面导航不应关闭独立机器人语音会话。

先以约三页的短演示验证接线、播完再翻页、重复事件与插话取消。用户此前主Agent截图显示20次工具调用、其中8次speak_text，完整复制该演示会超出现有12次预算；90秒也可能不足。若目标扩展到完整软件或PPT长篇，应单独确认演示任务预算/期限/接续策略，不能通过偷偷重置计数或自动重开对话规避上限。普通语音快答保持原路径。尚无机器人原生主动讲解验收或延迟实测，不承诺低于主Agent间隔。
