"""音色目录（REQ-313）：清单只允许 seed-tts-2.0 真能用的系列。

这份清单直接决定设置页下拉里用户能点到什么，而「点到但合成 502」比只能手打更糟。
所以约束写成测试而不是注释：系列后缀、唯一性、已实测标记的来源都必须可核对。
"""
from tlb_agent.voice.routes import router
from tlb_agent.voice.speech_lang import speaker_languages
from tlb_agent.voice.speakers import CATALOG, DEFAULT_SPEAKER, _VERIFIED, speaker_catalog

# 需要别的 X-Api-Resource-Id 才能用的系列，混进来只会让用户选到必然失败的音色。
FOREIGN_RESOURCE_PREFIXES = ("ICL_", "saturn_", "multi_")
FOREIGN_RESOURCE_MARKERS = ("_tob", "_jupiter_", "_moon_", "_mars_")


def test_catalog_only_contains_seed_tts_speakers():
    for item in CATALOG:
        assert item.voice_type.endswith("_uranus_bigtts"), item.voice_type
        assert not item.voice_type.startswith(FOREIGN_RESOURCE_PREFIXES), item.voice_type
        assert not any(marker in item.voice_type for marker in FOREIGN_RESOURCE_MARKERS), item.voice_type


def test_catalog_ids_are_unique_and_default_is_present():
    ids = [item.voice_type for item in CATALOG]
    assert len(ids) == len(set(ids))
    assert DEFAULT_SPEAKER in ids


def test_verified_flag_stays_inside_the_measured_set():
    catalog = speaker_catalog()
    verified = {row["voice_type"] for row in catalog if row["verified"]}
    assert verified == set(_VERIFIED)
    # 已实测的音色必须真的被 speech_lang 认识，否则门禁和目录会给出矛盾的语种结论。
    for voice_type in _VERIFIED:
        assert speaker_languages(voice_type), voice_type


def test_catalog_is_grouped_verified_first():
    """下拉按「已实测 → 中文 → 外语」排列，顺序变了就等于把没验证过的排到前面。"""
    groups = [row["group"] for row in speaker_catalog()]
    assert set(groups) <= {"verified", "zh", "foreign"}
    assert groups == sorted(groups, key=["verified", "zh", "foreign"].index)


def test_every_row_carries_display_fields():
    for row in speaker_catalog():
        assert row["name"].strip() and row["language"].strip()
        # 分组与标记不能各说各话：verified 组里的条目必须就是标了已实测的那批。
        assert (row["group"] == "verified") is row["verified"]


def test_speaker_endpoint_is_mounted():
    paths = {getattr(route, "path", "") for route in router.routes}
    assert "/voice/speakers" in paths
