"""偏好记忆的行为约束（REQ-EMO-3）。

这里钉的几条都不是实现细节，而是产品承诺：
被骂两次不该变成永久成见、偏好不能影响任务执行、没有成形的偏好不许白占提示词。
"""

from __future__ import annotations

import pytest

from tlb_agent.voice import persona

DAY = 86400.0


def _formed(kind: str = "hostility", times: int = 3, *, start: float = 0.0) -> tuple:
    items: tuple = ()
    for index in range(times):
        items = persona.apply_structural(items, kind, start + index * 0.1)
    return items


def test_blank_starts_empty() -> None:
    assert persona.snapshot(()) == {"items": []}
    assert persona.render((), 0.0) == ""


def test_single_event_is_not_a_preference() -> None:
    """被骂一次只是今天心情不好，不是性格。"""
    items = _formed(times=1)
    assert persona.active(items, 0.0) == ()
    assert persona.render(items, 0.0) == ""


def test_two_events_still_not_formed() -> None:
    """阈值写成 3 就是为了这条：两次不够，别让它记仇。"""
    items = _formed(times=2)
    assert persona.active(items, 0.0) == ()


def test_three_events_become_a_preference() -> None:
    items = _formed(times=3)
    actives = persona.active(items, 0.0)
    assert len(actives) == 1
    assert "具体依据" in actives[0].text
    assert actives[0].hits == 3


def test_render_forbids_touching_execution() -> None:
    """偏好只决定怎么说，不决定做不做——这句必须一直在。"""
    text = persona.render(_formed(), 0.0)
    assert "这不是这轮的心情" in text or "不是这轮的心情" in text
    assert "不改变事实判断、审批与任务执行" in text
    assert "该做的事照做" in text
    # 偏好不能变成温度或行为开关：渲染句里不该出现采样参数。
    assert "temperature" not in text.lower()
    assert "温度" not in text


def test_same_text_merges_instead_of_duplicating() -> None:
    items = persona.note((), "不喜欢被叫外号", 0.0)
    items = persona.note(items, "不喜欢被叫外号", 1.0)
    assert len(items) == 1
    assert items[0].hits == 2
    assert items[0].weight == pytest.approx(2.0)


def test_capacity_is_capped_and_weakest_dropped() -> None:
    items: tuple = ()
    for index in range(persona.MAX_ITEMS + 4):
        items = persona.note(items, f"偏好-{index}", 0.0, weight=1.0 + index)
    assert len(items) == persona.MAX_ITEMS
    texts = {item.text for item in items}
    # 权重最高的必须留下，最弱的被淘汰。
    assert f"偏好-{persona.MAX_ITEMS + 3}" in texts
    assert "偏好-0" not in texts


def test_weight_halves_in_one_half_life() -> None:
    items = persona.note((), "不喜欢被催", 0.0)
    later = persona.decayed(items, persona.HALF_LIFE_DAYS * DAY)
    assert later[0].weight == pytest.approx(0.5, abs=1e-3)


def test_faded_preference_stops_rendering() -> None:
    """三个月不再发生就淡出，不再占提示词。"""
    items = _formed()
    long_after = persona.HALF_LIFE_DAYS * DAY * 6
    assert persona.render(items, long_after) == ""


def test_unknown_kind_is_ignored() -> None:
    assert persona.apply_structural((), "没登记过的刺激", 0.0) == ()


def test_empty_text_is_ignored() -> None:
    assert persona.note((), "   ", 0.0) == ()


def test_render_limits_to_three_items() -> None:
    items: tuple = ()
    for index in range(4):
        for _ in range(3):
            items = persona.note(items, f"偏好-{index}", 0.0)
    text = persona.render(items, 0.0)
    assert text.count("；") <= 2


def test_snapshot_round_trip() -> None:
    items = _formed()
    restored = persona.from_snapshot(persona.snapshot(items))
    assert persona.render(restored, 0.0) == persona.render(items, 0.0)


@pytest.mark.parametrize("bad", [None, {}, {"items": "坏数据"}, {"items": [1, None, {}]}, []])
def test_broken_snapshot_degrades_to_empty(bad: object) -> None:
    assert persona.from_snapshot(bad) == ()



def test_store_round_trip(tmp_path) -> None:
    from tlb_agent.voice.persona_store import PersonaStore

    store = PersonaStore(tmp_path)
    assert store.load() == ()
    items = _formed()
    store.save(items)
    assert persona.render(store.load(), 0.0) == persona.render(items, 0.0)


def test_store_survives_broken_file(tmp_path) -> None:
    """读坏降级为空偏好，且之后还能正常写回——偏好缺一天不该中断对话。"""
    from tlb_agent.voice.persona_store import PersonaStore

    store = PersonaStore(tmp_path)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text("{坏", encoding="utf-8")
    assert store.load() == ()

    store.save(_formed())
    assert persona.active(store.load(), 0.0)
