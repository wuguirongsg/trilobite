"""设置控制：读当前值、暂存草稿、提交保存（S5，设计 9.1–9.4）。

和 `document_control` 一样走应用动作账本，而不是直接调 Host 命令：
设置的真实值在界面的 store 里（主题/语言在 localStorage、LLM profile 在 Host），
只有界面自己能同时读写两边并保证「暂存值」与「已生效值」不混淆。

**stage 不生效。** 它只登记草稿；commit 才把草稿应用到真配置。所以在 commit
返回 `status=completed` 之前，不得对用户说「已经改好了」。全局激活与 sidecar
重启不在本工具范围内：`activate` 这类字段会被直接拒绝，回执里说明该由用户在
设置页完成，而不是假装切换成功。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from tlb_agent.tools.app_control import _build_action, submit_and_wait


def _rejected(summary: str) -> str:
    return json.dumps(
        {"ok": False, "status": "rejected", "code": "invalid_args", "summary": summary},
        ensure_ascii=False,
    )


@tool
def settings_control(
    action: str = "read",
    section: str = "",
    changes: dict[str, Any] | None = None,
    draft_id: str = "",
    draft_revision: int | None = None,
) -> str:
    """读取、暂存或提交设置项。

    action：
      - read：读取该 section 的当前值与配置版本（configRevision）
      - stage：把 changes 写进草稿，**不生效**；返回 draftId 与 revision
      - commit：按 draftId 提交草稿，才真正保存；冲突时返回 revision_conflict
      - discard：丢弃草稿，不改动任何配置
      - activate：对 llm_profile 请求全局激活（会重启 sidecar）。由你发起时一律返回
        busy——重启会中断当前这一轮，这条路由用户自己在设置页完成

    section 目前只支持：
      - appearance：theme（light/dark/cyberpunk/glass/system/custom）、locale
      - llm_profile：model、reasoningEffort、maxOutputTokens、temperature、
        contextWindowTokens（commit 只保存，不激活）

    changes 是字段到值的对象，例如 {"theme": "dark"}。未登记的字段会被拒绝并
    说明该组支持哪些字段；activate / restart / apiKey 属于激活、重启与凭据范畴，
    不在 changes 里传，保存后由用户在设置页完成。
    """
    kind = (action or "read").strip()
    if not section:
        return _rejected("需要 section，例如 appearance 或 llm_profile")

    args: dict[str, Any] = {"section": section}
    if kind == "read":
        pass
    elif kind == "stage":
        if not changes:
            return _rejected("stage 需要 changes，例如 {\"theme\": \"dark\"}")
        args["changes"] = changes
        if draft_id:
            args["draftId"] = draft_id
    elif kind == "commit":
        if not draft_id:
            return _rejected("commit 需要 draftId，取自 stage 的回执")
        args["draftId"] = draft_id
        if draft_revision is not None:
            args["draftRevision"] = draft_revision
    elif kind == "discard":
        if draft_id:
            args["draftId"] = draft_id
    elif kind == "activate":
        if section != "llm_profile":
            return _rejected("只有 llm_profile 支持全局激活；主题与语言本来就是即时生效")
    else:
        return _rejected(f"未知 action {action}；可用 read / stage / commit / discard / activate")

    action_body, id_source = _build_action(
        f"settings.{kind}", args, f"settings {kind} {section}"
    )
    return submit_and_wait(action_body, id_source)
