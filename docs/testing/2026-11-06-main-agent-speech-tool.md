# 主Agent语音工具试验（0.4.41）

状态：experimental。用户授权尝试给主Agent主动发声能力，以验证连续操作与讲解；不恢复已回退的机器人全量ReAct方案。版本0.4.40 → 0.4.41。

## 实现

- 主用户ChatRun按请求获得`speak_text(text, segment_id, tone)`；沿用原tool allowlist。B/A、companion来源与浏览器专用受限请求不增加此工具。
- 复用Host应用动作与持久幂等回执，增加`voice.speak_text`。运行/会话身份由服务端绑定，相同运行/段落ID不能换内容。丢失提交响应只查原回执，不重新发声。
- 模型直接提供短口语，每段最多120字；复用既有TTS、语气、播放器、字幕和输出配置，不额外调用旁白表达模型。`accepted`、TTS合成成功均不表示播完；只有播放器`ended`且回执`playback_completed=true`才成功。
- 含语音的工具批按顺序执行；语音失败/打断后本批剩余工具如实返回skipped，不在同批继续翻页。是否解释/重新尝试/继续仍由模型和用户对话决定，不新增任务调度Agent。
- 停止运行立即封住晚到语音事件，静音、切换会话/页面、窗口隐藏、所有权变化、过期和播放失败不返回完成。正在实时对话/采音时不抢占。重复事件共享进行中的结果或返回既有结果；UI重载不播放遗留语音请求。同运行显式发声后抑制自动旁白，避免结束摘要重复抢播。
- 机器人精简语音循环、12次限制、视觉/手势组件均无改动。

## 自动化证据

主ReAct集成用脚本模型驱动真实`run_chat`：打开工作区 → 等待语音结束 → 打开Gallery；语音未播完/失败时后续页面不执行，包括待授权调用。Host与播放器测试分别验证幂等、ack与真实浏览器播放结束事件的协议。

- UI语音/应用动作/主运行回归：163 passed；包括播放器结束前不返回、重复事件不重播、晚到TTS/取消事件不播放、打断/页面切换/静音/过期/采音占用及旧自动旁白回归。
- 后端最新工具/主循环/授权回归：56 passed；其中语音工具9项。完整相关回归463 passed，覆盖机器人原语音、伙伴共享主循环/执行控制、授权、深度分析和上下文注入。
- Rust应用动作测试：11 passed。
- TypeScript与UI生产构建、版本一致性、diff whitespace检查通过。原生debug应用包构建通过：`target/debug/bundle/macos/Trilobite.app`；未启动应用。构建仅有既有Rust/Vite警告。

命令：

```sh
rtk proxy pnpm --config.verifyDepsBeforeRun=false --dir ui exec vitest run src/lib/voice src/lib/appActions.test.ts src/lib/appControl.test.ts src/components/agent/chatRunClient.test.ts --silent
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_speech_tool.py sidecar/tests/test_voice_*.py sidecar/tests/test_app_control_contract.py sidecar/tests/test_max_tool_rounds.py sidecar/tests/test_research_agent_dsml.py sidecar/tests/test_companion_shared_react.py sidecar/tests/test_companion_execution_controls.py sidecar/tests/test_approval_rules.py sidecar/tests/test_deep_analysis_tool.py sidecar/tests/test_context_injection_once.py -q --tb=short
rtk cargo test -p tlb-tauri --lib app_control::tests --offline
rtk proxy npm --prefix ui run build
rtk proxy ./node_modules/.bin/tauri build --debug --bundles app --config '{"build":{"beforeBuildCommand":""}}'
rtk proxy pnpm --config.verifyDepsBeforeRun=false version:check
```

## 原生验收待做

完全退出旧应用，打开`target/debug/bundle/macos/Trilobite.app`，核对0.4.41。语音设置启用并应用输出配置；结束正在占用输出的机器人实时对话，主窗口取消静音。主Agent新对话输入：

> 请使用speak_text，按工作区、Gallery、项目、Git、设置的顺序演示并讲解。每页打开并核对后讲一两句，讲完再切下一页，整个过程连续完成，不要每页询问我。

核对：主Agent是否实际调用工具、页面与讲解对应、整段播完再翻页、未重复自动旁白；中途停止运行/静音/手动切页时声音停止且不接着翻页；没有语音配置时失败如实可见；完全退出再开不重放旧讲解。

上述自动化不证明真实模型会稳定选择合适段落、实际扬声器音量/听感、TTS网络延迟或长篇演示流畅度。本轮未操纵用户界面、播放真实音频、重启应用或启停真实B目标。`feat-main-agent-speech-tool.passes=false`，等待用户原生测试。

## 用户实测增量（2026-11-06 20:55）

用户反馈0.4.41整体无大问题，连续界面讲解基本达到预期；切页后至开始讲话有稍长停顿，但仍可接受。用户截图显示speak_text×8、open_view×6。这是用户提供的原生基础演示反馈，不是本Agent操作或时延测量；取消/静音/重载等全部条件尚未获得实机证据，passes仍false。

关于未听见原旁白：源码确认功能保留，首次进入主动讲解后将runId加入explicitSpeechRuns，narrateRun对该运行的后续自动进度/结束等播报直接返回。范围为当前运行，包括两段讲解之间的空隙；新运行不继承此标记，继续按原旁白开关运行。这是为避免两路语音抢播和重复总结，不是全局关闭旁白。本次仅核查/记录，未改运行逻辑或版本。
