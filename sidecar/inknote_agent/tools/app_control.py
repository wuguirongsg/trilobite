"""用户委托的 L0 应用内控制：查询状态、打开页面/文件/设置栏目/自主面板。"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.tools import tool

from inknote_agent.core import host_client
from inknote_agent.core.app_control import AppAction

POLL_SECONDS = 8
POLL_INTERVAL = 0.15


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_user_action(action_type: str, args: dict[str, Any], reason: str) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    action = AppAction.model_validate(
        {
            "schemaVersion": 1,
            "id": str(uuid.uuid4()),
            "actionType": action_type,
            "args": args,
            "origin": "user_delegated",
            "reason": reason.strip() or "user asked to open this in the app",
            "idempotencyKey": str(uuid.uuid4()),
            "visibility": "foreground",
            "createdAt": _iso(now),
            "expiresAt": _iso(now + timedelta(minutes=2)),
        }
    )
    return action.model_dump(by_alias=True, exclude_none=True)


def _format_receipt(receipt: dict[str, Any]) -> str:
    status = receipt.get("status", "unknown")
    summary = receipt.get("summary", "")
    result = receipt.get("result")
    parts = [f"status={status}", f"code={receipt.get('code', '')}", summary]
    if result:
        parts.append(json.dumps(result, ensure_ascii=False))
    return " ".join(part for part in parts if part).strip()


def submit_and_wait(action: dict[str, Any]) -> str:
    receipt = host_client.submit_app_action(action)
    if receipt.get("status") != "accepted":
        return _format_receipt(receipt)
    action_id = str(receipt.get("actionId") or action["id"])
    deadline = time.monotonic() + POLL_SECONDS
    while time.monotonic() < deadline:
        _sleep(POLL_INTERVAL)
        receipt = host_client.get_app_action(action_id)
        if receipt.get("status") != "accepted":
            return _format_receipt(receipt)
    return _format_receipt(receipt)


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
    """打开应用内页面。view: workspace / gallery / projects / agent / capture / git / settings。"""
    return submit_and_wait(
        build_user_action("navigation.open_view", {"view": view}, reason)
    )


@tool
def open_workspace_file(path: str, reason: str = "", line: int | None = None) -> str:
    """打开当前项目工作区内的相对路径文件。有未保存修改时不会自动丢弃，只会回报需要用户决定。"""
    args: dict[str, Any] = {"path": path}
    if line is not None:
        args["line"] = line
    return submit_and_wait(build_user_action("workspace.open_file", args, reason))


@tool
def open_settings_tab(tab: str, reason: str = "") -> str:
    """打开设置页并切换到指定栏目，例如 tools、llm、runtime、appearance。"""
    return submit_and_wait(
        build_user_action("settings.open_tab", {"tab": tab}, reason)
    )


@tool
def open_autonomy_panel(reason: str = "") -> str:
    """打开 Runtime 自主面板。"""
    return submit_and_wait(build_user_action("autonomy.open_panel", {}, reason))
