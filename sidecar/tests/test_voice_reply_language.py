"""REQ-299 语音回答语言：说话人语言 > 本段语种 > 界面语言 > 不锁定。

覆盖三件事：语言解析的优先级、thread 只记用户语种、以及语言锁真的落在 prompt 末尾
（这段必须在所有中文上下文之后，否则会被稀释——那正是「说英语答中文」的成因）。
"""
from types import SimpleNamespace

from tlb_agent.voice.progress import VoiceProgress
from tlb_agent.voice.routes import reply_language
from tlb_agent.voice.speech_lang import (
    language_lock_directive,
    locale_language,
    readable_languages,
    resolve_reply_language,
    settle_reply_language,
    speech_language_directive,
)
from tlb_agent.voice.threads import VoiceThreadStore


def test_utterance_language_beats_thread_and_locale():
    assert resolve_reply_language(
        utterance="What's the weather like today?", thread_lang="zh", locale="zh-CN"
    ) == "en"


def test_thread_language_used_when_nobody_spoke_this_turn():
    # 主动开口：本轮没有用户话语，沿用这段最近一次用户语种。
    assert resolve_reply_language(utterance="", thread_lang="en", locale="zh-CN") == "en"


def test_locale_used_on_a_brand_new_thread():
    assert resolve_reply_language(utterance="", thread_lang="", locale="ru-RU") == "ru"


def test_unjudgeable_input_stays_unlocked():
    assert resolve_reply_language() == ""
    # 短句不足以判语种（"OK" 只有两个拉丁字母），不能凭空锁一个语言。
    assert resolve_reply_language(utterance="OK") == ""


def test_locale_language_maps_region_and_unknown():
    assert locale_language("zh-TW") == "zh"
    assert locale_language("en") == "en"
    assert locale_language("pt-BR") == "pt"
    assert locale_language("eo-XX") == ""
    assert locale_language("") == ""


def test_lock_directive_names_the_language_and_covers_tool_results():
    text = language_lock_directive("en")
    assert "英语" in text and "工具结果" in text
    # 没有语言就不加锁：宁可维持模型原行为，也不要锁错一段正常回答。
    assert language_lock_directive("") == ""
    assert "中文" in language_lock_directive("zh")


def test_thread_remembers_only_the_user_language(tmp_path):
    store = VoiceThreadStore(tmp_path)
    store.record("t1", "user", "hello there", lang="en")
    assert store.thread_language("t1") == "en"
    # 助理说的语言是结果、不是用户偏好，不能覆盖。
    store.record("t1", "assistant", "好的", lang="zh")
    assert store.thread_language("t1") == "en"
    # 用户切回中文，才跟着变。
    store.record("t1", "user", "接着说", lang="zh")
    assert store.thread_language("t1") == "zh"


def test_unknown_thread_has_no_language(tmp_path):
    assert VoiceThreadStore(tmp_path).thread_language("nope") == ""


def test_proactive_ignores_the_prompt_as_utterance():
    # 主动开口的 messages[-1] 是系统提示（中文），把它当用户话语就会判成中文。
    req = SimpleNamespace(proactive=True, locale="en-US",
                          messages=[SimpleNamespace(content="（主动开口）顺着刚才聊的接一句")])
    assert reply_language(req, "") == "en"


def test_user_turn_language_wins_over_locale():
    req = SimpleNamespace(proactive=False, locale="zh-CN",
                          messages=[SimpleNamespace(content="What's the weather like today?")])
    assert reply_language(req, "") == "en"


def test_progress_follows_request_language():
    req = SimpleNamespace(language="en", messages=[SimpleNamespace(content="（主动开口）接一句")])
    assert VoiceProgress(req, None).english is True
    zh = SimpleNamespace(language="zh", messages=[SimpleNamespace(content="讲一下这道题")])
    assert VoiceProgress(zh, None).english is False



VIVI = "zh_female_vv_uranus_bigtts"
TINA = "zh_female_yingyujiaoxue_uranus_bigtts"


def test_only_confirmed_languages_are_promised_to_the_model():
    # 印尼、西班牙只是官方声明（没实测），不能写进「当前音色能朗读」的清单。
    directive = speech_language_directive(VIVI, TINA)
    readable_part = directive.split("当前音色能朗读的语言：")[1].split("；")[0]
    for name in ("中文", "英语", "日语", "俄语"):
        assert name in readable_part
    assert "西班牙语" not in readable_part
    assert readable_languages(VIVI, TINA) == frozenset({"zh", "en", "ja", "ru"})


def test_unreadable_locale_falls_back_instead_of_going_silent():
    # 界面是西班牙语但从没实测过：锁成西语会整段静音，所以收口到英语。
    assert settle_reply_language("es", VIVI, TINA) == "en"
    assert settle_reply_language("fr", VIVI, TINA) == "en"


def test_confirmed_languages_survive_the_settle_step():
    assert settle_reply_language("ja", VIVI, TINA) == "ja"
    assert settle_reply_language("ru", VIVI, TINA) == "ru"
    assert settle_reply_language("zh", VIVI, TINA) == "zh"
    # 音色未知时不凭空限制模型。
    assert settle_reply_language("es") == "es"
    assert settle_reply_language("", VIVI, TINA) == ""
