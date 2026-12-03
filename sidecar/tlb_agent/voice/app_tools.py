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
APP_ACTIONS = {"open_view", "open_target", "open_workspace_file", "open_settings_tab",
               "document_control", "agent_control", "agent_submit", "settings_control"}

# 应用动作的提交/轮询必须等到确定回执。2 秒对 document.control 太短：它要切
# 视图、等渲染器到页、再取该页文本，机器忙时轻松超过 2 秒，超时就被记成
# 「状态 unknown」，模型据此判定"翻页断了"。动作已 job 化，放宽不会阻塞语音。
ACTION_TIMEOUT = 10
# 打开文件后要等 React 挂载文档视图并注册 document state，才谈得上翻页。
DOCUMENT_REMOUNT_WAIT = 0.5


async def host_call(function, *args, timeout: float = 2):
    """Do not report cleanup while an owned bounded HTTP thread is still live."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, timeout=timeout))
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
    elif name == "open_target":
        # 与主 Agent 的 navigation.open_target 同一动作：语音侧此前只有 open_view，
        # 切不了项目、项目标签和 Gallery 分区。
        values = {"view": args["view"]}
        if args.get("project_id"):
            values["projectId"] = args["project_id"]
        if args.get("project_tab"):
            values["projectTab"] = args["project_tab"]
        if args.get("gallery_section"):
            values["gallerySection"] = args["gallery_section"]
        action_type = "navigation.open_target"
    elif name == "document_control":
        doc_action = args["action"]
        if doc_action == "show_page" and args.get("page") is None:
            raise VoiceError("invalid_args", "show_page 必须给 page（从 1 开始）")
        action_type = "document.control"
        values = {"action": doc_action}
        if args.get("page") is not None:
            values["page"] = args["page"]
        if doc_action in ("show_page", "next", "prev"):
            values["include_text"] = bool(args.get("include_text", True))
    elif name == "settings_control":
        # activate 不在语音里开放：它会重启 sidecar，也就是掐断当前这一轮。
        kind = args["action"]
        values = {"section": args["section"]}
        if kind == "stage":
            if not args.get("changes"):
                raise VoiceError("invalid_args", "stage 需要 changes，例如 {\"theme\": \"dark\"}")
            values["changes"] = args["changes"]
            if args.get("draft_id"):
                values["draftId"] = args["draft_id"]
        elif kind == "commit":
            if not args.get("draft_id"):
                raise VoiceError("invalid_args", "commit 需要 draft_id，取自 stage 的回执")
            values["draftId"] = args["draft_id"]
            if args.get("draft_revision") is not None:
                values["draftRevision"] = args["draft_revision"]
        elif kind == "discard" and args.get("draft_id"):
            values["draftId"] = args["draft_id"]
        action_type = f"settings.{kind}"
    else:
        path = args["path"]
        if (not path or "\\" in path or ":" in path or PurePosixPath(path).is_absolute()
                or any(part in {"", ".", ".."} for part in path.split("/"))):
            raise VoiceError("path_outside_scope", "只能打开当前工作区内的相对路径文件")
        state = await host_call(host_client.get_app_state)
        project_id = state.get("ui", {}).get("workspaceProjectId")
        session = before_submit()
        if session is not None and session.project_selected and session.scope.project_id != project_id:
            return json.dumps({"ok": False, "error": "workspace_project_mismatch",
                               "submission_status": "not_submitted",
                               "project_id": session.scope.project_id,
                               "message": "语音选中项目与当前工作区不同；先用open_target切到该项目，再打开文件。"},
                              ensure_ascii=False)
        if not project_id:
            raise VoiceError("workspace_unavailable", "请先在工作区选择项目；文件打开需要新版应用状态桥")
        action_type, values = "workspace.open_file", {"path": path}
        if args.get("line") is not None:
            values["line"] = args["line"]
    action = build_user_action(action_type, values, reason)
    action.update(id=identity, idempotencyKey=f"voice-app:{identity}", sessionId=f"voice:{session_id}")
    if project_id:
        action["projectId"] = project_id

    async def submit(candidate: dict) -> tuple[dict | None, str | None]:
        before_submit()  # A queued old answer cannot initiate navigation after barge-in.
        try:
            current = await host_call(host_client.submit_app_action, candidate, timeout=ACTION_TIMEOUT)
        except Exception:
            # The POST may have reached Host. Never retry it blindly.
            return None, await action_status(candidate["id"])
        deadline = time.monotonic() + POLL_SECONDS
        while current.get("status") == "accepted" and time.monotonic() < deadline:
            await asyncio.sleep(.15)
            try:
                current = await host_call(host_client.get_app_action, candidate["id"], timeout=ACTION_TIMEOUT)
            except Exception:
                return None, await action_status(candidate["id"])
        return current, None

    receipt, unknown = await submit(action)
    if unknown is not None:
        return unknown
    if name == "document_control":
        # 两种"此刻没有可翻的页"：文档视图没挂载（用户停在对话页 → not_found），
        # 或刚挂载还在渲染（→ not_ready）。前者先拉起文档视图，后者等一会儿，
        # 都是可恢复的，别把它们报成 unknown 让模型以为链路断了。
        remounted = False
        for _ in range(3):
            code = receipt.get("code")
            if receipt.get("status") != "rejected" or code not in {"not_found", "not_ready"}:
                break
            if code == "not_found":
                if remounted or not await remount_document(session_id, before_submit):
                    break
                remounted = True
            else:
                await asyncio.sleep(0.4)
            retry_identity = str(uuid.uuid4())
            retry = dict(action, id=retry_identity, idempotencyKey=f"voice-app:{retry_identity}")
            retried, retry_unknown = await submit(retry)
            if retry_unknown is not None:
                return retry_unknown
            receipt = retried
    return action_result(receipt)


async def remount_document(session_id: str, before_submit) -> bool:
    """把当前文件重新挂到文档视图，让 document.control 有可操作对象。"""
    try:
        state = await host_call(host_client.get_app_state, timeout=5)
    except Exception:
        return False
    ui = state.get("ui") or {}
    path, project_id = ui.get("currentFile"), ui.get("workspaceProjectId")
    if not path or not project_id:
        return False
    identity = str(uuid.uuid4())
    action = build_user_action("workspace.open_file", {"path": path}, "先切到文档视图再翻页")
    action.update(id=identity, idempotencyKey=f"voice-app:{identity}", sessionId=f"voice:{session_id}",
                  projectId=project_id)
    before_submit()
    try:
        receipt = await host_call(host_client.submit_app_action, action, timeout=ACTION_TIMEOUT)
    except Exception:
        return False
    deadline = time.monotonic() + POLL_SECONDS
    while receipt.get("status") == "accepted" and time.monotonic() < deadline:
        await asyncio.sleep(.15)
        try:
            receipt = await host_call(host_client.get_app_action, identity, timeout=ACTION_TIMEOUT)
        except Exception:
            return False
    if receipt.get("status") != "completed":
        return False
    await asyncio.sleep(DOCUMENT_REMOUNT_WAIT)
    return True
