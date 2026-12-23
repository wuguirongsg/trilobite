"""Python sidecar → Rust host API 客户端（单写入者落盘通道）。"""

from __future__ import annotations

import base64
import logging
from typing import Any

import requests

from tlb_agent.core.settings import AgentSettings


def _host_port() -> int:
    port = AgentSettings().tlb_host_port
    if not port:
        raise ValueError("Rust host API 未就绪（TLB_HOST_PORT 未设置）")
    return port


def _host_headers() -> dict[str, str]:
    token = AgentSettings().tlb_host_token.strip()
    if not token:
        raise ValueError("Rust host API token 未就绪（TLB_HOST_TOKEN 未设置）")
    return {"Authorization": f"Bearer {token}"}


def _post(
    path: str, payload: dict[str, Any], *, timeout: float = 30, label: str = "落盘"
) -> dict[str, Any]:
    port = _host_port()
    response = requests.post(
        f"http://127.0.0.1:{port}{path}",
        json=payload,
        headers=_host_headers(),
        timeout=timeout,
    )
    if response.status_code >= 400:
        detail = response.text[:500]
        raise RuntimeError(f"Rust {label}失败 HTTP {response.status_code}: {detail}")
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError(f"Rust {label}响应格式错误")
    return data


def browser_state() -> dict[str, Any]:
    """是否有浏览器窗口在运行，以及控制权在谁手里（只读）。"""
    return _get("/browser/state")


def terminal_state() -> dict[str, Any]:
    """列出用户可见终端的元数据，不读取终端内容。"""
    return _get("/terminal/state")


def terminal_op(op: dict[str, Any]) -> dict[str, Any]:
    """操作显式指定且用户已交还的终端；永不自动重试。"""
    return _post("/terminal/op", op, timeout=15, label="终端操作")


def browser_open(*, timeout: float = 90) -> dict[str, Any]:
    """请求宿主打开人机协作浏览器窗口，返回其打开结果。

    只做一件事：**创建**窗口（等价于用户点「应用 → 人机协作浏览器」）。
    不是接管通道：窗口已打开且用户已接管时，宿主返回 409，这里原样抛出。
    """
    return _post("/browser/open", {}, timeout=timeout, label="打开人机协作浏览器")


def browser_op(op: dict[str, Any], *, timeout: float = 90) -> dict[str, Any]:
    """向正在运行的浏览器窗口发一个页面操作，返回其结果。

    门禁在宿主侧（未打开浏览器 / 用户已接管 / 请求过大都会明确拒绝），
    这里不做判断，只把拒绝原因原样带回给调用方。
    """
    return _post("/browser/op", {"op": op}, timeout=timeout, label="浏览器操作")


def write_workspace_file(*, path: str, content: str, project_id: str = "") -> dict[str, Any]:
    """通过 Rust /workspace/write 新建或覆盖工作区文本文件。

    ``project_id`` 非空时按**该项目根**解析相对路径，并把派生索引写入该项目的桶
    （REQ-62：写入哪个项目就索引到哪个项目）；为空时沿用活跃工作区（兼容）。
    """
    payload: dict[str, Any] = {"path": path, "content": content}
    if project_id.strip():
        payload["project_id"] = project_id.strip()
    return _post("/workspace/write", payload)


def write_workspace_file_scoped(
    *, path: str, content: str, trusted_roots: list[dict[str, Any]]
) -> dict[str, Any]:
    """通过 Rust /workspace/write-scoped 写入 vault 或可写可信根内文件。

    trusted_roots: [{path, scope}]，scope=rw 的可信根允许写入。外部写入不索引。
    """
    return _post(
        "/workspace/write-scoped",
        {
            "path": path,
            "content": content,
            "trusted_roots": [
                {"path": str(item.get("path", "")), "writable": item.get("scope") == "rw"}
                for item in trusted_roots
            ],
        },
    )


def save_asset(
    image_bytes: bytes,
    mime_type: str,
    *,
    original_name: str = "",
    folder: str = "",
) -> dict[str, str]:
    """通过 Rust 保存 vault 图片资源。"""
    payload: dict[str, Any] = {
        "bytes_b64": base64.b64encode(image_bytes).decode("ascii"),
        "mime_type": mime_type,
    }
    if original_name:
        payload["original_name"] = original_name
    if folder:
        payload["folder"] = folder
    data = _post("/draft/asset", payload, timeout=60)
    return {
        "relative_path": str(data["relative_path"]),
        "markdown_path": str(data["markdown_path"]),
        "absolute_path": str(data["absolute_path"]),
    }


