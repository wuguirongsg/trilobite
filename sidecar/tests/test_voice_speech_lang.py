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
            async for _ in synthesize_stream("key", DoubaoConfig(), "Привет, кто ты?", client=client):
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



def test_vivi_supports_japanese_so_it_is_not_blocked():
    # 官方音色表：Vivi 2.0 覆盖中文、日文、印尼、墨西哥西班牙语，日文不该被拦
    assert speech_language_conflict("これは何ですか、教えてください",
                                    "zh_female_vv_uranus_bigtts") is None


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


def test_russian_text_has_no_voice_even_with_english_fallback():
    # 兜底是「模型改用英语回答」，不是「用英语音色读俄语」——后者同样会被服务端拒
    assert resolve_speech_speaker("Привет, кто ты?", "zh_female_vv_uranus_bigtts",
                                  "zh_female_yingyujiaoxue_uranus_bigtts") is None


def test_russian_without_fallback_voice_is_still_blocked():
    assert resolve_speech_speaker("Привет, кто ты?", "zh_female_vv_uranus_bigtts", "") is None


def test_directive_uses_english_fallback_for_unsupported_languages():
    text = speech_language_directive("zh_female_vv_uranus_bigtts",
                                     "zh_female_yingyujiaoxue_uranus_bigtts")
    assert "英语" in text
    assert "俄语" in text
    assert "中文" in text