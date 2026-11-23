"""应用内待办的工具入口。

一个入口覆盖查看与关闭：用户很可能在对话里说「继续处理那 3 个订单」，
处理完就该把待办关掉，而不是让它在列表里继续挂着。
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from tlb_agent.core.inbox.store import InboxValidationError, get_inbox_store


@tool
def manage_inbox(
    action: str = "list",
    item_id: str = "",
    resolution: str = "",
    status: str = "open",
    kind: str = "",
    limit: int = 20,
) -> str:
    """查看与关闭应用内待办（用户需要处理或知晓的事）。

    两类待办，语义不同：
    - action：不处理事情就停在那（日程卡在写操作、审批请求），计入角标。
    - info：知道就行（执行结果、摘要），不计入角标。

    action 取值：
    - list：查看待办（默认只看未处理的；status=all 看全部）
    - resolve：把某条标为已处理（处理完之后调，别让它继续挂着）
    - dismiss：把某条标为忽略（不打算处理）
    - count：只看未处理计数

    用户说「那件事处理好了」「继续那个任务」并完成后，用 resolve 收尾。
    """
    store = get_inbox_store()
    action = (action or "list").strip().lower()

    try:
        if action == "list":
            store.expire_stale()
            items = store.list_items(
                status=status or "open", kind=kind or None, limit=limit
            )
            return json.dumps(
                {"ok": True, "items": items, "counts": store.counts()},
                ensure_ascii=False,
            )

        if action == "count":
            store.expire_stale()
            return json.dumps({"ok": True, "counts": store.counts()}, ensure_ascii=False)

        if action in ("resolve", "dismiss"):
            if not item_id:
                return json.dumps(
                    {"ok": False, "error": "item_id_required"}, ensure_ascii=False
                )
            item = (
                store.resolve(item_id, resolution)
                if action == "resolve"
                else store.dismiss(item_id, resolution)
            )
            if item is None:
                return json.dumps(
                    {"ok": False, "error": "inbox_item_not_found"}, ensure_ascii=False
                )
            return json.dumps({"ok": True, "item": item}, ensure_ascii=False)

        return json.dumps(
            {"ok": False, "error": f"inbox_action_invalid: {action}"}, ensure_ascii=False
        )
    except InboxValidationError as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
