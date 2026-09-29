"""Public task commentary; no model invocation or audio I/O in the Agent loop."""
from __future__ import annotations

import re
import time

from tlb_agent.core.settings import AgentSettings
from .models import VoiceConfig

COMMENTARY_MAX_AGE_MS = 10_000
COMMENTARY_PROMPT = """【执行旁白】用户已开启语音解说。执行工具循环时，遇到新的行动计划、重要发现或方向调整，
可以在公开 content 中用一句约20～60字的自然中文，告诉用户你现在准备做什么或已发现什么。
使用日常沟通的语气，例如“我先核对配置，再看看启动流程”。它是给用户的公开说明，
不要输出内部推演、代码、长路径或逐个工具名；不要复述已说过的内容，不必每个工具都说。
准备做的事情用“准备/接下来”，只有实际工具结果支持时才能说“完成/通过”。
旁白之后照常调用工具继续任务，不调用额外说话工具，不等待播放。没有值得说明的新进展时可以省略。
没有工具调用时照常输出最终答复，不把完整答复当成过程旁白。"""


def commentary_enabled(settings: AgentSettings) -> bool:
    try:
        config = VoiceConfig.model_validate_json(settings.tlb_voice_config)
    except ValueError:
        return False
    return settings.tlb_voice_allowed and config.enabled and config.narration_enabled


def short_commentary(text: str) -> str:
    """Skip unsuitable prose rather than truncating code or half a long explanation."""
    text = text.strip()
    if not 4 <= len(text) <= 120:
        return ""
    if any(mark in text for mark in ("`", "<", ">", "http://", "https://", "|", "\n", "\\")):
        return ""
    if re.search(r"(?:^|\s)(?:/|~/|[A-Za-z]:/)|\S+/\S+", text):
        return ""
    return text


class CommentaryRound:
    def __init__(self):
        self.text = ""
        self.too_long = False

    def observe(self, event: dict):
        if event.get("type") != "thought" or event.get("source") != "agent_narration":
            return
        if self.too_long:
            return
        self.text += str(event.get("content") or "")
        if len(self.text) > 120:
            self.too_long = True
            self.text = ""

    def finish(self, round_id: int, *, has_tools: bool, rejected: bool = False) -> dict | None:
        text = short_commentary(self.text)
        if self.too_long or not has_tools or rejected or not text:
            return None
        return {"type": "commentary", "content": text, "round_id": round_id,
                "created_at_ms": int(time.time() * 1000)}
