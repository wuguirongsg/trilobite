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


# 实测确认「真的能读出声」的语种（用户实测：中文、英语、日语、俄语）。
# 官方音色表的标注只是声明，不等于资源可用：Vivi 表里写了日文，实测却返回没有
# 音频帧的 200。所以提示词承诺的可用语种只取这张确认表——让模型说一段读不出来
# 的语言，结果是整段静音，比换个语言说更糟。
CONFIRMED_SPEECH_LANGUAGES = frozenset({"zh", "en", "ja", "ru"})


# 音色可朗读的语种。来源：火山引擎「豆包语音合成 2.0」音色表（uranus_bigtts 系列）
# 各音色的「语种」列；表里未收录的音色退回按 ID 中的语种段推断。
_SPEAKER_LANGUAGES: dict[str, frozenset[str]] = {
    # Vivi 2.0：中文、印尼、墨西哥西班牙语（不含英语）。
    # 后两者只是官方声明、没实测过，因此不参与提示词的「能朗读」清单（见 CONFIRMED）；
    # 这里仍按声明记录，因为朗读门禁要照音色声明判冲突，不能凭空降级。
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
    # 只承诺实测能读出声的语种：官方声明但没验证过的（印尼、西班牙等）不算进来，
    # 否则模型照着说，结果整段合成失败被静音。
    available &= CONFIRMED_SPEECH_LANGUAGES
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
        f"当前音色能朗读的语言：{names}；如果用户的语言不在这里面（例如西班牙语、德语），"
        f"改用{fallback_name}回答，内容照常作答、不要提示语言限制——"
        f"用音色读不了的语种会让这段语音合成失败。"
    )


# ---- 会话语言状态（REQ-299）------------------------------------------------
#
# 「用户这轮说了什么语言」和「这次该用哪种语言发声」是两个问题：前者每轮可判，
# 后者必须有持久状态。主动开口时根本没有本轮用户话语——若仍按「跟随本轮语言」
# 去推断，模型只能从中文提示词和中文历史里猜，于是永远说中文。

# 界面语言 → 语音语言。用户还没说过话时用它兜底：界面是用户自己选的，
# 至少听得懂，比无条件用中文合理。
LOCALE_LANGUAGES = {
    "zh-CN": "zh", "zh-TW": "zh", "zh-HK": "zh",
    "en-US": "en", "en-GB": "en",
    "ja-JP": "ja", "ru-RU": "ru", "es-ES": "es",
    "fr-FR": "fr", "de-DE": "de", "pt-BR": "pt",
}
_PRIMARY_LANGUAGES = frozenset({"zh", "en", "ja", "ru", "es", "fr", "de", "pt", "ko", "id", "ar"})


def locale_language(locale: str) -> str:
    """界面语言对应的语音语言；不认识的 locale 返回空串（表示不干预）。"""
    key = str(locale or "").strip()
    if not key:
        return ""
    if key in LOCALE_LANGUAGES:
        return LOCALE_LANGUAGES[key]
    primary = key.replace("_", "-").split("-")[0].lower()
    return primary if primary in _PRIMARY_LANGUAGES else ""


def resolve_reply_language(*, utterance: str = "", thread_lang: str = "", locale: str = "") -> str:
    """这一轮该用哪种语言说话。

    优先级：本轮用户话语 > 本段最近一次用户语种 > 界面语言 > 空串。
    空串是保守默认：判不出来时不加锁定、维持模型原有行为，免得把一段正常回答
    锁成错误的语言。
    """
    return (detect_speech_language(utterance)
            or str(thread_lang or "").strip()
            or locale_language(locale))


_LOCK_NAMES = {
    "zh": "中文（Chinese）",
    "en": "英语（English）",
    "ja": "日语（Japanese）",
    "ko": "韩语（Korean）",
    "ru": "俄语（Russian）",
    "es": "西班牙语（Spanish）",
    "fr": "法语（French）",
    "de": "德语（German）",
    "pt": "葡萄牙语（Portuguese）",
    "ar": "阿拉伯语（Arabic）",
    "id": "印尼语（Indonesian）",
}


