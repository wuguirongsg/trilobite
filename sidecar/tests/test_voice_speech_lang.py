import asyncio

import httpx
import pytest

from tlb_agent.voice.models import DoubaoConfig, VoiceError
from tlb_agent.voice.providers import synthesize_stream
from tlb_agent.voice.speech_lang import (
    detect_speech_language,
    speaker_language,
    speech_language_conflict,
    speech_language_directive,
)


def test_detect_chinese_even_with_english_terms():
    assert detect_speech_language("我用 Trilobite 查了 LanceDB 的资料") == "zh"


def test_detect_russian():
    assert detect_speech_language("Привет, кто ты?") == "ru"


def test_detect_short_text_is_not_judged():
    assert detect_speech_language("OK") == ""


def test_detect_japanese_prefers_kana():
    assert detect_speech_language("これは何ですか") == "ja"


def test_speaker_language_from_prefix():
    assert speaker_language("zh_female_vv_uranus_bigtts") == "zh"
    assert speaker_language("en_male_tim_uranus_bigtts") == "en"
    assert speaker_language("custom") == ""


def test_conflict_between_russian_text_and_chinese_speaker():
    assert speech_language_conflict("Привет, кто ты?", "zh_female_vv_uranus_bigtts") == ("ru", "zh")


def test_no_conflict_for_matching_language():
    assert speech_language_conflict("你好，我是助手", "zh_female_vv_uranus_bigtts") is None


def test_directive_names_speaker_language():
    directive = speech_language_directive("zh_female_vv_uranus_bigtts")
    assert "中文" in directive
    assert speech_language_directive("unknown-speaker") == ""


def test_synthesize_blocks_mismatch_before_request():
    async def run():
        async with httpx.AsyncClient() as client:
            async for _ in synthesize_stream("key", DoubaoConfig(), "مرحبا، من أنت؟", client=client):
                pass

    with pytest.raises(VoiceError) as info:
        asyncio.run(run())
    assert info.value.code == "speech_language_mismatch"



def test_chinese_reply_quoting_russian_stays_chinese():
    assert detect_speech_language("你刚才说的 Привет 我听到了") == "zh"


def test_chinese_reply_with_english_product_names_is_not_blocked():
    # 中文回答夹英文产品名不应被判成英语，否则正常回答会整段静音
    assert speech_language_conflict("我查了 LanceDB 和 Trilobite 的资料",
                                    "zh_female_vv_uranus_bigtts") is None



def test_japanese_routes_to_dedicated_voice():
    # 官方音色表说 Vivi 覆盖日文，但实测 seed-tts-2.0 下合成日语只回一个没有音频帧的
    # 200（表现为「语音合成未完整结束」）。日语必须交给专用日语音色朗读。
    from tlb_agent.voice.speech_lang import resolve_speech_speaker

    assert resolve_speech_speaker("これは何ですか、教えてください",
                                  "zh_female_vv_uranus_bigtts") == (
        "ja_female_bv522_uranus_bigtts", "ja")
    assert speech_language_conflict("これは何ですか、教えてください",
                                    "zh_female_vv_uranus_bigtts") == ("ja", "zh")


def test_bilingual_teacher_voice_accepts_chinese_and_english():
    # Tina老师 2.0 的官方语种是「中文、英式英语」，两种都该放行
    assert speech_language_conflict("你好，我是助手", "zh_female_yingyujiaoxue_uranus_bigtts") is None
    assert speech_language_conflict("Hello there, who are you?",
                                    "zh_female_yingyujiaoxue_uranus_bigtts") is None


def test_pure_english_voice_still_blocks_russian():
    # ICL 英语音色的语种段在 ID 中间，应被识别为英语并拦住俄语
    assert speech_language_conflict("Привет, кто ты?",
                                    "ICL_uranus_en_female_charlie_tob") == ("ru", "en")



from tlb_agent.voice.speech_lang import resolve_speech_speaker


def test_english_text_routes_to_bilingual_voice():
    # Vivi 不支持英语，英语回答应交给中英双语的 Tina老师 2.0 朗读
    assert resolve_speech_speaker("Hello, who are you?", "zh_female_vv_uranus_bigtts",
                                  "zh_female_yingyujiaoxue_uranus_bigtts") == (
        "zh_female_yingyujiaoxue_uranus_bigtts", "en")


def test_russian_routes_to_dedicated_voice():
    # 实测：ru_female_sophie_uranus_bigtts 读俄语返回 451 KB 音频，不必再退回英语回答
    assert resolve_speech_speaker("Привет, кто ты?", "zh_female_vv_uranus_bigtts",
                                  "zh_female_yingyujiaoxue_uranus_bigtts") == (
        "ru_female_sophie_uranus_bigtts", "ru")


def test_language_without_dedicated_voice_is_still_blocked():
    # 阿拉伯语没有专用音色，不能让中英音色硬读，仍应跳过而不是送合成换一个 502
    assert resolve_speech_speaker("مرحبا، من أنت؟", "zh_female_vv_uranus_bigtts", "") is None


def test_directive_uses_english_fallback_for_unsupported_languages():
    text = speech_language_directive("zh_female_vv_uranus_bigtts",
                                     "zh_female_yingyujiaoxue_uranus_bigtts")
    assert "英语" in text
    assert "俄语" in text
    assert "中文" in text


def test_preview_never_swaps_the_chosen_speaker():
    """试听只认用户点的那一个音色：中文音色遇到日语文本应放弃合成，而不是换成 Hana。

    正常朗读允许换专用音色（避免整段静音），试听不允许——换掉就不是在试听这个音色。
    """
    japanese = "これは何ですか、教えてください"
    assert resolve_speech_speaker(japanese, "zh_female_vv_uranus_bigtts") == (
        "ja_female_bv522_uranus_bigtts", "ja")
    assert resolve_speech_speaker(japanese, "zh_female_vv_uranus_bigtts",
                                  "zh_female_yingyujiaoxue_uranus_bigtts", strict_primary=True) is None
    # 音色自己能读时原样返回，不被专用音色顶掉
    assert resolve_speech_speaker(japanese, "ja_female_bv024_uranus_bigtts",
                                  strict_primary=True) == ("ja_female_bv024_uranus_bigtts", "ja")
    # 目录外的自填音色语种未知：照旧放行，不做白名单
    custom = "ICL_uranus_en_female_charlie_tob"
    assert resolve_speech_speaker("Hello there, let me check.", custom,
                                  strict_primary=True)[0] == custom
