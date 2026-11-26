"""Voice adapters for the existing supervised application-action protocol."""
from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import PurePosixPath
import time
import uuid

from tlb_agent.core import host_client
from tlb_agent.tools.app_control import POLL_SECONDS, build_user_action

from .models import VoiceError

APP_READS = {"get_app_state", "get_app_config"}
APP_ACTIONS = {"open_view", "open_workspace_file", "open_settings_tab",
               "agent_control", "agent_submit"}


async def host_call(function, *args):
    """Do not report cleanup while an owned bounded HTTP thread is still live."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, timeout=2))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        with contextlib.suppress(Exception):
            task.result()
        raise


async def read_app(name: str) -> str:
    data = await host_call(host_client.get_app_state if name == "get_app_state" else host_client.get_app_config)
    return json.dumps({"ok": True, "kind": "app_snapshot", "data": data,
                       "observed_at": time.time()}, ensure_ascii=False)


def action_identity(session_id: str, turn_id: str, fingerprint: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(["voice-app", session_id, turn_id, fingerprint])))


def action_result(receipt: dict) -> str:
    return json.dumps({"kind": "app_action", "ok": receipt.get("status") == "completed",
                       "receipt": receipt, "already_submitted": True,
                       "cancellation_note": "提交后只能查询回执，停止等待不会撤销已提交的应用操作。"}, ensure_ascii=False)


async def action_status(identity: str) -> str:
    try:
        return action_result(await host_call(host_client.get_app_action, identity))
    except Exception:
        return json.dumps({"kind": "app_action", "ok": False, "action_id": identity,
                           "submission_status": "unknown", "do_not_resubmit": True})


async def run_action(name: str, args: dict, identity: str, session_id: str, before_submit) -> str:
    reason = args.get("reason", "")
    project_id = None
    if name == "open_view":
        action_type, values = "navigation.open_view", {"view": args["view"]}
    elif name == "open_settings_tab":
        action_type, values = "settings.open_tab", {"tab": args["tab"]}
    elif name == "agent_control":
        # 语音只开放「切会话」：模型、档位、附件和草稿都属于精细编辑，
        # 让用户在界面上做，不在语音里开这个口子。
        action_type = "agent.control"
        values = {"action": args["action"], "conversation_id": args["conversation_id"]}
    elif name == "agent_submit":
        text = args["text"].strip()
        if not text:
            raise VoiceError("invalid_args", "要提交的消息不能为空")
        action_type = "agent.submit"
        values = {"text": text}
        if args.get("conversation_id"):
            values["conversation_id"] = args["conversation_id"]
    else:
        path = args["path"]
        if (not path or "\\" in path or ":" in path or PurePosixPath(path).is_absolute()
                or any(part in {"", ".", ".."} for part in path.split("/"))):
            raise VoiceError("path_outside_scope", "只能打开当前工作区内的相对路径文件")
        state = await host_call(host_client.get_app_state)
        project_id = state.get("ui", {}).get("workspaceProjectId")
        if not project_id:
            raise VoiceError("workspace_unavailable", "请先在工作区选择项目；文件打开需要新版应用状态桥")
        action_type, values = "workspace.open_file", {"path": path}
        if args.get("line") is not None:
            values["line"] = args["line"]
    action = build_user_action(action_type, values, reason)
    action.update(id=identity, idempotencyKey=f"voice-app:{identity}", sessionId=f"voice:{session_id}")
    if project_id:
        action["projectId"] = project_id
    before_submit()  # A queued old answer cannot initiate navigation after barge-in.
    try:
        receipt = await host_call(host_client.submit_app_action, action)
    except Exception:
        # The POST may have reached Host. Never retry it blindly.
        return await action_status(identity)
    deadline = time.monotonic() + POLL_SECONDS
    while receipt.get("status") == "accepted" and time.monotonic() < deadline:
        await asyncio.sleep(.15)
        try:
            receipt = await host_call(host_client.get_app_action, identity)
        except Exception:
            return await action_status(identity)
    return action_result(receipt)