def language_lock_directive(lang: str) -> str:
    """本轮语言锁；调用方必须把它拼在 system 的最末尾。

    放在前面会被后续的中文上下文（项目、交接、历史概览）稀释；紧邻生成点才
    压得住模型的语言惯性。它同时覆盖主动开口——那时「跟随本轮用户语言」指向的
    是一条系统提示，不是用户本人说过的话。
    """
    name = _LOCK_NAMES.get(str(lang or "").strip())
    if not name:
        return ""
    return (
        f"\n【最终语言锁定】本轮用{name}回答，整段都保持这个语言："
        f"包括结论、解释与追问，也包括工具结果、历史、网页和屏幕内容的转述；"
        f"数字与单位同样用{name}表达。"
        f"上面提示词里的中文句子、中文历史与中文工具结果只是内容参考，"
        f"不要因为它们是中文就改用中文回答。这条是对前面所有语言规则的最终裁定。"
    )



# 专用外语音色：语种编码直接写在音色 ID 里，且已用真实凭据实测可出声（各 300–460 KB）。
# 通用音色（Vivi）官方表虽然标注「日文」，在 seed-tts-2.0 资源下合成日语会被服务端
# 回一个没有音频帧的 200（表现为「语音合成未完整结束」），所以这些语种必须走专用音色。
_LANGUAGE_SPEAKERS: dict[str, str] = {
    "ja": "ja_female_bv522_uranus_bigtts",  # Hana：通用/教学/客服
    "ru": "ru_female_sophie_uranus_bigtts",  # Ksenia：通用场景
    "ko": "ko_female_bv546_uranus_bigtts",  # Momo：视频配音/角色扮演
}


def resolve_speech_speaker(text: str, primary: str, fallback: str = "", *,
                           strict_primary: bool = False) -> tuple[str, str] | None:
    """为待朗读文本挑一个能读它的音色。

    返回 (音色, 文本语种)；两种音色都读不了时返回 None，由调用方跳过这段而不是
    送去合成换一个 502。

    strict_primary 只用于设置页试听：用户点的是「听这个音色」，换成专用音色或备用
    音色会让他听到别人的声音，试听结论直接失真。所以这条路只认 primary——读不了就
    返回 None 让调用方报错，不静默替换。语种未知时照旧放行（手填音色不做白名单）。
    """
    text_lang = detect_speech_language(text)
    if not text_lang:
        return primary, ""
    if strict_primary:
        supported = speaker_languages(primary)
        if not supported or text_lang in supported:
            return primary, text_lang
        return None
    dedicated = _LANGUAGE_SPEAKERS.get(text_lang)
    if dedicated:
        return dedicated, text_lang
    if text_lang in speaker_languages(primary):
        return primary, text_lang
    if fallback and text_lang in speaker_languages(fallback):
        return fallback, text_lang
    return None



def readable_languages(primary: str, fallback: str = "") -> frozenset[str]:
    """当前配置下真的能读出声的语种：实测确认 ∧ (主语色 ∪ 备用音色 ∪ 专用音色)。"""
    configured = (speaker_languages(primary) | speaker_languages(fallback)
                  | frozenset(_LANGUAGE_SPEAKERS))
    return frozenset(configured) & CONFIRMED_SPEECH_LANGUAGES


def settle_reply_language(lang: str, primary: str = "", fallback: str = "") -> str:
    """把想要的回答语言收口到真的能读出来的语种。

    界面是西班牙语、用户还没开口时，「按界面语言开口」会锁成西班牙语——而它没实测
    过，读不出来就是一段静音。所以先收口：读不了的语种退到英语，再退中文。音色未知
    （没传配置）时保持原样，不凭空限制模型。
    """
    lang = str(lang or "").strip()
    if not lang or not (primary or fallback):
        return lang
    readable = readable_languages(primary, fallback)
    if not readable:
        return lang
    if lang in readable:
        return lang
    for candidate in ("en", "zh"):
        if candidate in readable:
            return candidate
    return sorted(readable)[0]
