# 工作中新增约束

- [2026-09-29] 改造前豆包 TTS 固定使用“自然、平静”，本次已改为五种白名单语气的动态 context_texts；2.0 指令仍须匹配支持的音色，不能直接套其他版本的 emotion/emotion_scale。文本口语化和动态语气效果需分别实测，字幕截图不能证明音频自然度。来源：`sidecar/tlb_agent/voice/providers.py` 和 `docs/design/2026-09-29-expressive-agent-commentary.md`；参数回归通过，尚未执行真实音频 A/B。
