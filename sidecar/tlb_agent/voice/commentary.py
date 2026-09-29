"""Public task commentary; no model invocation or audio I/O in the Agent loop."""
from __future__ import annotations

import re
import time

from tlb_agent.core.settings import AgentSettings
from .models import VoiceConfig

COMMENTARY_MAX_AGE_MS = 10_000
TONE_INSTRUCTIONS = {
    "自然": "用亲切自然的聊天语气说下面这句话，随含义和标点变化，不用汇报或播音腔。",
    "疑问": "用好奇和疑问的语气说下面这句话，在疑问处语调上扬，像在和身边的人核对一件事。",
    "惊喜": "用惊喜、恍然大悟的语气说下面这句话，在发现的重点处语调上扬，让人听出发现新线索的喜悦。",
    "轻松": "用轻松舒展、愉快的语气说下面这句话，像确认结果后松了一口气。",
    "认真": "用认真温和的语气说下面这句话，重点说清楚，语速从容，像在坦诚说明需要注意的事情。",
}
_TONE_PREFIX = re.compile(r"^\[\s*语气\s*[:：]([^\]\n]{0,20})\]")
_TONE_MARKER = re.compile(r"\[\s*语气")
_MAX_COMMENTARY_INPUT = 120 + 32  # Short prose plus bounded, non-spoken metadata.

COMMENTARY_PROMPT = """【面向用户的执行旁白】用户正在听你做事。工具轮的公开 content 是直接对用户说的话，
不是对第三方分析“用户想知道什么”，也不是复述内部计划或汇报调用了什么接口。
有值得说的新计划、发现或方向变化时，说一句约20～60字的日常中文；没有新进展可以不说，不要求每轮旁白。
只要本轮说旁白，第一项必须是一个语气标签：[语气:自然]、[语气:疑问]、[语气:惊喜]、[语气:轻松]或[语气:认真]，
其后只接要给用户听的短句，不写解释标签的文字。按这句实际含义选择语气，不能每句默认自然。
亲切交流用自然；好奇、拿不准或发现对不上时用疑问；确有意外的新发现时用惊喜；结果得到确认时可用轻松；
遇到错误、风险或需要用户确认时用认真。允许有适当停顿、问句或简短语气词，不机械地每句加“嗯/咦/哇”。
表达对照（仅说明风格，不是固定台词，也不能凭这些例子声称发生了相应事实）：
- 不说“用户想知道这些需求有什么用。我先读取正文”，可以说“[语气:疑问]这些名字还不太好懂，我看看具体内容。”
- 不说“需要拿到 UUID 才能读正文”，如果刚才读取失败，可以说“[语气:认真]刚才没读到完整内容，我换个入口看看。”
- 有实际意外发现时，可以说“[语气:惊喜]哦，原来是这里没对上。我再确认一下。”
- 更新得到工具结果确认后，可以说“[语气:轻松]好了，这些状态已经对齐了，之后就好查了。”
少用协议名、UUID、文件名、工具名和“状态回填完成”等汇报术语；避免连续“我先……再……”“我需要……”。
语气跟随真实事实，不为惊喜捏造发现、不用轻松掩盖问题；准备做与已经确认必须区分，旁白不代表验收。
不要输出内部推演、代码或长路径，不复述前一条；历史中的旧旁白风格不作为本轮示范。
说完照常调用工具，不调用额外说话工具，不等待播放。无工具调用的最终答复正常输出正文，不加语气标签。"""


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
        return {"type": "commentary", "content": text, "tone": tone, "round_id": round_id,
                "created_at_ms": int(time.time() * 1000)}
