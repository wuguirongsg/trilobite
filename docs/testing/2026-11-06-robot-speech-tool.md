# 机器人精简循环主动讲解试验（0.4.42）

状态：experimental。代码/自动化已交付，真实机器人语音验收待用户试用。版本0.4.41 → 0.4.42。用户授权先接入主动发声与实际播完反馈，保持原精简工具和预算，验证短程连续页面演示。

## 已实现

- 机器人自身ReAct新增`speak_text(text, segment_id, tone)`，每段最多120字，不经过主Agent或B。普通问答仍使用原直接流式语音回答；原导航、异步只读查询、B桥和插话入口保持。
- 复用原流式TTS、PCM播放器、语气与字幕；同一段落ID只发声一次，重复调用等待/返回原结果，不能换文字。输出实际播放结束后通过`/voice/playback/ack`反馈，原token鉴权与window/session/request/turn revision全部核对；合成完成/无音频不冒充播完。
- 导航查询完成不等于页面已打开，讲解前确认Host receipt.completed。含语音的同批调用按序执行，未播完/失败时后续调用skipped；停止/插话/关闭使当前轮失效，晚到回执不复活声音或继续派生导航，已提交导航仍按原回执语义结算。
- 语音归属仍是独立机器人会话，未增加主页面view/settingsTab取消订阅，也未改机器人面板/手势组件。主Agent既有speak_text与自动旁白策略未改。
- 保持12次累计工具调用、12轮、90秒总期限及1200字输出上限。新讲解计入调用和文字额度；等待播放器使用原轮剩余90秒，防止播放器停滞后前端无限等待。演示到限只停下提示，不自动转B；普通查询额度耗尽的原B提议回归通过。

## 验证

- 后端相关回归：473 passed。机器人主动讲解10项包含真实语音路由→原ReAct→原应用工具/查询→TTS事件→播放ack的脚本模型三页演示，实际ack前下一页不执行；空最终回复不错误报告“没有生成回答”；段落幂等/更换内容拒绝；提前/跨窗口/跨会话/旧轮回执拒绝；插话/关闭清理；无音频/页面未确认不继续；原token与无活动请求不复活；12调用/12轮到限不派B。
- 前端相关回归：174 passed。新增5项验证PCM实际完成才ack原轮、重复sentence_end不重复ack、插话及晚到marker不回执、无音频/跳过不假报已播、回执失败不重播、播放器停滞受原总期限约束；原聊天/通知/采播/主Agent语音和机器人会话6项一起回归。
- TypeScript/UI生产构建、版本一致性与diff检查通过。原生debug包构建通过，`target/debug/bundle/macos/Trilobite.app/Contents/Info.plist`版本实读为0.4.42；仅既有Rust/Vite警告，未启动应用。

```sh
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice_*.py sidecar/tests/test_speech_tool.py sidecar/tests/test_app_control_contract.py sidecar/tests/test_max_tool_rounds.py sidecar/tests/test_research_agent_dsml.py sidecar/tests/test_companion_shared_react.py sidecar/tests/test_companion_execution_controls.py sidecar/tests/test_approval_rules.py sidecar/tests/test_deep_analysis_tool.py sidecar/tests/test_context_injection_once.py -q --tb=short
rtk proxy pnpm --config.verifyDepsBeforeRun=false --dir ui exec vitest run src/lib/voice src/lib/appActions.test.ts src/lib/appControl.test.ts src/components/agent/chatRunClient.test.ts src/components/companion/useCompanionVoiceSession.test.ts --silent
rtk proxy npm --prefix ui run build
rtk proxy ./node_modules/.bin/tauri build --debug --bundles app --config '{"build":{"beforeBuildCommand":""}}'
rtk proxy pnpm --config.verifyDepsBeforeRun=false version:check
```

## 原生试用

完全退出旧应用并打开`target/debug/bundle/macos/Trilobite.app`，核对0.4.42；这样Host、sidecar与机器人前端都加载本次版本。保持已启用并应用的语音配置，打开机器人语音会话，先试普通问候，再说：

> 请连续演示工作区、Gallery和项目三个页面，每页用speak_text讲一两句，讲完再进入下一页，不要逐页询问我。

核对每段与当前页一致、讲完才翻页、跨主窗口页面不中断独立机器人会话。插话询问“这个页面是干什么的”时应先停止原轮后续动作并响应；可再明确要求继续。再测试停止/关闭/重开不重放、没有音频时不继续。若模型过多查询到达12次或90秒，本轮会停止，不自动扩容或转B。

本轮没有播放真实声音、操作用户界面、重启应用或启停真实B目标。脚本模型/模拟播放器不证明真实模型遵循率、麦克风回声/打断听感、扬声器及实际停顿时长；`feat-robot-speech-tool.passes=false`。完整软件/PPT长篇、通用自动恢复/排队、全量主工具与新后台Agent均未实施。
