"""语音伙伴的偏好记忆：让它有稳定立场，而不是每轮重演（REQ-EMO-3）。

**为什么和 affect 分开。** 情绪是「此刻什么感觉」——半衰期几十秒，被骂一句会烦，
停一会儿就散了。偏好是「我一直不喜欢什么」——以天计，跨会话存活。混在一起会
出两种坏结果：要么情绪被永久固化变成记仇，要么偏好被衰减掉退回成没性格。

**两条形成路径。** 一是「反复发生」：同一类真实刺激累积到阈值才落成一条偏好，
不用额外模型调用；二是「显式表态」，由上层把模型自己说的话写进来。前者保证
性格是被经历塑造的，而不是提示词里硬安的人设。

**刻意不做的事。** 偏好只决定「怎么说、愿不愿多说」，不决定「做不做」，也不改变
事实判断、审批与安全结论。这条不是洁癖：一旦偏好能影响执行，它就从人格变成了
不可靠。所以本模块**不提供**任何温度或行为开关的出口，只渲染一句话进 system。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final, Iterable

#: 条目上限。性格要能被记住，但不能无限膨胀成一本控诉录。
MAX_ITEMS: Final = 12
#: 渲染进 system 的上限。提示词里塞十条偏好就不是性格，是设定集。
RENDER_LIMIT: Final = 3
#: 同一件事要反复多少次才算「形成了偏好」。
#: 3 次是刻意选的：被骂两次只该是今天心情不好，不该变成永久的成见。
ACTIVATION_HITS: Final = 3
#: 权重半衰期（天）。一个月没再触发就淡出一半——性格要稳，但不该刻在石头上。
HALF_LIFE_DAYS: Final = 30.0
#: 权重低于这个值视为已经淡忘，不再渲染。
FADE_FLOOR: Final = 0.5
_SECONDS_PER_DAY: Final = 86400.0


@dataclass(frozen=True, slots=True)
class Preference:
    """一条偏好。weight 才是「有多在意」，hits 是「发生过几次」。"""

    text: str
    hits: int = 1
    weight: float = 1.0
    at: float = 0.0


#: 反复出现的刺激 → 它会形成的偏好。
#: 措辞一律指向「这件事怎么做」，不指向「你这个人怎么样」：用户骂两句，
#: 该形成的是「我要具体的意见」，不是「我讨厌你」。
STRUCTURAL: Final[dict[str, str]] = {
    "hostility": "不喜欢没有具体依据的贬低，更接受直接指出哪一步不对",
    "interrupted": "不喜欢话说到一半被打断，希望让人讲完",
    "praise_concrete": "喜欢具体的表扬，比如哪一句说得好，而不是笼统的好评",
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def decayed(items: Iterable[Preference], now: float) -> tuple[Preference, ...]:
    """把权重推进到 now。返回新元组，并已把 at 更新为 now（衰减不重复计）。"""
    out: list[Preference] = []
    for item in items:
        days = max(0.0, (now - item.at) / _SECONDS_PER_DAY)
        weight = item.weight * (0.5 ** (days / HALF_LIFE_DAYS))
        out.append(replace(item, weight=round(weight, 4), at=now))
    return tuple(out)


def note(
    items: Iterable[Preference],
    text: str,
    now: float,
    *,
    weight: float = 1.0,
) -> tuple[Preference, ...]:
    """记一条偏好：同文本合并累加，否则新增，最后按权重裁剪到上限。"""
    text = str(text or "").strip()
    if not text:
        return tuple(items)

    current = decayed(items, now)
    merged: list[Preference] = []
    hit = False
    for item in current:
        if not hit and item.text == text:
            merged.append(
                replace(
                    item,
                    hits=item.hits + 1,
                    # 同类事件反复发生会加深，但设上限：一件小事被提五十次
                    # 也不该压过真正长期的不喜欢。
                    weight=round(min(8.0, item.weight + weight), 4),
                )
            )
            hit = True
        else:
            merged.append(item)
    if not hit:
        merged.append(Preference(text=text[:120], hits=1, weight=weight, at=now))

    merged.sort(key=lambda entry: (entry.weight, entry.hits), reverse=True)
    return tuple(merged[:MAX_ITEMS])


def apply_structural(
    items: Iterable[Preference],
    kind: str,
    now: float,
    *,
    weight: float = 1.0,
) -> tuple[Preference, ...]:
    """把一次真实刺激记到对应的结构性偏好上。未登记的 kind 直接忽略。"""
    text = STRUCTURAL.get(kind)
    if not text:
        return tuple(items)
    return note(items, text, now, weight=weight)


def active(items: Iterable[Preference], now: float) -> tuple[Preference, ...]:
    """已经「形成」的偏好：命中够多、权重还在。"""
    return tuple(
        item for item in decayed(items, now)
        if item.hits >= ACTIVATION_HITS and item.weight >= FADE_FLOOR
    )


def render(items: Iterable[Preference], now: float) -> str:
    """渲染成一句 system 提示。没有成形偏好时返回空串，不占提示词预算。"""
    picked = active(items, now)[:RENDER_LIMIT]
    if not picked:
        return ""
    body = "；".join(item.text for item in picked)
    return (
        f"你的偏好（长期形成的，不是这轮的心情）：{body}。"
        "偏好只影响你怎么说、愿不愿意多说，不改变事实判断、审批与任务执行："
        "该做的事照做，可以嘴上不情愿。"
    )


def snapshot(items: Iterable[Preference]) -> dict:
    return {
        "items": [
            {"text": item.text, "hits": item.hits, "weight": item.weight, "at": item.at}
            for item in items
        ]
    }


def from_snapshot(data: object) -> tuple[Preference, ...]:
    """从落盘数据恢复。坏数据一律降级为空偏好，不抛异常。"""
    if not isinstance(data, dict):
        return ()
    raw = data.get("items")
    if not isinstance(raw, list):
        return ()

    out: list[Preference] = []
    for entry in raw[:MAX_ITEMS]:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "").strip()
        if not text:
            continue
        try:
            hits = max(1, int(entry.get("hits") or 1))
            weight = _clamp(float(entry.get("weight") or 1.0), 0.0, 8.0)
            at = float(entry.get("at") or 0.0)
        except (TypeError, ValueError):
            continue
        out.append(Preference(text=text[:120], hits=hits, weight=weight, at=at))
    return tuple(out)
