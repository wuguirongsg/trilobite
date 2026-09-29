# ADR：任务循环期间的模型旁白

- 日期：2026-09-29
- 阶段：DESIGN
- 状态：Proposed / planned；用户明确体验需求，技术方案待实施验证。

用户希望模型在执行循环与工具调用之间说出任务相关的自然短独白。既有固定 start + done 摘要没有满足这一体验；豆包云端与下一阶段 SenseVoice/Kokoro 选型不变。

建议复用当前工具选择流的 `agent_narration` 可见文本，新增按轮分类的 `commentary` 事件、短旁白提示和异步有界 TTS 调度。不直接播报 `model_reasoning`，也不把无工具的最终全文归入过程旁白。普通路径不再必播固定开场，不每句额外调用摘要模型。

`report_progress(text)` 可以作为无可见 content 的模型兼容方案，但只发布事件，不等待 TTS；须考虑单独工具轮开销与过度调用。首选复用现有来源，按真实 DeepSeek 行为决定是否需要工具。

设计与接入证据：`docs/design/2026-09-29-agent-live-commentary.md`。本次不改运行代码、Sprint/features 状态；基础云端实机验收尚未完成。
