"""Public task commentary; no model invocation or audio I/O in the Agent loop."""
from __future__ import annotations

import re
import time

from tlb_agent.core.settings import AgentSettings
from .models import VoiceConfig

COMMENTARY_MAX_AGE_MS = 10_000
TONE_INSTRUCTIONS = {
    "自然": "语气亲切自然，随正文含义和标点变化，不用工作汇报或播音腔。",
    "疑问": "略带好奇和疑问，像发现一个需要核对的地方，停顿自然，不夸张。",
    "惊喜": "带一点发现新线索的惊喜，语调轻微上扬，保持克制，不欢呼。",
    "轻松": "语气轻松舒展，像刚确认一个结果，不夸大成果或刻意庆祝。",
    "认真": "语气认真温和，遇到问题时坦诚说明，语速从容，不冷硬或戏剧化。",
}
_TONE_PREFIX = re.compile(r"^\[\s*语气\s*[:：]([^\]\n]{0,20})\]")
_TONE_MARKER = re.compile(r"\[\s*语气")
_MAX_COMMENTARY_INPUT = 120 + 32  # Short prose plus bounded, non-spoken metadata.

COMMENTARY_PROMPT = """【执行旁白】用户已开启语音解说。执行工具循环时，遇到新的行动计划、重要发现或方向调整，
可以在公开 content 中用一句约20～60字的自然中文，告诉用户你现在准备做什么或已发现什么。
像和坐在身边的用户聊天，少用协议名、文件名和“状态回填完成”等工作汇报术语；避免每次都是“我先……再……”。
公开 content 可在句首加一个[语气:自然]标签，语气只选自然、疑问、惊喜、轻松、认真；正文不要再写标签。
默认亲切自然；确实发现不一致时略带疑问，有新线索时可轻微惊喜，结果确认后轻松一点，遇到问题时认真温和。
例如已经看到新线索时：“[语气:惊喜]哦，原来问题在这里。我再核对一下。”；这些只是表达示例，不能照抄成固定台词。
情绪随真实上下文变化，不为表达惊喜捏造发现，不为轻松淡化错误；不要每句都加“嗯、咦、哇”，不要表演化。
它是给用户的公开说明，
不要输出内部推演、代码、长路径或逐个工具名；不要复述已说过的内容，不必每个工具都说。
准备做的事情用“准备/接下来”，只有实际工具结果支持时才能说“完成/通过”。
旁白之后照常调用工具继续任务，不调用额外说话工具，不等待播放。没有值得说明的新进展时可以省略。
没有工具调用时照常输出最终答复，不把完整答复当成过程旁白。"""


def normalize_tone(tone: object) -> str:
    return tone if isinstance(tone, str) and tone in TONE_INSTRUCTIONS else "自然"


def speech_instruction(tone: object = "自然") -> str:
    return "像坐在身边进行简短的日常交流，停顿自然。" + TONE_INSTRUCTIONS[normalize_tone(tone)]


def split_commentary(text: str) -> tuple[str, str]:
    """Remove optional public metadata; malformed/misplaced markers never become speech."""
    text = text.strip()
    labels = []
    while match := _TONE_PREFIX.match(text):
        labels.append(match.group(1).strip())
        text = text[match.end():].lstrip()
    tone = normalize_tone(labels[0]) if len(labels) == 1 else "自然"
    if _TONE_MARKER.search(text):
        return "", "自然"
    return text, tone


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
        if len(self.text) > _MAX_COMMENTARY_INPUT:
            self.too_long = True
            self.text = ""

    def finish(self, round_id: int, *, has_tools: bool, rejected: bool = False) -> dict | None:
        body, tone = split_commentary(self.text)
        text = short_commentary(body)
        if self.too_long or not has_tools or rejected or not text:
            return None
        return {"type": "commentary", "content": text, "tone": tone, "round_id": round_id,
                "created_at_ms": int(time.time() * 1000)}
