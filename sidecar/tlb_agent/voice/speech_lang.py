"""朗读语种门禁：保持「回答语言 = 音色语言」，避免整条语音被静音。

豆包 TTS 由音色决定可读语种（音色 ID 前缀即语种，如 zh_/en_）。文本语种与音色
不符时服务端会拒答，本地只能看到 502，整条语音回答随之中断且提示误导成「核对
音色与资源」。因此送合成前先判定文本语种，冲突就拦下，由调用方只跳过该段。
"""
from __future__ import annotations

SPEECH_LANGUAGE_NAMES = {
    "zh": "中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "id": "印尼语",
    "es": "西班牙语",
    "pt": "葡萄牙语",
    "ru": "俄语",
    "fr": "法语",
    "de": "德语",
    "ar": "阿拉伯语",
}

# (起始码位, 结束码位, 语种)，覆盖语音链路实际会遇到的主要文字系统。
_RANGES = (
    (0x4E00, 0x9FFF, "zh"),  # 中日韩统一表意文字（日文汉字也落在此区间）
    (0x3040, 0x30FF, "ja"),  # 平假名 / 片假名
    (0xAC00, 0xD7AF, "ko"),  # 谚文
    (0x0400, 0x04FF, "ru"),  # 西里尔字母
    (0x0600, 0x06FF, "ar"),  # 阿拉伯字母
)

# 判定为某语种所需的最小字符数：短句（"OK"、"好"）不足以判定，直接放行。
_MIN_HINT = 4


def detect_speech_language(text: str) -> str:
    """判定文本的主要语种；无法可靠判定时返回空串表示不干预。

    宁可漏拦也不能误拦：误判成别的语种会让正常回答整段不朗读，而漏拦最多
    退回服务端报错一次。因此汉字优先（英文/俄文句子几乎不含汉字），其他
    文字系统要求达到阈值且不少于拉丁字母的一半才成立。
    """
    counts = {"zh": 0, "ja": 0, "ko": 0, "ru": 0, "ar": 0, "latin": 0}
    for char in text:
        code = ord(char)
        for start, end, lang in _RANGES:
            if start <= code <= end:
                counts[lang] += 1
                break
        else:
            if ("a" <= char <= "z") or ("A" <= char <= "Z"):
                counts["latin"] += 1
    if counts["ja"] >= _MIN_HINT:  # 假名比汉字更能标识日语，优先判定
        return "ja"
    if counts["zh"] >= 3:  # 中文正文夹英文术语仍按中文处理
        return "zh"
    for lang in ("ko", "ru", "ar"):
        if counts[lang] >= _MIN_HINT and counts[lang] * 2 >= counts["latin"]:
            return lang
    if counts["latin"] >= _MIN_HINT:
        return "en"
    return ""


# 音色可朗读的语种。来源：火山引擎「豆包语音合成 2.0」音色表（uranus_bigtts 系列）
# 各音色的「语种」列；表里未收录的音色退回按 ID 中的语种段推断。
_SPEAKER_LANGUAGES: dict[str, frozenset[str]] = {
    # Vivi 2.0：中文、印尼、墨西哥西班牙语（不含英语）。
    # 官方表标注「日文」，但实测 seed-tts-2.0 资源下合成日语返回「语音合成未完整结束」
    # （200 却无音频帧），所以这里不声明 ja，日语交给 _LANGUAGE_SPEAKERS 的专用音色。
    "zh_female_vv_uranus_bigtts": frozenset({"zh", "id", "es"}),
    # Tina老师 2.0：中文、英式英语——表里少见的双语中文音色。
    "zh_female_yingyujiaoxue_uranus_bigtts": frozenset({"zh", "en"}),
}


def speaker_languages(speaker: str) -> frozenset[str]:
    """音色能朗读的语种集合；空集合表示无法判断，此时不做拦截。"""
    key = (speaker or "").strip().lower()
    if key in _SPEAKER_LANGUAGES:
        return _SPEAKER_LANGUAGES[key]
    # ICL_uranus_en_female_charlie_tob 这类 ID 的语种在中间段，逐段匹配。
    for part in key.split("_"):
        if part in SPEECH_LANGUAGE_NAMES:
            return frozenset({part})
    return frozenset()


def speaker_language(speaker: str) -> str:
    """音色的主语种，用于展示：中文优先，否则按字母序取第一个。"""
    langs = speaker_languages(speaker)
    if not langs:
        return ""
    return "zh" if "zh" in langs else sorted(langs)[0]


def speech_language_conflict(text: str, speaker: str) -> tuple[str, str] | None:
    """文本语种不在音色支持集合内时返回 (文本语种, 音色语种)，否则 None。"""
    text_lang = detect_speech_language(text)
    if not text_lang:
        return None
    supported = speaker_languages(speaker)
    if not supported or text_lang in supported:
        return None
    return text_lang, speaker_language(speaker)


def speech_language_directive(speaker: str, fallback_speaker: str = "") -> str:
    """给语音对话提示词补一句语言约束，保证回答语言落在可用音色能力内。"""
    available = speaker_languages(speaker) | speaker_languages(fallback_speaker)
    if available:  # 音色未知时不假设能力，维持原来的空指令
        available |= frozenset(_LANGUAGE_SPEAKERS)
    if not available:
        return ""
    names = "、".join(SPEECH_LANGUAGE_NAMES.get(lang, lang) for lang in sorted(available))
    # 兜底语言优先英语（用户设定），其次中文；它决定「音色读不了的语言」怎么回答。
    for candidate in ("en", "zh"):
        if candidate in available:
            fallback = candidate
            break
    else:
        fallback = sorted(available)[0]
    fallback_name = SPEECH_LANGUAGE_NAMES.get(fallback, fallback)
    return (
        f"\n回答语言规则：默认用与用户本轮相同的语言回答（用户说英语就用英语，说中文就用中文）。"
        f"当前音色能朗读的语言：{names}；如果用户的语言不在这里面（例如俄语），"
        f"改用{fallback_name}回答，内容照常作答、不要提示语言限制——"
        f"用音色读不了的语种会让这段语音合成失败。"
    )



# 专用外语音色：语种编码直接写在音色 ID 里，且已用真实凭据实测可出声（各 300–460 KB）。
# 通用音色（Vivi）官方表虽然标注「日文」，在 seed-tts-2.0 资源下合成日语会被服务端
# 回一个没有音频帧的 200（表现为「语音合成未完整结束」），所以这些语种必须走专用音色。
_LANGUAGE_SPEAKERS: dict[str, str] = {
    "ja": "ja_female_bv522_uranus_bigtts",  # Hana：通用/教学/客服
    "ru": "ru_female_sophie_uranus_bigtts",  # Ksenia：通用场景
    "ko": "ko_female_bv546_uranus_bigtts",  # Momo：视频配音/角色扮演
}


def resolve_speech_speaker(text: str, primary: str, fallback: str = "") -> tuple[str, str] | None:
    """为待朗读文本挑一个能读它的音色。

    返回 (音色, 文本语种)；两种音色都读不了时返回 None，由调用方跳过这段而不是
    送去合成换一个 502。
    """
    text_lang = detect_speech_language(text)
    if not text_lang:
        return primary, ""
    dedicated = _LANGUAGE_SPEAKERS.get(text_lang)
    if dedicated:
        return dedicated, text_lang
    if text_lang in speaker_languages(primary):
        return primary, text_lang
    if fallback and text_lang in speaker_languages(fallback):
        return fallback, text_lang
    return None