def _send(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 30,
) -> tuple[int, Any]:
    port = _host_port()
    url = f"http://127.0.0.1:{port}{path}"
    if method == "GET":
        response = requests.get(url, headers=_host_headers(), timeout=timeout)
    elif method == "POST":
        response = requests.post(
            url,
            json=payload,
            headers=_host_headers(),
            timeout=timeout,
        )
    else:
        raise ValueError(f"unsupported host method: {method}")
    try:
        data = response.json()
    except ValueError:
        data = response.text[:500]
    return response.status_code, data


def _get(path: str, *, timeout: float = 30) -> Any:
    status, data = _send("GET", path, timeout=timeout)
    if status >= 400:
        raise RuntimeError(f"Rust host GET 失败 HTTP {status}: {data}")
    return data


def get_app_state(*, timeout: float = 30) -> dict[str, Any]:
    """读取 Host 脱敏应用状态。拒绝响应中的未知/敏感字段。"""
    from tlb_agent.core.app_control import AppStateSnapshot

    data = _get("/app/state", timeout=timeout)
    if not isinstance(data, dict):
        raise RuntimeError("app state 响应格式错误")
    return AppStateSnapshot.model_validate(data).model_dump(by_alias=True)


def get_app_config(*, timeout: float = 30) -> dict[str, Any]:
    """读取 Host 脱敏应用配置（大模型、Git、搜索引擎、环境及扩展开关）。拒绝未授权/敏感信息。"""
    from tlb_agent.core.app_control import AppConfigSnapshot

    data = _get("/app/config", timeout=timeout)
    if not isinstance(data, dict):
        raise RuntimeError("app config 响应格式错误")
    return AppConfigSnapshot.model_validate(data).model_dump(by_alias=True)


def submit_app_action(action: dict[str, Any], *, timeout: float = 30) -> dict[str, Any]:
    """提交 AppAction。HTTP 400 仍返回结构化回执，不把入队当成完成。"""
    from tlb_agent.core.app_control import AppAction, AppActionReceipt

    payload = AppAction.model_validate(action).model_dump(by_alias=True, exclude_none=True)
    status, data = _send("POST", "/app/actions", payload, timeout=timeout)
    if not isinstance(data, dict):
        raise RuntimeError(f"app action 响应格式错误 HTTP {status}: {data}")
    if status >= 500:
        raise RuntimeError(f"Rust host POST /app/actions 失败 HTTP {status}")
    return AppActionReceipt.model_validate(data).model_dump(by_alias=True, exclude_none=True)


def get_app_action(action_id: str, *, timeout: float = 30) -> dict[str, Any]:
    """按 id 查询结构化回执。accepted 表示仍在等待 UI 确认。"""
    from tlb_agent.core.app_control import AppActionReceipt

    data = _get(f"/app/actions/{action_id}", timeout=timeout)
    if not isinstance(data, dict):
        raise RuntimeError("app action receipt 响应格式错误")
    return AppActionReceipt.model_validate(data).model_dump(by_alias=True, exclude_none=True)


def get_conversation_project_scope(session_id: str) -> dict[str, Any]:
    data = _get(f"/conversations/{session_id}/project-scope")
    if not isinstance(data, dict):
        raise RuntimeError("project-scope 响应格式错误")
    return data


def get_companion_project_scope(session_id: str) -> dict[str, Any]:
    """Host-verified companion owner and current binding for an internal lane."""
    data = _get(f"/conversations/{session_id}/companion-scope")
    if not isinstance(data, dict):
        raise RuntimeError("companion-scope 响应格式错误")
    return data


_PROJECT_EVIDENCE_PREFIXES = ("project:", "project：", "project/")


def normalize_project_id(raw: str | None) -> str:
    """把决策模型给出的项目引用归一化成 Host 认的裸 project_id。

    环境证据里的 id 是 ``project:<id>`` 这种带类型前缀的 evidence_id，模型有时
    把整个 evidence_id 当 project_id 填回来；Host 只认 projects.id 的裸值，
    带前缀会得到一个误导性的 404 project_unavailable。这里只做确定性归一化，
    不做任何"猜项目"。
    """
    value = (raw or "").strip()
    lowered = value.lower()
    for prefix in _PROJECT_EVIDENCE_PREFIXES:
        if lowered.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def issue_companion_task_scope(
    conversation_id: str, task_id: str, project_id: str,
) -> dict[str, Any]:
    """Host 冻结新 A 任务的项目；相同 task_id 重试必须保持同一作用域。"""
    project_id = normalize_project_id(project_id)
    if not project_id:
        raise RuntimeError("Rust 伙伴任务作用域失败：项目 ID 为空")
    return _post("/companion/task-scopes", {
        "conversationId": conversation_id, "taskId": task_id, "projectId": project_id,
    }, label="伙伴任务作用域")


