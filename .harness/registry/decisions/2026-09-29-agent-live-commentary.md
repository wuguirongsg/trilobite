# ADR：任务循环期间的模型旁白

- 日期：2026-09-29
- 阶段：BUILD → VERIFY
- 状态：Accepted；用户已授权实施，代码与自动验证完成（experimental），真实模型/音频验收待用户执行。

用户希望模型在执行循环与工具调用之间说出任务相关的自然短独白。既有固定 start + done 摘要没有满足这一体验；豆包云端与下一阶段 SenseVoice/Kokoro 选型不变。

已复用当前工具选择流的 `agent_narration` 可见文本，实现按轮分类的 `commentary` 事件、短旁白提示和异步有界 TTS 调度。不直接播报 `model_reasoning`，也不把无工具的最终全文归入过程旁白。普通路径不再触发固定开场，不每句额外调用摘要模型。过程合成请求间隔 8 秒、候选时效 10 秒，一条活动/一条最新待播；终态、停止、静音、录音和上下文切换清理旧音频。

`report_progress(text)` 可以作为无可见 content 的模型兼容方案，但只发布事件，不等待 TTS；须考虑单独工具轮开销与过度调用。首选复用现有来源，按真实 DeepSeek 行为决定是否需要工具。

设计与接入证据：`docs/design/2026-09-29-agent-live-commentary.md`。前端 242 项、后端选定回归 108 项通过；TypeScript、生产构建与 debug 包通过。基础云端与执行旁白实机验收尚未完成，步骤见 `docs/testing/2026-09-29-agent-live-commentary.md`；完成状态只以 `features.json` 为准。
