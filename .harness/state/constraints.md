# 工作中新增约束

- [2026-09-29] 当前豆包 TTS 对所有旁白发送固定“自然、平静”的 context_texts，可能限制情绪变化；2.0 语气指令须匹配支持的音色，不能直接套其他版本的 emotion/emotion_scale。文本口语化和动态语气效果需分别实测，字幕截图不能证明音频自然度。来源：`sidecar/tlb_agent/voice/providers.py:141` 和 `docs/design/2026-09-29-expressive-agent-commentary.md` 的官方文档核对；尚未执行音频 A/B。
