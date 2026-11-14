"""文档控制：翻页与放映。

存在的理由很具体：应用内翻页/放映本来有公开控制面（`applyViewState` 到页确认、
放映视图），但如果没有对应工具，模型只会去用桌面自动化（拿 PID、AX 遍历、模拟按键），
一次往返接近一秒，还要靠元素树变化猜结果。这个工具把动作收敛回应用自己的通道。

动作走与导航同一条 v1 动作链路，因此同样有 actionId、幂等键与意图落盘。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from tlb_agent.tools.app_control import _build_action, submit_and_wait

DOCUMENT_ACTIONS = ("show_page", "present", "exit_present", "next", "prev")

_ACTION_LABELS = {
    "show_page": "跳到指定页",
    "present": "进入放映",
    "exit_present": "退出放映",
    "next": "放映下一页",
    "prev": "放映上一页",
}


def _invalid(summary: str) -> str:
    return json.dumps(
        {"ok": False, "status": "rejected", "code": "invalid_args", "summary": summary},
        ensure_ascii=False,
    )


@tool
def document_control(
    action: str = "show_page",
    page: int | None = None,
    include_text: bool = True,
) -> str:
    """控制当前打开文档的翻页与放映。

    action：
      - show_page：跳到第 page 页（page 必填，从 1 开始）
      - present：进入全屏放映，可从 page 开始（省略则从当前页）
      - exit_present：退出放映
      - next / prev：前进/后退一页（放映中由放映视图执行）

    include_text：show_page / next / prev 默认带上该页文本（result.pageText，
    过长会截断并置 pageTextTruncated）。这样翻完可以直接讲，不必再读一遍整个文件。
    回执里出现 pageTextUnavailable 表示该格式不提供页级文本（例如表格、扫描件），
    **不代表这一页是空的**。

    返回 JSON：status=completed 表示界面已确认到页（含 page）；
    status=accepted 表示放映类请求已送达、页号由界面确认，不代表已经到页；
    executionKnown=false 时必须按同一 actionId 查询，不要重发。
    只对分页文档有效：表格（xlsx/csv）没有页概念，会返回 unsupported。

    应用内翻页与放映一律用本工具，不要用屏幕点击、按键模拟或 AX 遍历。
    """
    if action not in DOCUMENT_ACTIONS:
        return _invalid(
            f"未知 action：{action}；可用 {' / '.join(DOCUMENT_ACTIONS)}"
        )
    if action == "show_page" and page is None:
        return _invalid("show_page 必须给 page（从 1 开始）")
    if page is not None and page < 1:
        return _invalid("page 必须是从 1 开始的正整数")

    args: dict[str, Any] = {"action": action}
    if page is not None:
        args["page"] = int(page)
    # 只有翻页类动作会用到；显式带上让界面知道要不要额外取文本。
    if action in ("show_page", "next", "prev"):
        args["include_text"] = bool(include_text)

    intent = _ACTION_LABELS.get(action, action)
    reason = f"用户要求{intent}" + (f"（第 {page} 页）" if page is not None else "")
    built, id_source = _build_action("document.control", args, reason)
    return submit_and_wait(built, id_source)
