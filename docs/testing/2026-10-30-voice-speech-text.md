# 语音朗读格式符号与表情噪声修复

日期：2026-10-30。状态：implemented / experimental；FIX，不新增功能或修改passes。

## 用户反馈与定位

用户反馈伙伴/机器人把生成文本的符号、表情读出来，听到一串“星星”。本轮没有该次实际原文/音频，不能确定当时具体是ASCII星号还是星形emoji。

源码确认实时链路public_text只取公开正文，不去Markdown；句子直接进入synthesize_stream。共享TTS入口也未做展示符号清理，普通伙伴表达/试听有同类缺口。提示词“不用Markdown”不足以保证模型不输出格式标记。

## 修复

新增voice/speech_text.py确定性spoken_text，按完整待朗读片段清理：

- 去加粗/强调/反引号/删除线标记、常见标题与列表标记，完整Markdown链接保留标签；去常见emoji、星形/装饰图标、连接符/变体/肤色/旗帜组合。
- 仅有装饰或标点的片段不发TTS；整个实时回答没有可朗读正文时沿用明确empty_reply错误，直接TTS空正文在发HTTP前返回empty_text。
- 保留普通正文、数字、小数、百分比/温度/单位、file_name、C++/C#。常见2*3转为2乘以3，2**3转2的3次方，3~5转3到5，避免粗暴删符号把算式/范围拼坏。
- 实时生成按句清理后才进入sentence事件/TTS队列；跨模型delta或句子边界的星号可直接去除，无需等整段LLM完成。按长度切句时不截断连续ASCII数字/算式/标识符；普通中文首句24、后续80阈值保留，超长ASCII仍受整个回答1200字符上限。
- 共享providers.synthesize_stream再作最后防线，覆盖WAV/PCM/试听/伙伴表达；service.narration返回的字幕、previous_scripts与送入合成的文字一致。原始主/B聊天消息和工具结果不被清理函数改写，不删除汉字“星号/星星”等真实正文。

它是轻量语音展示清理，并非完整Markdown/HTML/代码语义解析器；不承诺任意排版、代码符号或仅符号消息都能无损转成自然语言。该补丁不增加额外LLM调用或等待整段生成。

## 自动验证

236 passed，既有Starlette/httpx弃用警告1条：

```sh
rtk proxy .venv/bin/python -m pytest tests/test_voice_speech_text.py tests/test_voice_dialogue.py tests/test_voice_providers.py tests/test_voice_service.py tests/test_voice_commentary.py tests/test_voice_expression.py tests/test_voice_react.py tests/test_voice_tool_tasks.py tests/test_voice_read_tools.py tests/test_voice_context_queries.py tests/test_voice_app_tools.py -q
```

覆盖星号/星形emoji/复合表情/纯装饰/中文与数学单位、清理幂等；格式字符按多个delta到达仍在模型结束前出音；纯符号句不送合成；长度切句附近算式不被拆坏；6种语气的真实HTTP请求构造（MockTransport）只发送清理后正文；伙伴表达接口字幕与TTS同稿，直接纯装饰TTS不发HTTP。既有工具、插话、取消与服务回归通过。

本轮未调用真实云TTS或验证用户设备音频听感，测试通过不等于已复现那次实际音频。无前端/Host功能改动，不跑无关构建；机器人外观并行修改未动。

## 生效与短测

重启sidecar并重新开始语音。测试普通对话、含强调/星形表情的回答、数值/乘法/范围，以及伙伴任务完成播报；应只听到正文/必要数学表达，不逐个念装饰符号。字幕须与语音一致，原聊天文本保持原样。
