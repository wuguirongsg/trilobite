"""驱动用户正在看的那个浏览器窗口。

这两个工具调用宿主的 `/browser/op` 路由，路由把操作转发给窗口里那台 CEF 浏览器。
工具只有两个，因为页面协议本身只有两种形状：observe 告诉你页面上有什么，
act 改变它或读它的文字。

门禁不在这里：浏览器没打开、或用户已经接管（「我来操作」）时，宿主会明确拒绝。
本文件不得以任何方式重新夺回控制权——交还必须是用户在窗口里的手势。

注入走浏览器自己的输入管线（页面看到 isTrusted=true），不是脚本模拟；
read 是一条固定的有界程序。eval 是唯一的例外：它按调用方给的脚本在页内执行
（用户明确要求先开放、后续可回收），因此只用于读取与页内计算——
点击/输入一律不借 eval，JS 合成的事件会被页面识破（isTrusted=false）。
"""

from __future__ import annotations

import json
from typing import Any, Literal

from langchain_core.tools import tool

from tlb_agent.core import host_client

# 单次读取返回给模型的字符上限（宿主侧另有更小默认值）。
MAX_TEXT_CHARS = 20_000
# 单次输入文本上限，与探针侧的动作契约一致。
MAX_TYPE_CHARS = 2_000
# 单次滚动上限（像素）。
MAX_SCROLL = 5_000
# 单次 eval 脚本字符上限，与探针侧的动作契约一致。
MAX_SCRIPT_CHARS = 4_000
# 标签数量上限，与探针侧一致。
MAX_TABS = 12


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _refusal(message: str) -> str:
    return _dump({"ok": False, "message": message})


def _call(op: dict[str, Any]) -> str:
    try:
        result = host_client.browser_op(op)
    except Exception as error:  # noqa: BLE001 - 任何桥路失败都要如实回给模型
        return _refusal(str(error))
    if not isinstance(result, dict):
        return _refusal("宿主返回了无法识别的浏览器响应。")
    return _dump({"ok": result.get("ok"), "data": result.get("data")})


@tool
def browser_observe() -> str:
    """读取当前浏览器窗口里页面的元素清单与状态（标题、网址、可操作元素及其 ref）。

    只读。浏览器未打开、或控制权在你手里时会明确返回失败原因，不会假装成功。
    """
    try:
        state = host_client.browser_state()
    except Exception as error:  # noqa: BLE001
        return _refusal(str(error))
    if not state.get("attached"):
        return _refusal("浏览器未打开：请先在应用里打开浏览器窗口。")
    if not state.get("agent_may_operate"):
        return _refusal("已交给你操作，Agent 不再操作页面。")
    return _call({"kind": "observe"})


@tool
def browser_act(
    action: Literal["click", "type", "scroll", "navigate", "read", "eval"],
    ref: int | None = None,
    text: str | None = None,
    dy: int | None = None,
    url: str | None = None,
    selector: str | None = None,
    max_chars: int | None = None,
    script: str | None = None,
) -> str:
    """在当前浏览器窗口的页面上执行一个动作。

    - click：需要 ref（来自 browser_observe）
    - type：需要 ref 与 text；text 末尾加换行表示回车提交
    - scroll：需要 dy（正数向下，单次上限 5000）
    - navigate：需要 url（只允许 http/https）
    - read：读取可见文字；可选 selector 与 max_chars，文字在返回的 data.note 里
    - eval：在页内执行给定 script，返回其完成值（可选 max_chars 限制返回长度）。
      **只用于读取与页内计算**；点击/输入一律不要用它——JS 合成的事件会被页面
      识破（isTrusted=false），要用 click/type。用户接管期间、隐私模式下都会被拒。

    动作经浏览器自己的输入管线注入，页面看到 isTrusted=true；不是脚本模拟。
    """
    # eval 在探针里是独立的 op 种类，不走 CDP 输入派发那条路（它要回渲染进程）。
    if action == "eval":
        if not script:
            return _refusal("eval 需要 script。")
        if len(script) > MAX_SCRIPT_CHARS:
            return _refusal(f"脚本过长（上限 {MAX_SCRIPT_CHARS} 字符）。")
        op: dict[str, Any] = {"kind": "eval", "script": script}
        if max_chars is not None:
            if not 1 <= max_chars <= MAX_TEXT_CHARS:
                return _refusal(f"返回长度无效（1..{MAX_TEXT_CHARS}）。")
            op["max_chars"] = max_chars
        return _call(op)

    payload: dict[str, Any] = {"type": action}
    if action == "click":
        payload["ref"] = ref
    elif action == "type":
        payload["ref"] = ref
        payload["text"] = text
    elif action == "scroll":
        payload["dy"] = dy
    elif action == "navigate":
        payload["url"] = url
    elif action == "read":
        if selector is not None:
            payload["selector"] = selector
        if max_chars is not None:
            payload["max_chars"] = max_chars

    missing = [key for key, value in payload.items() if value is None]
    if missing:
        return _refusal(f"缺少参数：{', '.join(missing)}")
    if action == "type":
        assert isinstance(text, str)
        if not text or len(text) > MAX_TYPE_CHARS:
            return _refusal(f"输入文本为空或过长（上限 {MAX_TYPE_CHARS} 字）。")
    if action == "scroll":
        assert isinstance(dy, int)
        if dy == 0 or abs(dy) > MAX_SCROLL:
            return _refusal(f"滚动距离无效（上限 {MAX_SCROLL} 像素）。")
    if action == "read" and max_chars is not None and not 1 <= max_chars <= MAX_TEXT_CHARS:
        return _refusal(f"读取长度无效（1..{MAX_TEXT_CHARS}）。")

    return _call({"kind": "act", "action": payload})



@tool
def browser_tabs(
    action: Literal["list", "open", "activate", "close"],
    url: str | None = None,
    tab_id: int | None = None,
) -> str:
    """管理浏览器窗口里的标签页：一个标签是一张独立页面，各自保持登录态。

    跨站流程（例如卖家后台 → 采购站 → ERP）靠它把三个后台同时开着、来回切换，
    不必每次重新登录。页面动作只作用于**当前标签**，不会偷偷操作后台标签。

    - list：列出所有标签（id、标题、网址、是否为当前标签）
    - open：在新标签打开 url（需要 url，只允许 http/https）。新标签会成为当前
      标签，页面可能仍在加载；observe 若报「无元素」稍后再试即可
    - activate：切到某个标签（需要 tab_id）；之后 browser_observe / browser_act
      都作用于它
    - close：关闭某个标签（需要 tab_id）。**标签里没提交的输入会一起消失**，
      关闭前先确认

    浏览器未打开、用户已接管（「我来操作」）或隐私模式下，本条会被明确拒绝。
    """
    if action == "list":
        return _call({"kind": "tabs", "action": {"type": "list"}})

    if action == "open":
        if url is None or not url.strip():
            return _refusal("open 需要 url。")
        target = url.strip()
        if not target.startswith(("http://", "https://")):
            return _refusal("只允许 http/https 地址。")
        return _call({"kind": "tabs", "action": {"type": "open", "url": target}})

    if action in ("activate", "close"):
        if tab_id is None:
            return _refusal(f"{action} 需要 tab_id（先用 list 看有哪些标签）。")
        if tab_id <= 0:
            return _refusal("tab_id 必须是正整数。")
        return _call({"kind": "tabs", "action": {"type": action, "id": tab_id}})

    return _refusal("action 只能是 list / open / activate / close。")