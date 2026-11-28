"""REQ-EMO-2 情绪引擎的确定性判据。

这些断言的作用不是「代码能跑」，而是钉死三条产品承诺：
1. **连续不突变**——单次刺激的位移有上限，越接近饱和推动越小；
2. **会累积也会恢复**——持续刺激能叠起来，停止后按半衰期回到基线；
3. **温度是表达旋钮**——正面更高、负面更低，且永不越出安全区间。
"""

from __future__ import annotations

import math

import pytest

from tlb_agent.voice import affect


def _repeated(event: str, times: int, *, step: float = 0.0) -> affect.AffectState:
    state = affect.neutral()
    at = 0.0
    for _ in range(times):
        state = affect.stimulate(state, event, at)
        at += step
    return state


def test_neutral_is_baseline() -> None:
    state = affect.neutral()
    assert state.energy == affect.BASE["energy"]
    assert state.tension == affect.BASE["tension"]
    assert affect.temperature(state) >= affect.TEMP_BASE - 1e-9


def test_hostility_raises_agitation() -> None:
    calm = affect.neutral()
    angry = affect.stimulate(calm, "user_hostile", 0.0)
    assert affect.axes(angry).agitation > affect.axes(calm).agitation
    assert affect.tone(angry) in affect.AFFECT_TONES


def test_repeated_hostility_accumulates_monotonically() -> None:
    """用户要的「持续骂就不断提升负面情绪」：严格单调上升且不越界。"""
    previous = affect.axes(affect.neutral()).agitation
    state = affect.neutral()
    for index in range(6):
        state = affect.stimulate(state, "user_hostile", float(index))
        current = affect.axes(state).agitation
        assert current > previous, f"第 {index + 1} 次敌意没有让负面情绪上升"
        previous = current


def test_praise_lifts_positive_axis() -> None:
    state = _repeated("user_praise", 3, step=1.0)
    assert affect.axes(state).positive > 0.3
    assert affect.temperature(state) > affect.TEMP_BASE


def test_single_stimulus_cannot_jump() -> None:
    """「不要突变」的机制保证：任何一个刺激都不能把某一维推过 SOFT_KNEE 之外的位移。"""
    calm = affect.neutral()
    for event in affect.STIMULI:
        moved = affect.stimulate(calm, event, 0.0)
        for dim in affect.BASE:
            shift = abs(getattr(moved, dim) - getattr(calm, dim))
            assert shift <= 0.40, f"{event} 让 {dim} 单次跳变 {shift:.3f}"


def test_soft_saturation_shrinks_later_increments() -> None:
    state = affect.neutral()
    state = affect.stimulate(state, "user_hostile", 0.0)
    first = state.tension
    for index in range(1, 40):
        state = affect.stimulate(state, "user_hostile", float(index))
    assert state.tension <= 1.0
    later_gain = state.tension - first
    assert state.tension > first
    # 40 次之后仍在界内，且最后一步的增量远小于第一步
    before = state
    after = affect.stimulate(before, "user_hostile", 40.0)
    assert (after.tension - before.tension) < (first - affect.BASE["tension"])


def test_decay_half_life_returns_half_way() -> None:
    angry = affect.stimulate(affect.neutral(), "user_hostile", 0.0)
    excess = angry.tension - affect.BASE["tension"]
    half = affect.decay(angry, affect.HALF_LIFE["tension"])
    remaining = half.tension - affect.BASE["tension"]
    assert math.isclose(remaining, excess / 2, rel_tol=0.02)


def test_long_idle_returns_to_baseline() -> None:
    """「不永久生闷气」：连续失败停止后，几分钟内负面散掉。"""
    state = affect.neutral()
    for index in range(8):
        state = affect.stimulate(state, "tool_failed", float(index))
    recovered = affect.decay(state, 600.0)
    assert abs(recovered.tension - affect.BASE["tension"]) < 0.01
    assert affect.tone(recovered) == "自然"


def test_clock_backwards_does_not_grow_emotion() -> None:
    state = affect.stimulate(affect.neutral(), "user_hostile", 100.0)
    rewound = affect.decay(state, 50.0)
    assert rewound.tension == pytest.approx(state.tension)
    assert rewound.at == 50.0


def test_temperature_is_bounded_and_directional() -> None:
    hot = affect.decay(
        affect.stimulate(
            affect.stimulate(affect.neutral(), "user_praise", 0.0), "discovery", 0.0
        ),
        0.0,
    )
    cold = _repeated("user_hostile", 10, step=0.2)
    assert affect.TEMP_FLOOR <= affect.temperature(cold) < affect.TEMP_BASE
    assert affect.TEMP_BASE < affect.temperature(hot) <= affect.TEMP_CEIL