def get_companion_task_scope(task_id: str, conversation_id: str) -> dict[str, Any]:
    """每次启动 A 轮次前由 Host 复核项目和原始工作区。"""
    from urllib.parse import quote, urlencode

    data = _get(
        f"/companion/task-scopes/{quote(task_id, safe='')}?"
        f"{urlencode({'session_id': conversation_id})}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("companion task scope 响应格式错误")
    return data


def ensure_companion_home() -> dict[str, Any]:
    """Ask the authenticated Host to register B's durable home conversation."""
    data = _get("/companion/home")
    if not isinstance(data, dict) or data.get("id") != "companion:b:home":
        raise RuntimeError("companion home response invalid")
    return data


def mark_companion_home_started() -> None:
    _post("/companion/home/started", {}, label="伙伴自主会话状态")


def ensure_companion_goal_conversation(goal_id: str, title: str) -> dict[str, Any]:
    from tlb_agent.core.companion_goal_conversations import conversation_id
    data = _post('/companion/goal-conversation', {'goal_id': goal_id, 'title': title}, label='伙伴目标会话')
    if not isinstance(data, dict) or data.get('id') != conversation_id(goal_id):
        raise RuntimeError('invalid goal conversation response')
    return data


def get_conversation_llm_override(session_id: str) -> dict[str, Any] | None:
    """读取对话的权威模型绑定（内联快照）；无绑定时返回 None。"""
    data = _get(f"/conversations/{session_id}/llm")
    if data is None:
        return None
    if not isinstance(data, dict):
        raise RuntimeError("conversation llm 响应格式错误")
    return data


def get_conversation_approval_mode(session_id: str) -> Any:
    """读取对话的权威审批档位（user / auto_review / full）。

    这是只读通道；写入口在 Tauri 命令里，由真实用户界面触发。返回值交给
    ``approval.normalize_mode`` 归一化，这里不解释、不兜底放行。
    """
    return _get(f"/conversations/{session_id}/approval-mode")


def list_project_discoveries(
    *,
    query: str | None = None,
    project_id: str | None = None,
    limit: int = 12,
    offset: int = 0,
) -> dict[str, Any]:
    """返回未绑定态可安全使用的项目目录摘要（不含路径或正文）。"""
    from urllib.parse import urlencode

    params: dict[str, Any] = {"limit": max(1, min(int(limit), 50)), "offset": max(0, int(offset))}
    if query and query.strip():
        params["query"] = query.strip()
    if project_id and project_id.strip():
        params["project_id"] = project_id.strip()
    data = _get(f"/projects/discovery?{urlencode(params)}")
    if not isinstance(data, dict):
        raise RuntimeError("project discovery 响应格式错误")
    return data


def get_voice_project_scope(project_id: str, *, timeout: float = 2) -> dict[str, Any]:
    """Resolve a registered voice workspace without borrowing a B/conversation identity."""
    from urllib.parse import quote

    data = _get(f"/voice/projects/{quote(project_id, safe='')}/scope", timeout=timeout)
    if not isinstance(data, dict):
        raise RuntimeError("voice project scope 响应格式错误")
    return data


def get_project_snapshot(project_id: str, session_id: str) -> dict[str, Any]:
    from urllib.parse import quote

    data = _get(
        f"/projects/{quote(project_id, safe='')}/snapshot?session_id={quote(session_id, safe='')}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("project snapshot 响应格式错误")
    return data


def inspect_companion_project(project_id: str, session_id: str) -> dict[str, Any]:
    """B home 的精确项目结构摘要；Host 强制 home 身份和只读边界。"""
    from urllib.parse import quote, urlencode

    data = _get(
        f"/companion/projects/{quote(project_id, safe='')}/inspect?"
        f"{urlencode({'session_id': session_id})}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("companion project inspection 响应格式错误")
    return data


def read_companion_project_file(
    project_id: str, session_id: str, path: str = "", offset: int = 0,
) -> dict[str, Any]:
    """B home 按已登记 project_id 只读列目录或分页读取 UTF-8 文件。"""
    from urllib.parse import quote, urlencode

    data = _get(
        f"/companion/projects/{quote(project_id, safe='')}/files?"
        f"{urlencode({'session_id': session_id, 'path': path, 'offset': offset})}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("companion project file 响应格式错误")
    return data


def get_material_content(
    project_id: str,
    material_id: str,
    session_id: str,
    *,
    page: int | None = None,
    max_chars: int | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote, urlencode

    query: dict[str, Any] = {"session_id": session_id}
    if page is not None:
        query["page"] = page
    if max_chars is not None:
        query["max_chars"] = max_chars
    path = (
        f"/projects/{quote(project_id, safe='')}/materials/"
        f"{quote(material_id, safe='')}/content?{urlencode(query)}"
    )
    data = _get(path)
    if not isinstance(data, dict):
        raise RuntimeError("material content 响应格式错误")
    return data


def get_whiteboard_flow(
    project_id: str,
    whiteboard_id: str,
    session_id: str,
) -> dict[str, Any]:
    from urllib.parse import quote

    data = _get(
        f"/projects/{quote(project_id, safe='')}/whiteboards/"
        f"{quote(whiteboard_id, safe='')}/flow?session_id={quote(session_id, safe='')}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("whiteboard flow 响应格式错误")
    return data


def get_focus_item_content(
    project_id: str,
    kind: str,
    item_id: str,
    session_id: str,
) -> dict[str, Any]:
    from urllib.parse import quote

    data = _get(
        f"/projects/{quote(project_id, safe='')}/items/"
        f"{quote(kind, safe='')}/{quote(item_id, safe='')}"
        f"?session_id={quote(session_id, safe='')}"
    )
    if not isinstance(data, dict):
        raise RuntimeError("focus item 响应格式错误")
    return data


def add_structure_nodes(
    project_id: str,
    session_id: str,
    *,
    nodes: list[dict[str, Any]],
    plan_run_id: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/structure-nodes",
        {
            "nodes": nodes,
            "sessionId": session_id,
            "planRunId": plan_run_id,
        },
    )


def add_requirements(
    project_id: str,
    session_id: str,
    *,
    requirements: list[dict[str, Any]],
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/requirements",
        {
            "requirements": requirements,
            "sessionId": session_id,
        },
    )


def create_project_tasks(
    project_id: str,
    session_id: str,
    *,
    tasks: list[dict[str, Any]],
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/tasks",
        {
            "tasks": tasks,
            "sessionId": session_id,
        },
    )


def update_project_requirement(
    project_id: str,
    session_id: str,
    *,
    requirement_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    acceptance_criteria: str | None = None,
    req_no: str | None = None,
) -> dict[str, Any]:
    """直接更新已有需求（REQ-23：退役提案通道，落库即时生效）。"""
    from urllib.parse import quote

    payload: dict[str, Any] = {
        "sessionId": session_id,
        "requirementId": requirement_id,
    }
    if title is not None:
        payload["title"] = title
    if description is not None:
        payload["description"] = description
    if status is not None:
        payload["status"] = status
    if priority is not None:
        payload["priority"] = priority
    if acceptance_criteria is not None:
        payload["acceptanceCriteria"] = acceptance_criteria
    if req_no is not None:
        payload["reqNo"] = req_no

    return _post(
        f"/projects/{quote(project_id, safe='')}/requirements/{quote(requirement_id, safe='')}",
        payload,
    )


def update_project_task(
    project_id: str,
    session_id: str,
    *,
    task_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: int | None = None,
    checklist: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """直接更新已有任务（REQ-23：退役提案通道，落库即时生效）。"""
    from urllib.parse import quote

    payload: dict[str, Any] = {
        "sessionId": session_id,
        "taskId": task_id,
    }
    if title is not None:
        payload["title"] = title
    if description is not None:
        payload["description"] = description
    if status is not None:
        payload["status"] = status
    if priority is not None:
        payload["priority"] = priority
    if checklist is not None:
        payload["checklist"] = checklist

    return _post(
        f"/projects/{quote(project_id, safe='')}/tasks/{quote(task_id, safe='')}/update",
        payload,
    )


def update_project_overview(
    project_id: str,
    session_id: str,
    *,
    title: str | None = None,
    kind: str | None = None,
    goal: str | None = None,
    audience: str | None = None,
    target_scale: str | None = None,
    deadline: str | None = None,
    description: str | None = None,
    stage: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    payload: dict[str, Any] = {"sessionId": session_id}
    if title is not None:
        payload["title"] = title
    if kind is not None:
        payload["kind"] = kind
    if goal is not None:
        payload["goal"] = goal
    if audience is not None:
        payload["audience"] = audience
    if target_scale is not None:
        payload["targetScale"] = target_scale
    if deadline is not None:
        payload["deadline"] = deadline
    if description is not None:
        payload["description"] = description
    if stage is not None:
        payload["stage"] = stage
    if status is not None:
        payload["status"] = status

    return _post(
        f"/projects/{quote(project_id, safe='')}/overview",
        payload,
    )


def create_context_candidate(
    project_id: str,
    session_id: str,
    *,
    type_key: str,
    title: str,
    content: str = "",
    tags: list[str] | None = None,
    linked_node_ids: list[str] | None = None,
    source_material_ids: list[str] | None = None,
    idempotency_key: str,
    plan_run_id: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/context-candidates",
        {
            "typeKey": type_key,
            "title": title,
            "content": content,
            "tags": tags or [],
            "linkedNodeIds": linked_node_ids or [],
            "sourceMaterialIds": source_material_ids or [],
            "idempotencyKey": idempotency_key,
            "sessionId": session_id,
            "planRunId": plan_run_id,
        },
    )


def create_change_proposal(
    project_id: str,
    session_id: str,
    *,
    operations: list[dict[str, Any]],
    reason: str,
    idempotency_key: str,
    plan_run_id: str | None = None,
    evidence_refs: list[str] | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/change-proposals",
        {
            "operations": operations,
            "reason": reason,
            "idempotencyKey": idempotency_key,
            "sessionId": session_id,
            "planRunId": plan_run_id,
            "evidenceRefs": evidence_refs or [],
        },
    )


def get_change_proposal_status(
    project_id: str,
    session_id: str,
    proposal_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    from urllib.parse import quote, urlencode

    query: dict[str, Any] = {"session_id": session_id}
    if proposal_ids:
        query["ids"] = ",".join(proposal_ids)
    path = (
        f"/projects/{quote(project_id, safe='')}/change-proposals/status"
        f"?{urlencode(query)}"
    )
    data = _get(path)
    if not isinstance(data, list):
        raise RuntimeError("proposal status 响应格式错误")
    return data


def update_assigned_task_status(
    project_id: str,
    task_id: str,
    session_id: str,
    *,
    status: str,
    reason: str = "",
    plan_run_id: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/tasks/"
        f"{quote(task_id, safe='')}/status",
        {
            "sessionId": session_id,
            "status": status,
            "reason": reason,
            "planRunId": plan_run_id,
        },
    )


def list_dev_log(
    project_id: str,
    session_id: str,
    *,
    kind: str | None = None,
    query: str | None = None,
    limit: int = 50,
    before: str | None = None,
) -> list[dict[str, Any]]:
    from urllib.parse import quote, urlencode

    params: dict[str, str] = {"session_id": session_id, "limit": str(limit)}
    if kind:
        params["type"] = kind
    if query:
        params["query"] = query
    if before:
        params["before"] = before
    return _get(
        f"/projects/{quote(project_id, safe='')}/dev-log?{urlencode(params)}"
    )


def append_dev_log(
    project_id: str,
    session_id: str,
    *,
    kind: str,
    summary: str,
    detail: str = "",
    refs: list[str] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    from urllib.parse import quote

    return _post(
        f"/projects/{quote(project_id, safe='')}/dev-log",
        {
            "sessionId": session_id,
            "type": kind,
            "summary": summary,
            "detail": detail,
            "refs": refs or [],
            "runId": run_id,
        },
    )


def list_databases() -> list[dict[str, Any]]:
    data = _get("/databases")
    if not isinstance(data, list):
        raise RuntimeError("databases 列表格式错误")
    return data


def get_database_schema(db_id: str) -> list[dict[str, Any]]:
    data = _get(f"/databases/{db_id}/schema")
    if not isinstance(data, list):
        raise RuntimeError("schema 格式错误")
    return data


def query_database(db_id: str, sql: str) -> dict[str, Any]:
    return _post("/databases/query", {"db_id": db_id, "sql": sql})


def create_database(name: str) -> dict[str, Any]:
    return _post("/databases", {"name": name})


def create_table(
    db_id: str,
    table_name: str,
    columns: list[dict[str, Any]],
    description: str = "",
) -> dict[str, Any]:
    return _post(
        "/databases/tables",
        {
            "db_id": db_id,
            "table_name": table_name,
            "description": description or None,
            "columns": columns,
        },
    )


def grant_table_write(session_id: str, db_id: str, table_name: str) -> None:
    _post(
        "/databases/grant",
        {
            "session_id": session_id,
            "db_id": db_id,
            "table_name": table_name,
        },
    )


def insert_rows(
    db_id: str,
    table_name: str,
    rows: list[dict[str, Any]],
    session_id: str,
) -> dict[str, Any]:
    return _post(
        "/databases/rows/insert",
        {
            "db_id": db_id,
            "table_name": table_name,
            "session_id": session_id,
            "rows": rows,
        },
    )


def update_rows(
    db_id: str,
    table_name: str,
    updates: list[dict[str, Any]],
    session_id: str,
) -> dict[str, Any]:
    return _post(
        "/databases/rows/update",
        {
            "db_id": db_id,
            "table_name": table_name,
            "session_id": session_id,
            "updates": updates,
        },
    )


def delete_rows(
    db_id: str,
    table_name: str,
    row_ids: list[str],
    session_id: str,
) -> dict[str, Any]:
    return _post(
        "/databases/rows/delete",
        {
            "db_id": db_id,
            "table_name": table_name,
            "session_id": session_id,
            "row_ids": row_ids,
        },
    )


def set_app_window_visibility(visible: bool) -> dict[str, Any]:
    """通过 Rust Host API 控制主窗口显示与隐藏。"""
    return _post("/app/window/visibility", {"visible": visible})


def check_companion_goal_action(payload: dict) -> dict:
    return _post("/companion/goal-actions/check", payload, label="目标行动检查")


def finish_companion_goal_action(action_id: str, ok: bool) -> dict:
    return _post("/companion/goal-actions/finish", {"action_id": action_id, "ok": ok}, label="目标行动回执")


def write_companion_goal_file(action_id: str, content: str) -> dict:
    return _post("/companion/goal-actions/write", {"action_id": action_id, "content": content}, label="目标文件写入")


def companion_source_variant(payload: dict) -> dict:
    # prepare only starts a Host-owned background worker; read polls progress.
    return _post('/companion/source-variants', payload, label='隔离源码候选')

def list_local_models() -> dict[str, Any]:
    """列出签名清单里的推荐模型与用户自添加的模型（含是否已安装）。"""
    return _get("/local-ai/models")


def install_local_model(url: str, display_name: str = "") -> dict[str, Any]:
    """按 GGUF 地址开始下载模型；Host 在后台继续下载，返回 model_id 供轮询。"""
    return _post(
        "/local-ai/models/install",
        {"url": url, "display_name": display_name or None},
    )


def remove_local_model(model_id: str) -> dict[str, Any]:
    """删除用户自添加的模型文件与注册表条目。"""
    return _post("/local-ai/models/remove", {"model_id": model_id})



# ── 事件总线（REQ-EVENT-1）──────────────────────────────────────────────────


def record_app_event(
    *,
    kind: str,
    key: str,
    actor: str = "runtime",
    project_id: str = "",
    conversation_id: str = "",
    refs: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    causation_id: str = "",
    correlation_id: str = "",
) -> dict[str, Any]:
    """上报一条系统事件到 Host 的事件日志（发布端写入）。

    ``key`` 是稳定来源键：同一动作重复上报（网络重试）命中幂等，不产生重复行。
    """
    body: dict[str, Any] = {
        "kind": kind,
        "key": key,
        "actor": actor,
        "refs": refs or {},
        "payload": payload or {},
    }
    if project_id:
        body["projectId"] = project_id
    if conversation_id:
        body["conversationId"] = conversation_id
    if causation_id:
        body["causationId"] = causation_id
    if correlation_id:
        body["correlationId"] = correlation_id
    return _post("/events", body, timeout=10, label="事件写入")


def record_app_event_safe(**kwargs: Any) -> None:
    """事件写入的 best-effort 版本：失败只记日志，绝不影响调用方的真实动作。"""
    try:
        record_app_event(**kwargs)
    except Exception:
        logging.getLogger(__name__).debug("记录应用事件失败", exc_info=True)


def list_app_events(
    *, after_seq: int = 0, limit: int = 200, type_prefix: str = ""
) -> dict[str, Any]:
    """按位点增量拉取事件（订阅端驱动用）。"""
    query = f"/events?afterSeq={int(after_seq)}&limit={int(limit)}"
    if type_prefix:
        query += f"&typePrefix={type_prefix}"
    data = _get(query, timeout=10)
    if not isinstance(data, dict):
        raise RuntimeError("events 响应格式错误")
    return data
