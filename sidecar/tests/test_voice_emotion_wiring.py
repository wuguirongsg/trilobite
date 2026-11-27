"""REQ-EMO-2 语气档跨端一致性与情绪持久化。

语气档扩了三档之后最容易出的错是「只改了一处」：后端协议接受了「不悦」，
但 TTS 指令表没有对应条目就退化成「自然」；或者 UI 下拉里选不到、显示成
i18n key 本身。这类不一致不会在编译期暴露，只能跨端核对。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tlb_agent.voice import affect, commentary, local_provider, models
from tlb_agent.voice.affect_store import AffectStore

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "ui" / "src"

EMOTION_TONES = ("不悦", "低落", "兴奋")


def test_tone_lists_match_across_layers() -> None:
    """协议 Literal / TTS 指令 / 本地音色 / 旁白白名单必须是同一套。"""
    assert set(models.TTS_TONES) == set(commentary.TONE_INSTRUCTIONS)
    assert set(models.TTS_TONES) == set(local_provider.TONE_PRESETS)
    for tone in models.TTS_TONES:
        assert commentary.normalize_tone(tone) == tone


def test_emotion_tones_are_reachable_from_affect() -> None:
    """`affect.tone()` 只会产出这五档，且必须都在协议表里。"""
    sample = {
        "自然": affect.neutral(),
        "不悦": _repeat("user_hostile", 4),
        "低落": _dejected(),
        "兴奋": _elated(),
    }
    for expected, state in sample.items():
        assert affect.tone(state) == expected
    assert set(affect.AFFECT_TONES) <= set(models.TTS_TONES)


def test_ui_tone_union_has_new_values() -> None:
    source = (UI / "lib" / "voice" / "controller.ts").read_text(encoding="utf-8")
    match = re.search(r"export type VoiceTone = ([^;]+);", source)
    assert match, "找不到 VoiceTone 定义"
    for tone in models.TTS_TONES:
        assert f'"{tone}"' in match.group(1), f"UI 的 VoiceTone 缺少 {tone}"


def test_ui_settings_dropdown_has_new_keys() -> None:
    source = (UI / "components" / "settings" / "SettingsVoiceTab.tsx").read_text(encoding="utf-8")
    for tone in EMOTION_TONES:
        assert f'"{tone}"' in source, f"设置页语气下拉缺少 {tone}"


def test_every_locale_defines_new_tone_keys() -> None:
    locales = sorted((UI / "i18n" / "locales").glob("*.json"))
    assert locales, "没有找到语言文件"
    for path in locales:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        voice = data.get("settings", {}).get("voice", {})
        for key in ("tone_upset", "tone_low", "tone_excited"):
            assert voice.get(key), f"{path.name} 缺少 settings.voice.{key}"


def test_local_presets_distinguish_negative_tones() -> None:
    """本地引擎没有情绪参数，只能靠语速；三档语速必须彼此不同，否则等于没扩。"""
    speeds = {tone: local_provider.TONE_PRESETS[tone][1] for tone in EMOTION_TONES}
    assert len(set(speeds.values())) == len(EMOTION_TONES)
    assert speeds["低落"] < speeds["不悦"] < local_provider.TONE_PRESETS["自然"][1]
    assert speeds["兴奋"] > local_provider.TONE_PRESETS["自然"][1]


# --- 持久化 -----------------------------------------------------------------


def test_store_round_trip_and_decay(tmp_path: Path) -> None:
    store = AffectStore(tmp_path)
    angry = affect.stimulate(affect.neutral(1000.0), "user_hostile", 1000.0)
    store.save("thread-a", angry)

    assert store.load("thread-a", now=1000.0).tension == angry.tension
    # 半衰期过后应该明显回落，但不是清零
    later = store.load("thread-a", now=1000.0 + affect.HALF_LIFE["tension"])
    assert affect.BASE["tension"] < later.tension < angry.tension


def test_store_isolated_by_thread(tmp_path: Path) -> None:
    store = AffectStore(tmp_path)
    store.save("a", affect.stimulate(affect.neutral(0.0), "user_hostile", 0.0))
    assert store.load("b", now=0.0).tension == affect.BASE["tension"]
    assert store.load("", now=0.0).tension == affect.BASE["tension"]


def test_store_survives_corrupt_file(tmp_path: Path) -> None:
    """情绪文件坏了只能是「这次没情绪」，不能拖垮一轮对话。"""
    store = AffectStore(tmp_path)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text("{ not json", encoding="utf-8")
    assert store.load("a", now=5.0).tension == affect.BASE["tension"]
    store.save("a", affect.neutral(5.0))
    assert store.load("a", now=5.0).tension == affect.BASE["tension"]


def test_store_trims_old_threads(tmp_path: Path) -> None:
    from tlb_agent.voice import affect_store as module

    store = AffectStore(tmp_path)
    for index in range(module.MAX_THREADS + 5):
        store.save(f"t{index}", affect.neutral(float(index)))
    data = json.loads(store.path.read_text(encoding="utf-8"))
    assert len(data["threads"]) == module.MAX_THREADS
    # 最新的保留下来，最老的被裁掉
    assert "t0" not in data["threads"]
    assert f"t{module.MAX_THREADS + 4}" in data["threads"]


# --- 构造特定情绪状态的辅助函数 ----------------------------------------------


def _repeat(event: str, times: int) -> affect.AffectState:
    state = affect.neutral()
    at = 0.0
    for _ in range(times):
        at += 1.0
        state = affect.stimulate(state, event, at)
    return state


def _dejected() -> affect.AffectState:
    """低唤醒负面：亲和被压下去、活力也低（郁闷而不是生气）。"""
    return affect.AffectState(energy=0.16, tension=0.34, warmth=0.18, focus=0.10, at=2.0)


def _elated() -> affect.AffectState:
    state = affect.neutral()
    at = 0.0
    for _ in range(3):
        at += 1.0
        state = affect.stimulate(state, "user_praise", at)
    return state
