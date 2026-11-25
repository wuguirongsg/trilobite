"""会话控制：切换选中会话、设定会话模型与思考档位、增删草稿附件。

边界刻意只到「选择、配置与草稿附件」：提交消息属于 S4（受理与队列），涉及自等待、
草稿清理与待发队列消费，风险比改选择高一个量级，混进来会让这段的失败原因无法区分。

档位合法性由下游真实能力决定（Provider 的 efforts 列表），不是我们这边的枚举——
模型不支持就拒绝并列出可选值，绝不静默降档。

附件只接受**工作区相对路径**：绝对路径会把整个文件系统变成可读区，而这条通道由模型触发。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from tlb_agent.tools.app_control import _build_action, submit_and_wait

AGENT_ACTIONS = (
    "select_conversation",
    "set_model",
    "set_effort",
    "inherit_global",
    "add_attachment",
    "remove_attachment",
    "append_text",
    "replace_text",
)

_ACTION_LABELS = {
    "select_conversation": "切换会话",
    "set_model": "设置会话模型",
    "set_effort": "设置思考档位",
    "inherit_global": "恢复全局模型",
    "add_attachment": "给草稿添加附件",
    "remove_attachment": "移除草稿附件",
    "append_text": "追加草稿文本",
    "replace_text": "替换草稿文本",
}

_REQUIRED_FIELDS = {
    "select_conversation": ("conversation_id",),
    "set_model": ("provider", "model"),
    "set_effort": ("effort",),
    "inherit_global": (),
    "add_attachment": ("path",),
    "remove_attachment": ("path",),
    "append_text": ("text",),
    "replace_text": ("expected_revision", "text"),
}


def _invalid(summary: str) -> str:
    return json.dumps(
        {"ok": False, "status": "rejected", "code": "invalid_args", "summary": summary},
        ensure_ascii=False,
    )


@tool
def agent_control(
    action: str,
    conversation_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    path: str | None = None,
    text: str | None = None,
    expected_revision: str | None = None,
) -> str:
    """控制 Agent 页的会话选择、模型配置与草稿（**不发送消息**）。

    action：
      - select_conversation：切到 conversation_id 指定的已有会话。只改选中项，
        不迁移会话数据、不修改其绑定；跨域（伙伴窗口 ↔ 主 Agent）会被拒绝。
      - set_model：把该会话绑定到 provider/model；地址与参数取该模型自己的 profile。
      - set_effort：设置思考档位，必须在该模型支持列表内。
      - inherit_global：解除会话绑定，回到全局默认模型。
      - add_attachment：把 path 指定的工作区文件加到当前会话草稿。path 必须是
        **工作区相对路径**（如 docs/report.pdf）；绝对路径与 URL 一律拒绝。
      - remove_attachment：移除草稿里 path 或文件名匹配的附件；同名多个时要求完整路径。
      - append_text：把 text 追加到草稿末尾（默认的草稿修改方式，不覆盖已有内容）。
      - replace_text：整段替换草稿，**必须**带 expected_revision（取自上一次草稿回执
        的 snapshot 或 read 结果）。revision 不匹配会返回 revision_conflict 并拒绝，
        这表示用户在此期间自己改过草稿——不要重试同一个文本，先重新读取。

    conversation_id 省略时对 set_* / inherit_global / 草稿动作作用于当前选中会话。

    回执 result 带回快照：conversationId / provider / model / effort / efforts /
    selectionRevision / draftTextLength。附件动作带回 attachment
    （name / mimeType / size / path），**不含正文**——需要内容请另用文档读取工具。
    档位不被支持时返回 code=invalid_args 并列出合法选项；sidecar 未就绪时返回
    not_ready（无法确认能力，不能当作"没有档位"）。
    附件已存在时按幂等处理（返回成功并说明已在附件里），不会重复附加。

    本工具不提交消息。用户说「发出去」时要如实说明需要提交流程，不要用改草稿冒充发送。
    """
    if action not in AGENT_ACTIONS:
        return _invalid(f"未知 action：{action}；可用 {' / '.join(AGENT_ACTIONS)}")

    args: dict[str, Any] = {"action": action}
    for key, value in (
        ("conversation_id", conversation_id),
        ("provider", provider),
        ("model", model),
        ("effort", effort),
        ("path", path),
        ("expected_revision", expected_revision),
    ):
        if value is None:
            continue
        if not str(value).strip():
            return _invalid(f"{key} 不能是空字符串")
        args[key] = str(value).strip()

    # text 单独处理：清空草稿是合法意图，空串必须能传进去（其余参数空串一律视为没给）。
    if text is not None:
        args["text"] = text

    missing = [key for key in _REQUIRED_FIELDS[action] if key not in args]
    if missing:
        return _invalid(f"{action} 缺少必填参数：{' / '.join(missing)}")

    if action == "append_text" and not str(args.get("text", "")).strip():
        return _invalid("append_text 需要非空文本；要清空草稿请用 replace_text")

    intent = _ACTION_LABELS.get(action, action)
    target = args.get("conversation_id")
    reason = f"用户要求{intent}" + (f"（{target}）" if target else "")
    built, id_source = _build_action("agent.control", args, reason)
    return submit_and_wait(built, id_source)
