"""用户委托的 L0 应用内控制：查询状态、打开页面/文件/设置栏目/自主面板。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.tools import tool

from tlb_agent.core import app_action_origin, host_client
from tlb_agent.core.app_control import AppAction

POLL_SECONDS = 8
POLL_INTERVAL = 0.15


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _build_action(
    action_type: str, args: dict[str, Any], reason: str
) -> tuple[dict[str, Any], str]:
    """构造动作，并给出 ID 的来源标记（run=可幂等复用 / random=无运行身份）。"""
    now = datetime.now(timezone.utc)
    action_id, idempotency_key, id_source = app_action_origin.action_identity(
        action_type, args
    )
    # 长文朗读要按实际时长给有效期：固定 2 分钟装不下 2000 字（约 8 分钟语音），
    # 播放到一半 action 就过期，前端会判定 expired 并中断。
    ttl = timedelta(minutes=2)
    if action_type == "voice.speak_text":
        spoken = str(args.get("text") or "")
        ttl = timedelta(seconds=min(900, max(120, len(spoken) / 3 + 60)))
    action = AppAction.model_validate(
        {
            "schemaVersion": 1,
            "id": action_id,
            "actionType": action_type,
            "args": args,
            "origin": "user_delegated",
            "reason": reason.strip() or "user asked to open this in the app",
            "idempotencyKey": idempotency_key,
            "visibility": "foreground",
            "createdAt": _iso(now),
            "expiresAt": _iso(now + ttl),
        }
    )
    return action.model_dump(by_alias=True, exclude_none=True), id_source


def build_user_action(action_type: str, args: dict[str, Any], reason: str) -> dict[str, Any]:
    """兼容旧调用点：只返回动作本体。需要 idSource 时用 `_build_action`。"""
    return _build_action(action_type, args, reason)[0]


def _format_receipt(receipt: dict[str, Any]) -> str:
    status = receipt.get("status", "unknown")
    summary = receipt.get("summary", "")
    result = receipt.get("result")
    parts = [f"status={status}", f"code={receipt.get('code', '')}", summary]
    if result:
        parts.append(json.dumps(result, ensure_ascii=False))
    return " ".join(part for part in parts if part).strip()


def _envelope(
    action_id: str,
    id_source: str,
    receipt: dict[str, Any],
    *,
    execution_known: bool,
    note: str = "",
    intent: str = "unavailable",
) -> str:
    """统一的机器可读回执。

    `executionKnown=false` 表示「动作可能已经发生，也可能没有」——调用方必须按同一个
    actionId 查询，不得据此重发（设计 6.3）。
    """
    status = str(receipt.get("status") or "unknown")
    payload: dict[str, Any] = {
        "ok": status in ("completed", "accepted"),
        "actionId": action_id,
        "idSource": id_source,
        "status": status,
        "code": receipt.get("code", ""),
        "summary": receipt.get("summary", ""),
        "executionKnown": execution_known,
        "intentLedger": intent,
    }
    result = receipt.get("result")
    if result:
        payload["result"] = result
    if receipt.get("auditEventId"):
        payload["auditEventId"] = receipt["auditEventId"]
    if note:
        payload["note"] = note
    return json.dumps(payload, ensure_ascii=False)


def submit_and_wait(action: dict[str, Any], id_source: str = "random") -> str:
    action_id = str(action["id"])
    # 先记账再发：写意图失败就不提交，否则重连后无法证明这个动作是自己发过的（设计 6.4-1）。
    intent = app_action_origin.record_intent(action)

    def reply(receipt: dict[str, Any], *, execution_known: bool, note: str = "") -> str:
        return _envelope(
            action_id,
            id_source,
            receipt,
            execution_known=execution_known,
            note=note,
            intent=intent,
        )

    if intent == "failed":
        return reply(
            {
                "status": "rejected",
                "code": "internal_error",
                "summary": "动作意图未能落盘，已放弃提交",
            },
            execution_known=True,
            note="意图未持久化，动作没有发出；修复落盘通道后可用同一 actionId 重试。",
        )

    try:
        receipt = host_client.submit_app_action(action)
    except Exception as exc:  # 网络/序列化失败都不能证明动作没发生
        return reply(
            {"status": "unknown", "code": "transport_error", "summary": f"提交未确认：{exc}"},
            execution_known=False,
            note="先按同一 actionId 查询再决定，不要直接重发。",
        )
    if receipt.get("status") != "accepted":
        return reply(receipt, execution_known=True)

    deadline = time.monotonic() + POLL_SECONDS
    while time.monotonic() < deadline:
        _sleep(POLL_INTERVAL)
        try:
            receipt = host_client.get_app_action(action_id)
        except Exception:
            continue  # 查询失败不等于执行失败，继续等到 deadline
        if receipt.get("status") != "accepted":
            return reply(receipt, execution_known=True)
    return reply(
        receipt,
        execution_known=False,
        note="受理超时，界面可能仍在执行；按同一 actionId 查询，不要重发。",
    )


def _submit(action_type: str, args: dict[str, Any], reason: str) -> str:
    action, id_source = _build_action(action_type, args, reason)
    return submit_and_wait(action, id_source)


@tool
def get_app_state() -> str:
    """读取当前应用的脱敏状态：所在页面、打开的文件、设置栏目和可用动作。不含密钥。"""
    snapshot = host_client.get_app_state()
    return json.dumps(snapshot, ensure_ascii=False)


@tool
def get_app_config() -> str:
    """读取当前应用的脱敏配置信息：大模型(LLM)、Git、搜索引擎、工作区环境及扩展开关。不含密钥明文。"""
    snapshot = host_client.get_app_config()
    return json.dumps(snapshot, ensure_ascii=False)


@tool
def open_view(view: str, reason: str = "") -> str:
    """打开应用内页面。view: workspace / gallery / projects / agent / git / settings / inbox。"""
    return _submit("navigation.open_view", {"view": view}, reason)


@tool
def open_target(
    view: str,
    project_id: str = "",
    project_tab: str = "",
    gallery_section: str = "",
    reason: str = "",
) -> str:
    """切换**主界面**停在哪个位置：一次说清「哪个页面 + 哪个项目的哪个标签 + 哪个 Gallery 分区」。

    这是唯一能改变主界面工作区当前项目的工具。`switch_project` 只切 B 自己的
    执行根（文件读写以哪个项目为根），不会改变用户在界面上看到的项目——用户说
    「把工作区/界面切到某个项目」时用本工具，不是 switch_project。

    view: workspace / gallery / projects / agent / git / settings / inbox
    project_id: 目标项目 id，会同时切工作区文件树与项目页；当前文件有未保存修改时会
        被拒绝（dirty_document），需要先保存或让用户决定，不要绕过。
    project_tab: 仅 view=projects 时有效：overview / requirements / tasks / materials /
        whiteboards / dev_log
    gallery_section: 仅 view=gallery 时有效：resources / knowledge / databases

    回执里的 stoppedAt 是切换后的真实位置，用它核对是否真的停在目标页，不要只看成功。
    """
    args: dict[str, Any] = {"view": view}
    if project_id:
        args["projectId"] = project_id
    if project_tab:
        args["projectTab"] = project_tab
    if gallery_section:
        args["gallerySection"] = gallery_section
    return _submit("navigation.open_target", args, reason)


@tool
def open_workspace_file(path: str, reason: str = "", line: int | None = None) -> str:
    """打开当前项目工作区内的相对路径文件。有未保存修改时不会自动丢弃，只会回报需要用户决定。"""
    args: dict[str, Any] = {"path": path}
    if line is not None:
        args["line"] = line
    return _submit("workspace.open_file", args, reason)


@tool
def open_settings_tab(tab: str, reason: str = "") -> str:
    """打开设置页并切换到指定栏目。tab 必须是下列精确 id 之一：

    llm / voice / schedule / runtime / git / search / knowledge / science /
    solvers / skills / memory / events / archived / tools / mcp / appearance / about

    「事件」是 events（事件明细列表），与 memory（常驻记忆条目）是两个栏目，
    不要用近似项代替；「回收站/已归档」是 archived。
    """
    return _submit("settings.open_tab", {"tab": tab}, reason)
