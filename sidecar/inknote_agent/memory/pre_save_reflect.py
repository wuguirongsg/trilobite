"""保存前轻量闸：仅拦截空标题/空正文（不再承担「任务反思」）。"""

from __future__ import annotations

from typing import Any


def pre_save_check(
    *,
    title: str = "",
    content: str = "",
    enabled: bool = True,
) -> dict[str, Any]:
    """返回 {ok, issues, message}。ok=False 时应阻止落盘并提示模型补充。"""
    if not enabled:
        return {"ok": True, "issues": [], "message": ""}

    issues: list[str] = []
    body = (content or "").strip()
    ttl = (title or "").strip()

    if not ttl:
        issues.append("缺少标题")
    if not body:
        issues.append("正文为空")

    if not issues:
        return {"ok": True, "issues": [], "message": "落盘检查通过"}

    msg = (
        "【落盘检查未通过，尚未保存】问题："
        + "；".join(issues)
        + "。请补全标题与正文后再调用 create_note/edit_note。"
    )
    return {"ok": False, "issues": issues, "message": msg}
