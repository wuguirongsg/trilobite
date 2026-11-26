"""提交流程：把一句话交给某个会话，只等「已受理」，不等回复。

与 `agent_control` 分开是刻意的：控制类动作只改界面状态（选择、档位、草稿），
这条会**真的发起一轮 run**，权限与审计粒度不同，混在一个工具里会让人分不清
「改草稿」和「发出去」的边界。

**这里绝不等这一轮的终态。** 调用发生在某一轮对话之内；如果等新 run 跑完，
而新 run 又落在同一会话上，两边就会互相等待——工具在等回复，回复要等这一轮结束，
这一轮卡在工具上。所以回执里只有「已提交 / 已排队」，没有回复内容。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from tlb_agent.tools.app_control import _build_action, submit_and_wait

# 单条消息上限：不是防大文件（附件走 agent_control 的 add_attachment），
# 是防一次动作把整段会话灌进另一个会话。
MAX_SUBMIT_CHARS = 32_000


def _rejected(summary: str) -> str:
    return json.dumps(
        {"ok": False, "status": "rejected", "code": "invalid_args", "summary": summary},
        ensure_ascii=False,
    )


@tool
def agent_submit(text: str, conversation_id: str | None = None) -> str:
    """把一条消息提交给 Agent 页的某个会话。

    Args:
        text: 要发送的消息正文。
        conversation_id: 目标会话；省略表示当前选中的会话。

    回执的 status 有两种成功形态：started（已开始生成）与 queued（该会话正在运行，
    消息进入待发队列）。**两种都只代表已受理**，不代表已经有回复。

    提交后不要等待、轮询或再次查询回复内容：这条调用本身就在某一轮对话里，
    等待会和正在跑的那一轮互相阻塞。回复由界面在该会话里继续呈现。
    """
    body = (text or "").strip()
    if not body:
        return _rejected("text 不能为空")
    if len(body) > MAX_SUBMIT_CHARS:
        return _rejected(f"text 过长（{len(body)} 字符，上限 {MAX_SUBMIT_CHARS}）")

    args: dict[str, Any] = {"text": body}
    target = (conversation_id or "").strip()
    if target:
        args["conversation_id"] = target

    reason = "用户要求把消息发给 Agent 会话" + (f"（{target}）" if target else "")
    built, id_source = _build_action("agent.submit", args, reason)
    return submit_and_wait(built, id_source)