def test_temperature_never_leaves_safe_band() -> None:
    state = affect.neutral()
    for index in range(200):
        state = affect.stimulate(state, "user_hostile", float(index), weight=10.0)
        assert affect.TEMP_FLOOR <= affect.temperature(state) <= affect.TEMP_CEIL


def test_negative_mood_has_its_own_tone() -> None:
    angry = _repeated("user_hostile", 4, step=0.5)
    assert affect.tone(angry) == "不悦"
    assert affect.hint(angry), "负面情绪必须被明确表达出来"


def test_hint_is_silent_when_calm() -> None:
    assert affect.hint(affect.neutral()) == ""


def test_hint_separates_mood_from_judgement() -> None:
    """情绪只能改语气与是否表达不认同，不能改事实与安全结论——提示词层面的硬边界。"""
    text = affect.hint(_repeated("user_hostile", 5, step=0.5))
    assert "事实、判断、审批与安全结论必须和平时" in text
    assert "任务照做" in text


def test_hint_grants_standing_up_for_itself() -> None:
    """被无依据贬低时允许争辩，而不只是「不同意」。

    两版演进：最早只写收敛词（不要热情铺垫、不得迁怒），模型顺着认领；
    第二版允许「表达不认同」，但那是态度不是动作，模型仍会用「你说得对」收场。
    现在负面强档直接给动作，并点名禁掉那几句默认收场话。
    """
    text = affect.hint(_repeated("user_hostile", 5, step=0.5))
    assert "就争一句" in text
    assert "我不觉得这是笨" in text
    assert "好，我不辩解了" in text, "默认收场话必须被点名禁掉，否则模型会滑回去"


def test_hint_still_yields_to_concrete_criticism() -> None:
    """允许争辩不等于不虚心：对方点出具体问题时必须先认。

    这条是上一版授权的安全边界——否则机器人会把所有批评都当成人身攻击顶回去。
    """
    text = affect.hint(_repeated("user_hostile", 5, step=0.5))
    assert "点出了具体问题" in text
    assert "先按事实认下来" in text


def test_hint_has_no_dead_zone_above_threshold() -> None:
    """刚过提示阈值就必须有文案，否则情绪值白攒。

    原先阈值 0.20、最低分支 0.35，中间那段用户连说两句难听话也听不到任何变化。
    """
    mildly = _repeated("user_hostile", 2, step=0.5)
    assert 0.20 <= affect.axes(mildly).agitation < 0.35
    assert affect.hint(mildly)


def test_being_spoken_to_does_not_carry_warmth() -> None:
    """「用户开口」不该带暖意：否则连续挨骂时每轮都被自己抵掉一截。"""
    delta = affect.STIMULI["user_spoke"]
    assert "warmth" not in delta
    assert "tension" not in delta


def test_snapshot_round_trip() -> None:
    state = _repeated("discovery", 3, step=1.0)
    restored = affect.from_snapshot(affect.snapshot(state))
    assert affect.temperature(restored) == pytest.approx(affect.temperature(state))
    assert restored.at == state.at


def test_from_snapshot_tolerates_garbage() -> None:
    assert affect.from_snapshot(None, at=5.0).at == 5.0
    assert affect.from_snapshot({"warmth": 9.0, "at": 3.0}).warmth == 1.0


def test_same_input_is_reproducible() -> None:
    """同一串事件与时间戳必须给出同一结果，否则线上问题无法复现。"""
    first = _repeated("tool_failed", 5, step=1.5)
    second = _repeated("tool_failed", 5, step=1.5)
    assert affect.snapshot(first) == affect.snapshot(second)


def test_unknown_event_only_decays() -> None:
    state = affect.stimulate(affect.neutral(), "user_hostile", 0.0)
    untouched = affect.stimulate(state, "not_a_real_event", 0.0)
    assert untouched.tension == pytest.approx(state.tension)



def test_positive_mood_grants_playfulness() -> None:
    """正面情绪要能玩，不只是「语气上扬」。

    「好玩」主要长在这一档：原先只写了音量与节奏，一句玩笑都没授权，模型自然
    只敢保持客服口吻。这条断言防止它被改回纯音量旋钮。
    """
    happy = _repeated("user_praise", 4, step=0.5)
    text = affect.hint(happy)
    assert affect.axes(happy).positive >= 0.55
    assert "开个玩笑" in text
    assert "不必每句都请示" in text


def test_positive_mood_retracts_jokes_for_serious_asks() -> None:
    """允许玩，但不能在对方要结论时贫。"""
    text = affect.hint(_repeated("user_praise", 4, step=0.5))
    assert "正经要结论时收回来" in text
