"""语音侧记住自己真正读到过的展示页面状态，用来发现页面被用户直接改动。

展示中的页面是能直接操作的活应用：用户在上面点一下、改一个值，页面的 ``state_seq``
就前进；语音侧不会自动收到通知，只能靠主动读取。这里只保存「语音最近一次读到的
state_seq」，不参与页面状态本身。只要语音还没重读，提醒就一直成立；读到之后自动消失。

键是 ``result_id:revision``，与具体页面类型无关：对局、表单、演示文档、画布一视同仁。
"""
from __future__ import annotations

_SEEN: dict[str, int] = {}


def key(result_id: str, revision: int) -> str:
    return f"{result_id}:{revision}"


def observe(result_id, revision, state_seq) -> None:
    """记下语音真正读到过的状态序号：inspect/act 回执都可能带来更新的。"""
    if not isinstance(result_id, str) or not result_id:
        return
    if not isinstance(revision, int) or isinstance(revision, bool):
        return
    if not isinstance(state_seq, int) or isinstance(state_seq, bool):
        return
    _SEEN[key(result_id, revision)] = state_seq


def changes(views: list[dict], limit: int = 3) -> list[dict]:
    """挑出相对语音上次读到的版本已经前进的页面。

    只有拿到过基线（语音读过这个页面）且 ``state_seq`` 变大才算变化：没有基线时无从
    判断是不是刚打开，宁可交给「先读再答」的通用规则，也不要每轮都报一次噪音。
    """
    changed: list[dict] = []
    for view in views or []:
        result_id = view.get("result_id")
        revision = view.get("revision")
        seq = view.get("state_seq")
        if not isinstance(result_id, str) or not isinstance(revision, int) or not isinstance(seq, int):
            continue
        seen = _SEEN.get(key(result_id, revision))
        if seen is None or seq <= seen:
            continue
        changed.append({**view, "seen_state_seq": seen})
    return changed[:limit]


def clear() -> None:
    """清空进程内记录（测试与重启语义用）。"""
    _SEEN.clear()
