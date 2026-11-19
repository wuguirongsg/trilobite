"""会话控制：切换选中会话、设定会话模型与思考档位。

边界刻意只到「选择与配置」：提交消息属于 S4（受理与队列），涉及自等待、草稿清理与
待发队列消费，风险比改选择高一个量级，混进来会让这段的失败原因无法区分。

档位合法性由下游真实能力决定（Provider 的 efforts 列表），不是我们这边的枚举——
模型不支持就拒绝并列出可选值，绝不静默降档。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from tlb_agent.tools.app_control import _build_action, submit_and_wait

AGENT_ACTIONS = ("select_conversation", "set_model", "set_effort", "inherit_global")

_ACTION_LABELS = {
    "select_conversation": "切换会话",
    "set_model": "设置会话模型",
    "set_effort": "设置思考档位",
    "inherit_global": "恢复全局模型",
}

_REQUIRED_FIELDS = {
    "select_conversation": ("conversation_id",),
    "set_model": ("provider", "model"),
    "set_effort": ("effort",),
    "inherit_global": (),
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
) -> str:
    """控制 Agent 页的会话选择与模型配置（**不发送消息**）。

    action：
      - select_conversation：切到 conversation_id 指定的已有会话。只改选中项，
        不迁移会话数据、不修改其绑定；跨域（伙伴窗口 ↔ 主 Agent）会被拒绝。
      - set_model：把该会话绑定到 provider/model；地址与参数取该模型自己的 profile。
      - set_effort：设置思考档位，必须在该模型支持列表内。
      - inherit_global：解除会话绑定，回到全局默认模型。

    conversation_id 省略时对 set_* / inherit_global 作用于当前选中会话。

    回执 result 带回快照：conversationId / provider / model / effort / efforts /
    selectionRevision，可直接据它汇报当前配置。
    档位不被支持时返回 code=invalid_args 并列出合法选项；sidecar 未就绪时返回
    not_ready（无法确认能力，不能当作"没有档位"）。

    本工具不提交消息。要发消息请明确按提交流程处理，不要用改草稿冒充发送。
    """
    if action not in AGENT_ACTIONS:
        return _invalid(f"未知 action：{action}；可用 {' / '.join(AGENT_ACTIONS)}")

    args: dict[str, Any] = {"action": action}
    for key, value in (
        ("conversation_id", conversation_id),
        ("provider", provider),
        ("model", model),
        ("effort", effort),
    ):
        if value is None:
            continue
        if not str(value).strip():
            return _invalid(f"{key} 不能是空字符串")
        args[key] = str(value).strip()

    missing = [key for key in _REQUIRED_FIELDS[action] if key not in args]
    if missing:
        return _invalid(f"{action} 缺少必填参数：{' / '.join(missing)}")

    intent = _ACTION_LABELS.get(action, action)
    target = args.get("conversation_id")
    reason = f"用户要求{intent}" + (f"（{target}）" if target else "")
    built, id_source = _build_action("agent.control", args, reason)
    return submit_and_wait(built, id_source)
