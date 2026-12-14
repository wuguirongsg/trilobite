"""驱动人与智能体共用的那个人机协作浏览器窗口。

这三个工具调用宿主的 `/browser/op` 路由，路由把操作转发给窗口里那台 CEF 浏览器。
工具只有三个，因为页面协议本身只有三种形状：observe 告诉你页面上有什么，
act 改变它或读它的文字，tabs 管理同一窗口里的多个页面。

窗口没打开时自动开窗（`/browser/open`）再重试，这样主智能体、语音机器人和定时任务
都不必先让用户手动点开菜单。能自动做的仅此一件事：**创建**窗口。
门禁仍在宿主侧：用户一旦接管（「我来操作」），开窗和操作都被拒绝。
本文件不得以任何方式重新夺回控制权——交还必须是用户在窗口里的手势。

注入走浏览器自己的输入管线（页面看到 isTrusted=true），不是脚本模拟；
read 是一条固定的有界程序。eval 是唯一的例外：它按调用方给的脚本在页内执行
（用户明确要求先开放、后续可回收），因此只用于读取与页内计算——
点击/输入一律不借 eval，JS 合成的事件会被页面识破（isTrusted=false）。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Literal

from langchain_core.tools import tool

from tlb_agent.core import browser_element_memo, host_client, workspace_context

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
# 单次上传的文件个数与单个文件字节上限，与探针侧的动作契约一致。
MAX_UPLOAD_FILES = 10
MAX_UPLOAD_FILE_BYTES = 25 * 1024 * 1024
# 自动开窗后等页面 attach 的上限（秒）与轮询间隔。
OPEN_WAIT_SECONDS = 20.0
OPEN_POLL_SECONDS = 0.4


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _refusal(message: str) -> str:
    return _dump({"ok": False, "message": message})


def _upload_path(raw: str) -> str | None:
    """Resolve one upload path, keeping relative ones inside the workspace.

    Relative paths are resolved rather than refused: a model forced to spell
    absolute paths guesses at them, and a guessed path either misses or lands on
    a file the user never mentioned.
    """
    text = os.path.expanduser(raw.strip())
    if not text:
        return None
    if not os.path.isabs(text):
        root = workspace_context.workspace_root_or_none()
        if root is None:
            return None
        text = str(Path(root).joinpath(text).resolve())
    return text


def _ensure_ready() -> str | None:
    """确保人机协作浏览器可操作；返回 None 表示可以，否则返回拒绝文本。

    三种状态分开处理：
    - 已打开且控制权在 Agent：直接可用；
    - 已打开但用户接管：拒绝，绝不抢回；
    - 没打开：请求宿主开窗（等价于用户点菜单，只是代为按下），再等页面挂上。
    """
    try:
        state = host_client.browser_state()
    except Exception as error:  # noqa: BLE001
        return f"读取浏览器状态失败：{error}"
    if state.get("attached"):
        if not state.get("agent_may_operate"):
            return "人机协作浏览器已交给你操作，Agent 不再操作页面。"
        return None

    try:
        host_client.browser_open()
    except Exception as error:  # noqa: BLE001
        return f"自动打开人机协作浏览器失败：{error}"

    deadline = time.monotonic() + OPEN_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(OPEN_POLL_SECONDS)
        try:
            state = host_client.browser_state()
        except Exception:  # noqa: BLE001 - 开窗后短暂读不到状态是正常的，继续等
            continue
        if not state.get("attached"):
            continue
        if not state.get("agent_may_operate"):
            return "人机协作浏览器已交给你操作，Agent 不再操作页面。"
        return None
    return (
        "人机协作浏览器窗口已打开，但页面还没挂上"
        f"（等了 {OPEN_WAIT_SECONDS:.0f} 秒）。稍后再调用一次即可。"
    )


def _call(op: dict[str, Any]) -> str:
    try:
        result = host_client.browser_op(op)
    except Exception as error:  # noqa: BLE001 - 任何桥路失败都要如实回给模型
        return _refusal(str(error))
    if not isinstance(result, dict):
        return _refusal("宿主返回了无法识别的浏览器响应。")
    return _dump({"ok": result.get("ok"), "data": result.get("data")})


def _remember_inventory(raw: str) -> None:
    """把本次 observe 的元素清单交给审批侧按 ref 反查名字。

    审批要区分「保存草稿」和「发布」，而 click 只带 ref；这层记忆就是那条线索。
    解析失败不报错——记不住等于不知道，审批仍会照常要人看一眼。
    """
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return
    if not isinstance(payload, dict) or not payload.get("ok"):
        return
    browser_element_memo.remember(payload.get("data"))


@tool
def browser_observe() -> str:
    """读取人机协作浏览器当前页面里页面的元素清单与状态（标题、网址、可操作元素及其 ref）。

    只读。窗口没打开时会自动打开再读；用户已接管时会明确返回失败原因，不会假装成功。
    """
    blocked = _ensure_ready()
    if blocked:
        return _refusal(blocked)
    raw = _call({"kind": "observe"})
    _remember_inventory(raw)
    return raw



@tool
def browser_act(
    action: Literal["click", "type", "scroll", "navigate", "read", "eval", "upload"],
    ref: int | None = None,
    text: str | None = None,
    dy: int | None = None,
    url: str | None = None,
    selector: str | None = None,
    max_chars: int | None = None,
    script: str | None = None,
    files: list[str] | None = None,
) -> str:
    """在人机协作浏览器当前页面上执行一个动作。

    - click：需要 ref（来自 browser_observe）
    - type：需要 ref 与 text；text 末尾加换行表示回车提交
    - scroll：需要 dy（正数向下，单次上限 5000）
    - upload：给页面的文件输入框选文件，需要 ref 与 files（路径列表；绝对路径，
      或当前工作区内的相对路径）。最多 10 个、单个 ≤ 25 MB。宿主会代为作答文件
      选择器，不会弹出系统面板；**上传是否真的发生以返回为准**——ref 不是
      input[type=file]，或选择器没有打开，都会明确报失败。
    - navigate：需要 url（只允许 http/https）
    - read：读取可见文字；可选 selector 与 max_chars，文字在返回的 data.note 里
    - eval：在页内执行给定 script，返回其完成值（可选 max_chars 限制返回长度）。
      **只用于读取与页内计算**；点击/输入一律不要用它——JS 合成的事件会被页面
      识破（isTrusted=false），要用 click/type。用户接管期间、隐私模式下都会被拒。

    动作经浏览器自己的输入管线注入，页面看到 isTrusted=true；不是脚本模拟。
    """
    blocked = _ensure_ready()
    if blocked:
        return _refusal(blocked)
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
    elif action == "upload":
        if not files:
            return _refusal("upload 需要 files：要上传的文件路径列表。")
        if len(files) > MAX_UPLOAD_FILES:
            return _refusal(f"一次最多上传 {MAX_UPLOAD_FILES} 个文件。")
        resolved: list[str] = []
        for raw in files:
            path = _upload_path(raw)
            if path is None:
                return _refusal(f"上传路径必须是绝对路径，或当前工作区内的相对路径：{raw}")
            if not os.path.isfile(path):
                return _refusal(f"找不到要上传的文件（也可能是个目录）：{path}")
            size = os.path.getsize(path)
            if size > MAX_UPLOAD_FILE_BYTES:
                return _refusal(f"单个文件不能超过 25 MB：{path}（{size / 1048576:.1f} MB）")
            resolved.append(path)
        payload["ref"] = ref
        payload["files"] = resolved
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
    """管理人机协作浏览器窗口里的标签页：一个标签是一张独立页面，各自保持登录态。

    跨站流程（例如卖家后台 → 采购站 → ERP）靠它把三个后台同时开着、来回切换，
    不必每次重新登录。页面动作只作用于**当前标签**，不会偷偷操作后台标签。

    - list：列出所有标签（id、标题、网址、是否为当前标签）
    - open：在新标签打开 url（需要 url，只允许 http/https）。新标签会成为当前
      标签，页面可能仍在加载；observe 若报「无元素」稍后再试即可
    - activate：切到某个标签（需要 tab_id）；之后 browser_observe / browser_act
      都作用于它
    - close：关闭某个标签（需要 tab_id）。**标签里没提交的输入会一起消失**，
      关闭前先确认

    窗口没打开时会自动打开；用户已接管（「我来操作」）或隐私模式下，本条会被明确拒绝。
    """
    blocked = _ensure_ready()
    if blocked:
        return _refusal(blocked)

    if action == "list":
        return _call({"kind": "tabs", "action": {"type": "list"}})

    if action == "open":
        if url is None or not url.strip():
            return _refusal("open 需要 url。")
        target = url.strip()
        if not target.startswith(("http://", "https://")):
            return _refusal("只允许 http/https 地址。")
        # 换页之后旧的 ref 指向别的元素，元素名记忆必须作废。
        browser_element_memo.reset()
        return _call({"kind": "tabs", "action": {"type": "open", "url": target}})

    if action in ("activate", "close"):
        if tab_id is None:
            return _refusal(f"{action} 需要 tab_id（先用 list 看有哪些标签）。")
        if tab_id <= 0:
            return _refusal("tab_id 必须是正整数。")
        # 切标签等于换页，元素名记忆一并作废。
        browser_element_memo.reset()
        return _call({"kind": "tabs", "action": {"type": action, "id": tab_id}})

    return _refusal("action 只能是 list / open / activate / close。")