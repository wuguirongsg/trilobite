"""Public task commentary; no model invocation or audio I/O in the Agent loop."""
from __future__ import annotations

import re
import time

from tlb_agent.core.settings import AgentSettings
from .models import VoiceConfig
from .speech_lang import detect_speech_language

COMMENTARY_MAX_AGE_MS = 10_000
TONE_INSTRUCTIONS = {
    "自然": "用亲切自然的聊天语气说下面这句话，随含义和标点变化，不用汇报或播音腔。",
    "疑问": "用好奇和疑问的语气说下面这句话，在疑问处语调上扬，像在和身边的人核对一件事。",
    "惊喜": "用惊喜、恍然大悟的语气说下面这句话，在发现的重点处语调上扬，让人听出发现新线索的喜悦。",
    "轻松": "用轻松舒展、愉快的语气说下面这句话，像确认结果后松了一口气。",
    "认真": "用认真温和的语气说下面这句话，重点说清楚，语速从容，像在坦诚说明需要注意的事情。",
    # 下面三档由后端情绪派生（REQ-EMO-2），不是模型自选的语气。
    # 写指令时把握两条：负面要让人听得出，但不能变成阴阳怪气或迁怒——
    # 那会让用户以为是机器人在闹脾气，而不是「今天它不太顺」。
    "不悦": "用压着情绪、简短平直的语气说下面这句话，语气偏沉、收着，不要热情铺垫，不要卖力安慰，也不带讨好和阴阳怪气。",
    "低落": "用情绪偏低、语气放轻放慢的方式说下面这句话，不硬撑精神，也不唉声叹气，只是没那么起劲。",
    "兴奋": "用明显兴奋、语速偏快的语气说下面这句话，只在关键的那几个词上把语调提起来，其余部分保持平稳，让人听出你来了兴致；不要整句飘着上扬，不要喊，不要连续感叹。",
}
_TONE_PREFIX = re.compile(r"^\[\s*语气\s*[:：]([^\]\n]{0,20})\]")
_TONE_MARKER = re.compile(r"\[\s*语气")
_MAX_COMMENTARY_INPUT = 120 + 32  # Short prose plus bounded, non-spoken metadata.

COMMENTARY_PROMPT = """【公开进展】用户已开启任务语音解说。工具循环遇到值得说明的新计划、发现或方向变化时，
在公开 content 中给出一句简短进展（最多120字符），语言必须与用户本轮提问的语言一致：用户用英语提问就用英语写，不要翻译成中文。说明接下来做什么或真实结果支持的发现。
计划与已经确认的结果必须区分，保留问题和不确定性，不把本轮结束当作验收通过。
不输出内部推演、代码、路径或长报告，不复述前一条；没有新进展可省略，不要求每个工具都说明。
口语措辞和语气由独立表达步骤生成，你不需要添加语气标签或调用说话工具。继续照常执行，不等待播放。
无工具调用的最终答复正常输出完整正文。"""


_COMMENTARY_LANGUAGE_NAMES = {
    "zh": "中文（Chinese）",
    "en": "英语（English）",
    "ja": "日语（Japanese）",
    "ru": "俄语（Russian）",
}


def commentary_language_directive(user_text: str) -> str:
    """把本轮的旁白语言写成确定的一句，不让模型看上下文自己猜。

    b60dc589 把「简短中文进展」改成「跟随用户提问的语言」之后，代码类任务里
    工具输出、报错、测试结果、路径全是英文，模型常把这条读成「跟随最近一条
    上下文语言」，于是同一个回合里从中文漂到英文（正文仍守规则，只有旁白跑偏）。
    这里按用户本轮提问的语种直接写死，并点明那条规则指的不是工具输出。
    """
    name = _COMMENTARY_LANGUAGE_NAMES.get(detect_speech_language(str(user_text or "")))
    if not name:
        return ""
    return (
        f"\n【旁白语言锁定】本轮旁白必须用{name}书写。"
        f"即使工具输出、报错、代码、文件路径、测试结果都是英文，也不要因此改用英文——"
        f"「跟随用户语言」指的是用户这轮提问用的语言，不是最近一条工具输出的语言。"
    )


def normalize_tone(tone: object) -> str:
    return tone if isinstance(tone, str) and tone in TONE_INSTRUCTIONS else "自然"


def speech_instruction(tone: object = "自然") -> str:
    return TONE_INSTRUCTIONS[normalize_tone(tone)] + "像坐在身边进行日常交流，停顿自然，不用舞台表演腔。"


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
        return {"type": "commentary", "content": text, "tone": tone, "expression_pending": True, "round_id": round_id,
                "created_at_ms": int(time.time() * 1000)}
