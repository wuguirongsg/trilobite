"""记住最近一次页面清单里「哪个 ref 是什么按钮」。

审批要区分「保存草稿」和「发布」，可 ``browser_act.click`` 只带 ``ref``（元素
编号），不带按钮文字——同一个 click 在参数层完全同形。宿主自己的操作日志
（``src-tauri/src/browser_chat.rs`` 的 ``describe_action``）解决方式一样：拿
``observe`` 清单按 ref 反查 ``name``。这里做同一件事，只是记在 sidecar 侧，
好让 ``approval_rules`` 判断要不要打扰用户时能看到它。

约束：

- 只在内存里、不落盘：这是当前页面的瞬时状态，不是需要留存的事实；
- 按页面 URL 隔离：切页之后旧 ref 指向别的元素，必须整批失效；
- 带 TTL：页面会自己重渲染，ref 迟早失真，过期就当作不知道；
- 查不到返回空串，绝不猜——审批拿不到名字时按「不知道」处理（仍然要审）。
"""

from __future__ import annotations

import threading
import time
from typing import Any

#: 一份清单能信多久。页面重渲染不会通知我们，超过这个时间的 ref 一律作废。
MEMO_TTL_SECONDS = 600.0

_lock = threading.Lock()
_url: str = ""
_elements: dict[int, str] = {}
_stamp: float = 0.0


def _element_ref(item: Any) -> int | None:
    """元素编号必须是真整数；bool 是 int 的子类，要排除掉。"""
    if not isinstance(item, dict):
        return None
    ref = item.get("ref")
    if isinstance(ref, bool) or not isinstance(ref, int):
        return None
    return ref


def remember(data: Any) -> None:
    """把一次 ``observe`` 返回的元素清单记下来；结构不认识就整批作废。"""
    global _url, _elements, _stamp
    if not isinstance(data, dict):
        return
    raw_elements = data.get("elements")
    if not isinstance(raw_elements, list):
        return
    url = str(data.get("url") or "").strip()
    mapping: dict[int, str] = {}
    for item in raw_elements:
        ref = _element_ref(item)
        if ref is None:
            continue
        name = str(item.get("name") or "").strip()
        if name:
            mapping[ref] = name
    with _lock:
        # 同一页面重复 observe 时宿主可能不再带 url，沿用上一次的，避免自相矛盾。
        _url = url or _url
        _elements = mapping
        _stamp = time.monotonic()


def lookup(ref: Any) -> str:
    """按 ref 取回元素文字；不知道就返回空串（调用方必须按「不知道」处理）。"""
    if isinstance(ref, bool) or not isinstance(ref, int):
        return ""
    with _lock:
        if not _elements:
            return ""
        if time.monotonic() - _stamp > MEMO_TTL_SECONDS:
            return ""
        return _elements.get(ref, "")


def current_url() -> str:
    """记录所属的页面地址，仅用于诊断与测试。"""
    with _lock:
        return _url


def reset() -> None:
    """清空（测试与切页用）。"""
    global _url, _elements, _stamp
    with _lock:
        _url = ""
        _elements = {}
        _stamp = 0.0
