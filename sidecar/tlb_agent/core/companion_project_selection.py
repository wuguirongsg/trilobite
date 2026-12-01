"""Host-issued project selection for one global B ReAct run."""

from tlb_agent.core.companion_goal_conversations import is_global_b

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import uuid

from tlb_agent.core import host_client

_b_session: ContextVar[str] = ContextVar("companion_b_project_session", default="companion:b:home")

_b_run: ContextVar[str | None] = ContextVar("companion_b_project_run", default=None)


@contextmanager
def bind_b_project_switch(session_id: str, origin: str, run_id: str):
    session_token = _b_session.set(session_id)
    token = _b_run.set(run_id if is_global_b(session_id) and origin == "inner_b" else None)
    try:
        yield
    finally:
        _b_run.reset(token)
        _b_session.reset(session_token)


def current_b_project_run() -> str | None:
    return _b_run.get()


def prepare_b_project_switch(project_id: str) -> dict:
    run_id = current_b_project_run()
    if not run_id:
        raise ValueError("project switching requires the global B run")
    project_id = host_client.normalize_project_id(project_id)
    if not project_id:
        raise ValueError("project_id is required")
    # Reuse the Host's frozen execution-scope grants; this creates no A task or message.
    scope_id = "companion-task:b-selection-" + uuid.uuid5(uuid.NAMESPACE_URL, f"{run_id}:{project_id}").hex
    grant = host_client.issue_companion_task_scope(_b_session.get(), scope_id, project_id)
    if grant.get("projectId") != project_id or not grant.get("scopeSessionId"):
        raise RuntimeError("invalid B project selection grant")
    snapshot = host_client.get_project_snapshot(project_id, grant["scopeSessionId"])
    project = snapshot.get("project") or {}
    profile = snapshot.get("workspaceProfile") or {}
    root = str(profile.get("rootPath") or project.get("path") or "")
    if root and (not Path(root).is_absolute() or not Path(root).is_dir()):
        raise RuntimeError("selected project workspace unavailable")
    return {
        "ok": True, "project_id": project_id,
        "project_title": str(project.get("title") or project_id),
        "scope_session_id": grant["scopeSessionId"],
        "workspace_root": str(Path(root).resolve()) if root else "",
        "workspace_available": bool(root), "selection_id": scope_id,
        # 结构化事实而非口头约定：这次切换只影响 B 的执行根，用户界面没有任何变化。
        # 有它，模型不必揣测，也不会把本工具执行成功说成「工作区项目已切过去」。
        "ui_unchanged": True,
        "ui_hint": "主界面工作区未改变；要切换界面用 open_target(project_id=...)",
        "note": "仅切换 B 当前执行轮次；A 任务、会话绑定与主界面工作区均不变。下一轮仍从全局开始。",
    }
