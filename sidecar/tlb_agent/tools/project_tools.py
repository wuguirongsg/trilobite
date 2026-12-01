"""项目工具包：统一 scope resolver + build_project_tools。

权限权威来自 Rust Host API（conversation binding/focus），不信任前端瞬时 scope。
"""

from __future__ import annotations

from tlb_agent.core.companion_goal_conversations import is_global_b

from contextlib import contextmanager
from contextvars import ContextVar

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

from tlb_agent.core import host_client

logger = logging.getLogger(__name__)

ProjectCapability = Literal["none", "read", "delegated_write", "proposal"]


@dataclass
class ConversationProjectBinding:
    vault_id: str
    project_id: str
    bound_at: int = 0
    binding_version: int = 1
    #: 这份绑定从哪来。``host`` = Host 持久化的 conversation binding（唯一权威，
    #: GUI 全路径）；``standalone`` = 独立终端模式（没有 Host）下由本进程
    #: ``/workspace/activate`` 激活、并已在本地登记库按路径核对的只读回落。
    #: 只有 ``standalone`` 才允许绕过 Host 快照去取本地项目根。
    origin: str = "host"


@dataclass
class ProjectFocusScope:
    chapter_ids: list[str] = field(default_factory=list)
    material_ids: list[str] = field(default_factory=list)
    context_ids: list[str] = field(default_factory=list)
    task_ids: list[str] = field(default_factory=list)
    scope_revision: int = 1


@dataclass
class ModelCapabilities:
    """feat-089 未完成前的临时 stub；由模型档位推导。"""

    tier: str  # tiny | light | full
    project: ProjectCapability

    @property
    def allow_map(self) -> bool:
        return self.project != "none"

    @property
    def allow_read(self) -> bool:
        return self.project in ("read", "delegated_write", "proposal")

    @property
    def allow_delegated_write(self) -> bool:
        return self.project in ("delegated_write", "proposal")

    @property
    def allow_proposal(self) -> bool:
        return self.project == "proposal"


@dataclass
class ResolvedProjectScope:
    session_id: str | None
    binding: ConversationProjectBinding | None
    focus: ProjectFocusScope | None
    source: str  # conversation | plan | none


_task_scope_session: ContextVar[tuple[str, str, str] | None] = ContextVar(
    "companion_task_scope_session", default=None,
)


@contextmanager
def bind_companion_task_scope(parent_session_id: str, scope_session_id: str | None):
    """Only the internal A runner may substitute its Host-issued task scope."""
    token = _task_scope_session.set((parent_session_id, scope_session_id, "task") if scope_session_id else None)
    try:
        yield
    finally:
        _task_scope_session.reset(token)


def set_companion_project_selection(parent_session_id: str, scope_session_id: str) -> None:
    """The B run owner applies a verified grant on its own asyncio context."""
    _task_scope_session.set((parent_session_id, scope_session_id, "selection"))


def validate_companion_project_selection(session_id: str) -> None:
    """Recheck the frozen root before B executes a tool in its selected project."""
    override = _task_scope_session.get()
    if override and override[0] == session_id and override[2] == "selection":
        scope = resolve_scope_for_session(session_id)
        from tlb_agent.core.workspace_context import workspace_project_id
        if not scope.binding or scope.binding.project_id != workspace_project_id():
            raise RuntimeError("companion_project_selection_changed")


def capabilities_for_tier(tier: str) -> ModelCapabilities:
    """临时 capability stub，对齐设计 §8.1；feat-089 落地后替换。"""
    t = (tier or "full").lower()
    if t == "tiny":
        return ModelCapabilities(tier="tiny", project="read")
    if t == "light":
        return ModelCapabilities(tier="light", project="delegated_write")
    return ModelCapabilities(tier="full", project="proposal")


def _parse_binding(raw: dict[str, Any] | None) -> ConversationProjectBinding | None:
    if not raw:
        return None
    # Host 返回 camelCase
    project_id = raw.get("projectId") or raw.get("project_id")
    vault_id = raw.get("vaultId") or raw.get("vault_id")
    if not project_id or not vault_id:
        return None
    return ConversationProjectBinding(
        vault_id=str(vault_id),
        project_id=str(project_id),
        bound_at=int(raw.get("boundAt") or raw.get("bound_at") or 0),
        binding_version=int(raw.get("bindingVersion") or raw.get("binding_version") or 1),
    )


def _parse_focus(raw: dict[str, Any] | None) -> ProjectFocusScope | None:
    if not raw:
        return None
    return ProjectFocusScope(
        chapter_ids=list(raw.get("chapterIds") or raw.get("chapter_ids") or []),
        material_ids=list(raw.get("materialIds") or raw.get("material_ids") or []),
        context_ids=list(raw.get("contextIds") or raw.get("context_ids") or []),
        task_ids=list(raw.get("taskIds") or raw.get("task_ids") or []),
        scope_revision=int(raw.get("scopeRevision") or raw.get("scope_revision") or 1),
    )


def host_available() -> bool:
    """Host API 是否配置在环境里（独立终端模式没有这两项，必然 False）。

    只认**配置存在与否**，不做探活：Host 配好了但一时不通，仍走原来的
    「拿不到 binding 就当未绑定」，绝不用进程级工作区冒充对话绑定。
    """
    from tlb_agent.core.settings import AgentSettings

    settings = AgentSettings()
    return bool(settings.tlb_host_port) and bool((settings.tlb_host_token or "").strip())


def standalone_scope(session_id: str | None) -> ResolvedProjectScope | None:
    """独立模式（无 Host）下的只读绑定回落；条件不成立返回 ``None``。

    成立条件三件都要：
    1. 没有 Host（否则 Host 的 conversation binding 仍是唯一权威，这里根本不进入）；
    2. 本进程通过 ``/workspace/activate`` 激活过工作区（``TLB_VAULT_PATH`` 与
       ``TLB_PROJECT_ID`` 都有值）；
    3. 该 (工作区, project_id) 在**本地项目登记库**里按路径核对通过——
       ``project_id`` 因此来自登记表，不是请求体里的前端字段。

    这层回落只影响「这一轮算不算已绑定项目」，不产生任何新写权限：未登记目录仍然
    没有 binding；项目类工具仍要经 Host，Host 不在就照旧失败并提示。
    """
    if host_available():
        return None
    from tlb_agent.core.workspace import activated_workspace, registered_project_root

    activated = activated_workspace()
    if activated is None:
        return None
    vault, project_id = activated
    # project_id 由登记库按路径核对过：不在登记表里的目录不会被认成项目。
    root = registered_project_root(vault, project_id)
    if root is None:
        return None
    logger.info(
        "resolve_scope_for_session: standalone workspace %s → project %s (%s)",
        vault,
        project_id,
        root,
    )
    binding = ConversationProjectBinding(
        vault_id="standalone",
        project_id=project_id,
        origin="standalone",
    )
    return ResolvedProjectScope(session_id, binding, None, "standalone")


def resolve_scope_for_session(session_id: str | None) -> ResolvedProjectScope:
    if not session_id:
        return standalone_scope(None) or ResolvedProjectScope(None, None, None, "none")
    override = _task_scope_session.get()
    effective_id = override[1] if override and override[0] == session_id else session_id
    try:
        data = host_client.get_conversation_project_scope(effective_id)
    except Exception as e:
        if override and effective_id != session_id:
            raise RuntimeError("companion_task_scope_unavailable") from e
        fallback = standalone_scope(effective_id)
        if fallback is not None:
            return fallback
        logger.warning("resolve_scope_for_session failed: %s", e)
        return ResolvedProjectScope(effective_id, None, None, "none")
    binding = _parse_binding(data.get("binding"))
    if override and effective_id != session_id and binding is None:
        raise RuntimeError("companion_task_scope_unavailable")
    focus = _parse_focus(data.get("focus"))
    return ResolvedProjectScope(effective_id, binding, focus, override[2] if override and effective_id != session_id else "conversation" if binding else "none")


def resolve_scope_for_plan(plan: Any) -> ResolvedProjectScope:
    """Plan 优先用 conversation_id 的权威 binding；否则用 plan.project_id 构造只读 binding。"""
    conversation_id = getattr(plan, "conversation_id", None) or None
    if conversation_id:
        resolved = resolve_scope_for_session(conversation_id)
        if resolved.binding:
            return resolved

    project_id = getattr(plan, "project_id", None)
    if not project_id:
        return ResolvedProjectScope(conversation_id, None, None, "none")

    scope = getattr(plan, "context_scope", None) or {}
    focus = ProjectFocusScope(
        chapter_ids=[getattr(plan, "chapter_id", None)] if getattr(plan, "chapter_id", None) else list(scope.get("chapter_ids") or []),
        material_ids=list(scope.get("material_ids") or scope.get("materialIds") or []),
        context_ids=list(scope.get("context_ids") or scope.get("contextIds") or []),
        task_ids=list(scope.get("task_ids") or scope.get("taskIds") or []),
        scope_revision=1,
    )
    # vault_id 未知时用占位；Host 仍会校验 active vault
    binding = ConversationProjectBinding(vault_id="plan", project_id=str(project_id))
    return ResolvedProjectScope(conversation_id, binding, focus, "plan")


def fetch_project_context_bundle(
    scope: ResolvedProjectScope,
    *,
    max_chars: int = 6000,
) -> str:
    """单步骤 runner 用：有预算上限的项目上下文摘要（方案 2）。"""
    if not scope.binding or not scope.session_id:
        return ""
    try:
        snap = host_client.get_project_snapshot(
            scope.binding.project_id,
            scope.session_id,
        )
    except Exception as e:
        return f"[project_context_unavailable] {e}"

    project = snap.get("project") or {}
    profile = snap.get("workspaceProfile") or {}
    root_path = profile.get("rootPath") or project.get("path") or ""
    workspace_type = profile.get("workspaceType") or "general"
    lines = [
        f"# Project map (bound)",
        f"- id: {project.get('id')}",
        f"- title: {project.get('title')}",
        f"- workspace_path: {root_path}",
        f"- workspace_type: {workspace_type}",
        f"- goal: {project.get('goal')}",
        f"- status: {project.get('status')} / stage: {project.get('stage')}",
        f"- scope_revision: {snap.get('scopeRevision')}",
        "",
        f"## Requirements ({len(snap.get('requirements') or [])})",
    ]
    for r in (snap.get("requirements") or [])[:30]:
        lines.append(f"- {r.get('id')}: [{r.get('reqNo')}] {r.get('title')} ({r.get('status')}, {r.get('priority')})")
    lines.append(f"\n## Tasks ({len(snap.get('tasks') or [])})")
    for t in (snap.get("tasks") or [])[:40]:
        req_info = f" req={t.get('reqId')}" if t.get('reqId') else ""
        lines.append(f"- {t.get('id')}: {t.get('title')} [{t.get('status')}] p={t.get('priority')}{req_info}")
    lines.append(f"\n## Materials ({len(snap.get('materials') or [])})")
    for m in (snap.get("materials") or [])[:30]:
        lines.append(f"- {m.get('id')}: {m.get('title')} [{m.get('sourceType')}]")
    lines.append(f"\n## Whiteboards ({len(snap.get('whiteboards') or [])})")
    for w in (snap.get("whiteboards") or [])[:20]:
        lines.append(f"- {w.get('id')}: {w.get('name')} (saved {w.get('updatedAt')})")

    text = "\n".join(lines)
    if len(text) > max_chars:
        return text[:max_chars] + "\n…[truncated]"
    return text


class _MapArgs(BaseModel):
    sections: list[str] | None = Field(
        default=None,
        description="Optional sections: settings,workspace,requirements,tasks,materials,whiteboards",
    )
    cursor: int | None = Field(
        default=None,
        description=(
            "Pagination offset for requirements/tasks/materials lists. Pass the "
            "nextOffset (or next_cursor) from a previous response to fetch the next page."
        ),
    )
    includeDone: bool | None = Field(
        default=None,
        description=(
            "Include finished items. Default false: requirements/tasks only return "
            "in-progress and not-started rows, sorted in-progress first."
        ),
    )


class _SearchArgs(BaseModel):
    query: str = Field(description="Search query matched against titles/tags/status/req_no")
    kinds: list[str] | None = Field(
        default=None,
        description="Optional: requirements,tasks,materials,whiteboards",
    )
    cursor: int | None = Field(default=0, description="Result offset")
    limit: int | None = Field(default=20, description="Max results (1-50)")


class _ReadRef(BaseModel):
    kind: str = Field(description="requirement | task | material")
    id: str = Field(description="Entity id from project map/search")


class _ReadArgs(BaseModel):
    refs: list[_ReadRef] = Field(description="Focus items to read; max 8 per call")
    range: str | None = Field(
        default=None,
        description="Optional page/range for materials, e.g. page=1",
    )


class _WhiteboardArgs(BaseModel):
    whiteboard_id: str = Field(description="Whiteboard id from project map")


class _ProjectDiscoveryArgs(BaseModel):
    query: str = Field(
        default="",
        description="Optional title, goal, kind, status, or stage keywords to narrow the project directory",
    )
    limit: int = Field(default=12, ge=1, le=50, description="Maximum number of project summaries")
    offset: int = Field(default=0, ge=0, description="Start offset for the next page")


class _ProjectBindingSuggestionArgs(BaseModel):
    project_id: str = Field(description="Exact project id returned by list_projects")
    reason: str = Field(
        description="Brief explanation of why this conversation should bind to this project before writing or development work",
        min_length=1,
        max_length=300,
    )


class _CompanionProjectInspectArgs(BaseModel):
    project_id: str = Field(description="Exact registered project id returned by list_projects")


class _CompanionProjectFileArgs(BaseModel):
    project_id: str = Field(description="Exact registered project id returned by list_projects")
    path: str = Field(default="", description="Project-relative file or directory path; empty lists the root")
    offset: int = Field(default=0, ge=0, description="Next offset returned by the previous page")


class _RequirementSpec(BaseModel):
    title: str = Field(description="Title of the requirement")
    req_no: str | None = Field(default=None, description="Optional custom REQ number, e.g. REQ-1")
    description: str = Field(default="", description="User story / detailed requirement description")
    priority: str = Field(default="p1", description="p0 (urgent) | p1 (important) | p2 (normal) | p3 (low)")
    status: str = Field(default="draft", description="draft | ready | done（草稿 / 已确认 / 已完成）")
    acceptance_criteria: str | None = Field(default="", description="Acceptance criteria checklist")
    parent_id: str | None = Field(default=None, description="Parent requirement ID if sub-requirement")
    temp_id: str | None = Field(default=None, description="Local ID for batch hierarchy")
    parent_temp_id: str | None = Field(default=None, description="Parent temp_id from earlier item in batch")


class _AddRequirementsArgs(BaseModel):
    requirements: list[_RequirementSpec] = Field(
        description="Agile requirements to create immediately (max 30). For modifying existing requirements use update_project_requirement.",
    )


class _TaskSpec(BaseModel):
    title: str = Field(description="Task title")
    description: str = Field(default="", description="Task description and execution details")
    status: str = Field(default="todo", description="todo | in_progress | done（待排期 / 进行中 / 已完成）")
    priority: int = Field(default=1, description="1 (lowest) to 5 (highest)")
    due_at: str | None = Field(default=None, description="ISO date string for due date")
    checklist: list[str] | None = Field(default=None, description="Checklist item strings")
    req_id: str | None = Field(default=None, description="Associated requirement ID, e.g. REQ-1")


class _CreateTasksArgs(BaseModel):
    tasks: list[_TaskSpec] = Field(
        description="Agile tasks to create immediately on the board (max 30).",
    )


class _UpdateProjectOverviewArgs(BaseModel):
    title: str | None = Field(default=None, description="项目标题/名称")
    kind: str | None = Field(
        default=None,
        description="项目形态分类：code (代码工程) | writing (文稿写作) | data (数据分析) | general (通用敏捷)",
    )
    goal: str | None = Field(default=None, description="项目核心愿景与总体目标")
    description: str | None = Field(default=None, description="项目总体描述、技术架构、范围与背景说明")
    stage: str | None = Field(
        default=None,
        description="项目当前里程碑阶段，例如：'planning' (规划中), 'development' (开发/推进中), 'review' (评审/验收中), 'completed' (已完成)",
    )
    status: str | None = Field(
        default=None,
        description="项目生命周期状态：active (活跃) | paused (暂停) | done (完成) | archived (归档)",
    )
    deadline: str | None = Field(
        default=None,
        description="项目截止日期（ISO 格式如 '2026-12-31'）",
    )


class _UpdateRequirementArgs(BaseModel):
    requirement_id: str = Field(description="要更新的需求 ID（来自 get_project_map / search_project_items）")
    title: str | None = Field(default=None, description="新标题；留空表示不改")
    description: str | None = Field(default=None, description="新描述；留空表示不改")
    status: str | None = Field(default=None, description="draft | ready | done（草稿 / 已确认 / 已完成）")
    priority: str | None = Field(default=None, description="p0 (urgent) | p1 (important) | p2 (normal) | p3 (low)")
    acceptance_criteria: str | None = Field(default=None, description="新验收标准；留空表示不改")
    req_no: str | None = Field(default=None, description="自定义需求编号，如 REQ-1")


class _UpdateTaskArgs(BaseModel):
    task_id: str = Field(description="要更新的任务 ID（来自 get_project_map / search_project_items）")
    title: str | None = Field(default=None, description="新标题；留空表示不改")
    description: str | None = Field(default=None, description="新描述；留空表示不改")
    status: str | None = Field(default=None, description="todo | in_progress | done（待排期 / 进行中 / 已完成）")
    priority: int | None = Field(default=None, description="1 (lowest) to 5 (highest)")
    checklist: list[dict[str, Any]] | None = Field(
        default=None,
        description="新 Checklist（对象数组，含 id/text/done）；留空表示不改",
    )


class _TaskStatusArgs(BaseModel):
    task_id: str = Field(description="Delegated task id")
    status: str = Field(
        description=(
            "Allowed agile status: todo, in_progress, review. "
            "When work is in progress, mark in_progress. When work is completed, mark review for user sign-off."
        )
    )
    reason: str = ""


class _DevLogSearchArgs(BaseModel):
    kind: str | None = Field(
        default=None,
        description="Filter by log type: decision | constraint | run_summary | rejected | milestone",
    )
    query: str | None = Field(default=None, description="Keyword filter on summary/detail")
    limit: int | None = Field(default=20, description="Max entries (1-50)")
    before: str | None = Field(
        default=None,
        description="Keyset pagination: return entries strictly older than this created_at",
    )


class _DevLogAppendArgs(BaseModel):
    kind: str = Field(
        description="Log type: decision | constraint | run_summary | rejected | milestone"
    )
    summary: str = Field(description="One-line summary of the entry")
    detail: str = Field(default="", description="Optional longer detail")
    refs: list[str] = Field(default_factory=list, description="Related ids/paths/urls")


def _flatten_chapters(nodes: list[dict[str, Any]], out: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    out = out if out is not None else []
    for n in nodes:
        out.append(
            {
                "kind": "chapter",
                "id": n.get("id"),
                "title": n.get("title"),
                "status": n.get("status"),
                "summary": n.get("summary"),
            }
        )
        children = n.get("children") or []
        if children:
            _flatten_chapters(children, out)
    return out


def _search_snapshot(
    snap: dict[str, Any],
    query: str,
    kinds: list[str] | None,
    cursor: int,
    limit: int,
) -> dict[str, Any]:
    q = query.strip().lower()
    allow = {k.strip().lower() for k in (kinds or [])} if kinds else None
    hits: list[dict[str, Any]] = []

    def match_text(*parts: Any) -> bool:
        if not q:
            return True
        blob = " ".join(str(p or "") for p in parts).lower()
        return q in blob

    if allow is None or "requirements" in allow:
        for r in snap.get("requirements") or []:
            if match_text(r.get("reqNo"), r.get("title"), r.get("status"), r.get("priority"), r.get("description"), r.get("acceptanceCriteria")):
                hits.append({
                    "kind": "requirement",
                    "id": r.get("id"),
                    "title": f"[{r.get('reqNo', '')}] {r.get('title', '')}",
                    "meta": r,
                })
    if allow is None or "tasks" in allow:
        for t in snap.get("tasks") or []:
            if match_text(t.get("title"), t.get("status"), t.get("reqId")):
                hits.append({"kind": "task", "id": t.get("id"), "title": t.get("title"), "meta": t})
    if allow is None or "materials" in allow:
        for m in snap.get("materials") or []:
            if match_text(m.get("title"), m.get("sourceType"), " ".join(m.get("tags") or [])):
                hits.append({"kind": "material", "id": m.get("id"), "title": m.get("title"), "meta": m})
    if allow is None or "whiteboards" in allow:
        for w in snap.get("whiteboards") or []:
            if match_text(w.get("name"), w.get("description")):
                hits.append({"kind": "whiteboard", "id": w.get("id"), "title": w.get("name"), "meta": w})
    # Fallbacks for legacy fields in test fixtures
    if (allow is not None and "context" in allow) or (allow is None and not snap.get("requirements") and snap.get("contextItems")):
        for c in snap.get("contextItems") or []:
            if match_text(c.get("title"), c.get("typeKey"), c.get("status"), " ".join(c.get("tags") or [])):
                hits.append({"kind": "context", "id": c.get("id"), "title": c.get("title"), "meta": c})
    if (allow is not None and "chapters" in allow) or (allow is None and not snap.get("requirements") and snap.get("deliverables")):
        for ch in _flatten_chapters(snap.get("deliverables") or []):
            if match_text(ch.get("title"), ch.get("status"), ch.get("summary")):
                hits.append(ch)

    start = max(0, cursor)
    end = start + limit
    page = hits[start:end]
    return {
        "query": query,
        "count": len(page),
        "total": len(hits),
        "truncated": end < len(hits),
        "next_cursor": end if end < len(hits) else None,
        "items": page,
        "untrusted_project_data": True,
        "scopeRevision": snap.get("scopeRevision"),
    }


def build_project_tools(
    binding: ConversationProjectBinding | None,
    focus: ProjectFocusScope | None,
    model_capabilities: ModelCapabilities,
    delegation_grants: list[Any] | None = None,
    *,
    session_id: str | None = None,
) -> list:
    """唯一的 project tool builder。无 binding 或能力为 none 时返回空列表。"""
    _ = delegation_grants  # feat-124
    if not binding or not session_id or not model_capabilities.allow_map:
        return []

    project_id = binding.project_id
    focus_rev = focus.scope_revision if focus else 0
    max_read = 2 if model_capabilities.tier == "tiny" else (3 if model_capabilities.tier == "light" else 8)
    # tiny 档只给「概览 → 地图（拿 id）→ 读正文」三件套，保持调用链闭环。
    # dev_log、精确搜索与白板对 4B 是额外选择负担，而 read_project_items 的 id
    # 只依赖 get_project_map，砍掉那两个不会断链（REQ-T1）。
    is_tiny = model_capabilities.tier == "tiny"

    def _get_project_map(
        sections: list[str] | None = None,
        cursor: int | None = None,
        includeDone: bool | None = None,
    ) -> str:
        include_done = bool(includeDone)
        offset = max(0, int(cursor or 0))
        try:
            snap = host_client.get_project_snapshot(project_id, session_id)
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "project_unavailable", "untrusted_project_data": True},
                ensure_ascii=False,
            )
        snap["untrusted_project_data"] = True
        snap["scopeRevision"] = snap.get("scopeRevision") or focus_rev
        if sections:
            allow = {s.strip().lower() for s in sections if s}
            filtered: dict[str, Any] = {
                "projectRevision": snap.get("projectRevision"),
                "scopeRevision": snap.get("scopeRevision"),
                "untrusted_project_data": True,
            }
            if "settings" in allow:
                filtered["project"] = snap.get("project")
            if "workspace" in allow or "settings" in allow:
                filtered["workspaceProfile"] = snap.get("workspaceProfile")
            if "requirements" in allow or "structure" in allow:
                filtered["requirements"], filtered["requirementsMeta"] = _shape_map_rows(
                    snap.get("requirements"), include_done=include_done, offset=offset
                )
                if "structure" in allow:
                    filtered["deliverables"] = snap.get("deliverables")
            if "tasks" in allow:
                filtered["tasks"], filtered["tasksMeta"] = _shape_map_rows(
                    snap.get("tasks"), include_done=include_done, offset=offset
                )
            if "materials" in allow:
                filtered["materials"] = snap.get("materials")
            if "whiteboards" in allow:
                filtered["whiteboards"] = snap.get("whiteboards")
            if "context" in allow:
                filtered["contextItems"] = snap.get("contextItems")
            return json.dumps(filtered, ensure_ascii=False)
        # optional shallow pagination on materials list
        if cursor is not None:
            mats = snap.get("materials") or []
            start = max(0, int(cursor))
            snap["materials"] = mats[start : start + 50]
            snap["truncated"] = start + 50 < len(mats)
            snap["next_cursor"] = start + 50 if snap["truncated"] else None
        # 不带 sections 时也不能把整个快照原样返回：条目数与总字符都要收敛。
        return _cap_map_payload(snap, include_done=include_done, offset=offset)

    def _search_project_items(
        query: str,
        kinds: list[str] | None = None,
        cursor: int | None = 0,
        limit: int | None = 20,
    ) -> str:
        try:
            snap = host_client.get_project_snapshot(project_id, session_id)
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "project_unavailable", "untrusted_project_data": True},
                ensure_ascii=False,
            )
        result = _search_snapshot(
            snap,
            query,
            kinds,
            cursor=max(0, int(cursor or 0)),
            limit=max(1, min(int(limit or 20), 50)),
        )
        return json.dumps(result, ensure_ascii=False)

    def _search_dev_log(
        kind: str | None = None,
        query: str | None = None,
        limit: int | None = 20,
        before: str | None = None,
    ) -> str:
        try:
            rows = host_client.list_dev_log(
                project_id,
                session_id,
                kind=kind,
                query=query,
                limit=max(1, min(int(limit or 20), 50)),
                before=before,
            )
            return json.dumps(
                {"entries": rows, "untrusted_project_data": True},
                ensure_ascii=False,
            )
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "dev_log_unavailable", "untrusted_project_data": True},
                ensure_ascii=False,
            )

    def _append_dev_log(
        kind: str,
        summary: str,
        detail: str = "",
        refs: list[str] | None = None,
    ) -> str:
        try:
            entry = host_client.append_dev_log(
                project_id,
                session_id,
                kind=kind,
                summary=summary,
                detail=detail,
                refs=refs or [],
            )
            return json.dumps(entry, ensure_ascii=False)
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "dev_log_write_failed", "status": "error"},
                ensure_ascii=False,
            )

    def _read_project_items(refs: list[Any], range: str | None = None) -> str:  # noqa: A002
        if not model_capabilities.allow_read:
            return json.dumps(
                {"error": "model tier does not allow project body reads", "code": "capability_denied"},
                ensure_ascii=False,
            )
        raw_refs = refs or []
        if len(raw_refs) > max_read:
            return json.dumps(
                {
                    "error": f"too many refs; max {max_read} for tier {model_capabilities.tier}",
                    "code": "batch_too_large",
                },
                ensure_ascii=False,
            )
        page = None
        if range and range.startswith("page="):
            try:
                page = int(range.split("=", 1)[1])
            except ValueError:
                page = None

        results: list[dict[str, Any]] = []
        for ref in raw_refs:
            if isinstance(ref, dict):
                kind = str(ref.get("kind") or "").lower()
                item_id = str(ref.get("id") or "")
            else:
                kind = str(getattr(ref, "kind", "")).lower()
                item_id = str(getattr(ref, "id", ""))
            if not kind or not item_id:
                results.append({"error": "invalid_ref", "code": "invalid_ref"})
                continue

            if kind == "material":
                try:
                    data = host_client.get_material_content(
                        project_id, item_id, session_id, page=page, max_chars=4000 if model_capabilities.tier == "tiny" else 12000
                    )
                    results.append(data)
                except Exception as e:
                    results.append({"kind": kind, "id": item_id, "error": str(e), "code": "read_failed"})
                continue

            if kind in ("requirement", "task", "material", "chapter", "context"):
                try:
                    data = host_client.get_focus_item_content(
                        project_id, kind, item_id, session_id
                    )
                    results.append(data)
                except Exception as e:
                    results.append({"kind": kind, "id": item_id, "error": str(e), "code": "read_failed"})
                continue

            results.append({"kind": kind, "id": item_id, "code": "unsupported_kind", "error": "unsupported kind"})

        return json.dumps(
            {
                "items": results,
                "scopeRevision": focus_rev,
                "untrusted_project_data": True,
            },
            ensure_ascii=False,
        )

    def _get_project_whiteboard_flow(whiteboard_id: str) -> str:
        if not model_capabilities.allow_read:
            return json.dumps(
                {"error": "model tier does not allow whiteboard reads", "code": "capability_denied"},
                ensure_ascii=False,
            )
        try:
            data = host_client.get_whiteboard_flow(project_id, whiteboard_id, session_id)
            data["untrusted_project_data"] = True
            data["scopeRevision"] = focus_rev
            return json.dumps(data, ensure_ascii=False)
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "read_failed", "whiteboard_id": whiteboard_id},
                ensure_ascii=False,
            )

    def _get_project_workspace_summary() -> str:
        try:
            snap = host_client.get_project_snapshot(project_id, session_id)
        except Exception as e:
            return json.dumps(
                {"error": str(e), "code": "project_unavailable", "untrusted_project_data": True},
                ensure_ascii=False,
            )
        project = snap.get("project") or {}
        profile = snap.get("workspaceProfile") or {}
        root_path = profile.get("rootPath") or project.get("path") or ""
        workspace_type = profile.get("workspaceType") or "general"
        indicators = profile.get("indicators") or []
        key_files = profile.get("keyFiles") or []
        top_structure = profile.get("topStructure") or []

        if workspace_type == "code":
            action_guidance = (
                "【代码工程项目】\n"
                "1. 建议使用 search_files 或 read_file 检查构建配置（Cargo.toml, package.json 等）与核心模块源码；\n"
                "2. 结合需求，使用 edit_file 或 write_file 编写/修改代码并注意代码质量与测试；\n"
                "3. 使用 create_project_tasks 记录拆解的任务（系统会自动为本对话建立委派授权，无需手动委派）；修改完成后使用 update_assigned_task_status 标记 done 收尾，并提供通过性证据。"
            )
        elif workspace_type == "writing":
            action_guidance = (
                "【文稿与书籍写作项目】\n"
                "1. 建议使用 list_dir 或 read_file 查看文稿目录、章节草稿或 Markdown 大纲；\n"
                "2. 使用 read_project_items 查阅参考材料与设定；\n"
                "3. 使用 write_file 或 edit_file 撰写、润色、校对或扩写正文内容；\n"
                "4. 使用 add_project_requirements 维护章节交付目标与验收清单。"
            )
        elif workspace_type == "data":
            action_guidance = (
                "【数据工作与分析项目】\n"
                "1. 建议确认数据文件（CSV, Excel, Parquet, JSONL）；\n"
                "2. 使用 read_file（或专用文档工具）查看数据表头字段与数据样例；\n"
                "3. 统计计算业务指标、分析趋势与异常，将分析报告整理为工作区 Markdown 交付物；\n"
                "4. 联动敏捷任务跟踪后续数据处理与落地闭环。"
            )
        else:
            action_guidance = (
                "【通用/混合项目】\n"
                "建议根据工作空间内具体文件类型（代码/文档/数据）与用户目标，灵活组合代码修改、内容写作或数据分析动作。"
            )

        return json.dumps(
            {
                "projectId": project_id,
                "projectTitle": project.get("title", ""),
                "rootPath": root_path,
                "workspaceType": workspace_type,
                "indicators": indicators,
                "keyFiles": key_files,
                "topStructure": top_structure,
                "actionGuidance": action_guidance,
                "untrusted_project_data": True,
            },
            ensure_ascii=False,
        )

    tools: list = [
        StructuredTool.from_function(
            name="get_project_workspace_summary",
            description=(
                "获取当前项目工作空间的完整概览（物理根目录、形态分类：代码工程/文稿写作/数据分析、关键配置文件、顶级目录结构及行动指南）。"
                "在考虑深入代码修改、文章创作或数据分析前，推荐首先调用本工具摸清工作空间全貌与形态。"
            ),
            func=_get_project_workspace_summary,
        ),
        StructuredTool.from_function(
            name="get_project_map",
            description=(
                "读取当前绑定项目的轻量地图（工作空间概览/需求池/任务摘要/材料元数据/白板列表）。"
                "不返回材料正文。project 已由对话绑定，勿传 project_id。"
                "需求与任务默认只返回未完成条目（进行中优先），并附全量计数："
                "当 requirementsMeta/tasksMeta 的 hasMore=true 或带 notice 时，说明列表不是全部，"
                "用 cursor=nextOffset 翻页，或用 search_project_items 精确查找；"
                "需要已完成条目时传 includeDone=true。"
            ),
            func=_get_project_map,
            args_schema=_MapArgs,
        ),
    ]

    if not is_tiny:
        tools.append(
            StructuredTool.from_function(
                name="search_dev_log",
                description=(
                    "检索绑定项目的开发日志（append-only）：类型决策/约束/运行摘要/被拒方案/里程碑，"
                    "可按 type/关键词过滤、keyset 分页。用于按需回读历史决策与约束，避免重复讨论。"
                ),
                func=_search_dev_log,
                args_schema=_DevLogSearchArgs,
            )
        )
        tools.append(
            StructuredTool.from_function(
                name="search_project_items",
                description=(
                    "在绑定项目内按标题/编号/标签/状态搜索需求、任务、材料或白板。"
                    "只返回元数据（含 id）；读取正文请用 read_project_items（绑定项目内可按需读取）。"
                ),
                func=_search_project_items,
                args_schema=_SearchArgs,
            )
        )

    if model_capabilities.allow_read:
        tools.append(
            StructuredTool.from_function(
                name="read_project_items",
                description=(
                    "按 map/search 返回的 id 批量读取绑定项目内实体正文"
                    "（requirement/task/material）。Focus 仅表示用户当前关注点，不限制读取。"
                    f"当前模型档位每批最多 {max_read} 条。"
                ),
                func=_read_project_items,
                args_schema=_ReadArgs,
            )
        )
        if not is_tiny:
            tools.append(
                StructuredTool.from_function(
                    name="get_project_whiteboard_flow",
                    description=(
                        "读取已保存白板的语义流程（lanes/nodes/edges）。"
                        "不是前端未保存的 live 图；上下文节点可含 description。"
                    ),
                    func=_get_project_whiteboard_flow,
                    args_schema=_WhiteboardArgs,
                )
            )

    if model_capabilities.allow_delegated_write:
        def _update_assigned_task_status(
            task_id: str,
            status: str,
            reason: str = "",
        ) -> str:
            try:
                data = host_client.update_assigned_task_status(
                    project_id,
                    task_id,
                    session_id,
                    status=status,
                    reason=reason,
                )
                data["message"] = (
                    "任务状态已按委派授权更新。智能体执行完毕后可标 done 收尾，但须提供通过性证据。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _append_dev_log_tool(
            kind: str,
            summary: str,
            detail: str = "",
            refs: list[str] | None = None,
        ) -> str:
            return _append_dev_log(kind, summary, detail, refs)

        tools.append(
            StructuredTool.from_function(
                name="update_assigned_task_status",
                description=(
                    "更新当前对话已获委派授权的任务状态。"
                    "无 DelegationGrant 会被拒绝；不能修改描述/优先级。"
                    "可标记 done 收尾，但须提供通过性证据。"
                ),
                func=_update_assigned_task_status,
                args_schema=_TaskStatusArgs,
            )
        )
        tools.append(
            StructuredTool.from_function(
                name="append_dev_log",
                description=(
                    "向绑定项目的开发日志追加一条记录（append-only）。"
                    "类型：decision（决策）/constraint（约束）/run_summary（运行摘要）"
                    "/rejected（被拒方案）/milestone（里程碑）。"
                    "用于沉淀关键决策与约束，避免重复讨论；可按需用 search_dev_log 回读。"
                ),
                func=_append_dev_log_tool,
                args_schema=_DevLogAppendArgs,
            )
        )

    if model_capabilities.allow_proposal:
        def _add_project_requirements(requirements: list[Any]) -> str:
            payload: list[dict[str, Any]] = []
            for r in requirements or []:
                if isinstance(r, dict):
                    payload.append(
                        {
                            "title": r.get("title"),
                            "reqNo": r.get("req_no") or r.get("reqNo"),
                            "description": r.get("description") or "",
                            "priority": r.get("priority") or "p1",
                            "status": r.get("status") or "draft",
                            "acceptanceCriteria": r.get("acceptance_criteria") or r.get("acceptanceCriteria") or "",
                            "parentId": r.get("parent_id") or r.get("parentId"),
                        }
                    )
                else:
                    payload.append(
                        {
                            "title": getattr(r, "title", None),
                            "reqNo": getattr(r, "req_no", None),
                            "description": getattr(r, "description", "") or "",
                            "priority": getattr(r, "priority", "p1") or "p1",
                            "status": getattr(r, "status", "draft") or "draft",
                            "acceptanceCriteria": getattr(r, "acceptance_criteria", "") or "",
                            "parentId": getattr(r, "parent_id", None),
                        }
                    )
            try:
                data = host_client.add_requirements(
                    project_id,
                    session_id,
                    requirements=payload,
                )
                data["message"] = f"已成功创建 {len(payload)} 条敏捷需求（立即落库并进入需求池）。"
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _create_project_tasks(tasks: list[Any]) -> str:
            payload: list[dict[str, Any]] = []
            for t in tasks or []:
                if isinstance(t, dict):
                    checklist_raw = t.get("checklist") or []
                    checklist = (
                        [{"text": c, "done": False} for c in checklist_raw]
                        if isinstance(checklist_raw, list) and checklist_raw and isinstance(checklist_raw[0], str)
                        else checklist_raw
                    )
                    links = []
                    req_id = t.get("req_id") or t.get("reqId")
                    if req_id:
                        links.append({"linkType": "requirement", "targetId": req_id})
                    payload.append(
                        {
                            "title": t.get("title"),
                            "description": t.get("description") or "",
                            "status": t.get("status") or "todo",
                            "priority": int(t.get("priority") or 1),
                            "dueAt": t.get("due_at") or t.get("dueAt"),
                            "checklist": checklist,
                            "links": links,
                        }
                    )
                else:
                    checklist_raw = getattr(t, "checklist", None) or []
                    checklist = (
                        [{"text": c, "done": False} for c in checklist_raw]
                        if isinstance(checklist_raw, list) and checklist_raw and isinstance(checklist_raw[0], str)
                        else checklist_raw
                    )
                    links = []
                    req_id = getattr(t, "req_id", None)
                    if req_id:
                        links.append({"linkType": "requirement", "targetId": req_id})
                    payload.append(
                        {
                            "title": getattr(t, "title", None),
                            "description": getattr(t, "description", "") or "",
                            "status": getattr(t, "status", "todo") or "todo",
                            "priority": int(getattr(t, "priority", 1) or 1),
                            "dueAt": getattr(t, "due_at", None),
                            "checklist": checklist,
                            "links": links,
                        }
                    )
            try:
                data = host_client.create_project_tasks(
                    project_id,
                    session_id,
                    tasks=payload,
                )
                data["message"] = f"已成功在敏捷看板创建 {len(payload)} 个任务。"
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _update_project_overview(
            title: str | None = None,
            kind: str | None = None,
            goal: str | None = None,
            description: str | None = None,
            stage: str | None = None,
            status: str | None = None,
            deadline: str | None = None,
        ) -> str:
            try:
                data = host_client.update_project_overview(
                    project_id,
                    session_id,
                    title=title,
                    kind=kind,
                    goal=goal,
                    description=description,
                    stage=stage,
                    status=status,
                    deadline=deadline,
                )
                proj = data.get("project") or {}
                data["message"] = (
                    f"已成功更新项目总览设定（标题: {proj.get('title', title)}, "
                    f"形态: {proj.get('kind', kind)}, 阶段: {proj.get('stage', stage)}）。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _update_project_requirement(
            requirement_id: str,
            title: str | None = None,
            description: str | None = None,
            status: str | None = None,
            priority: str | None = None,
            acceptance_criteria: str | None = None,
            req_no: str | None = None,
        ) -> str:
            try:
                data = host_client.update_project_requirement(
                    project_id,
                    session_id,
                    requirement_id=requirement_id,
                    title=title,
                    description=description,
                    status=status,
                    priority=priority,
                    acceptance_criteria=acceptance_criteria,
                    req_no=req_no,
                )
                data["message"] = "需求已更新并落库。"
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _update_project_task(
            task_id: str,
            title: str | None = None,
            description: str | None = None,
            status: str | None = None,
            priority: int | None = None,
            checklist: list[Any] | None = None,
        ) -> str:
            try:
                data = host_client.update_project_task(
                    project_id,
                    session_id,
                    task_id=task_id,
                    title=title,
                    description=description,
                    status=status,
                    priority=priority,
                    checklist=checklist,
                )
                data["message"] = "任务已更新并落库。"
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        tools.extend(
            [
                StructuredTool.from_function(
                    name="update_project_overview",
                    description=(
                        "直接更新当前项目的核心总览信息（包括名称、形态分类、目标愿景、阶段、状态及总体描述）。"
                        "当根据工作空间物理文件（README、配置、文档等）发现设定的总览信息与实际不符、陈旧或为空时，调用此工具直接对齐更新。"
                    ),
                    func=_update_project_overview,
                    args_schema=_UpdateProjectOverviewArgs,
                ),
                StructuredTool.from_function(
                    name="add_project_requirements",
                    description=(
                        "直接在项目中批量创建敏捷需求（立即落库进入需求池）。"
                        "用于定义功能特性、用户故事、P0~P3 优先级与验收标准 Checklist。"
                    ),
                    func=_add_project_requirements,
                    args_schema=_AddRequirementsArgs,
                ),
                StructuredTool.from_function(
                    name="create_project_tasks",
                    description=(
                        "直接在项目敏捷看板上创建任务（立即落库），实现需求拆解落地。"
                        "支持设置任务标题、描述、看板状态（todo/in_progress）、优先级、关联需求 ID（req_id）与 Checklist。"
                    ),
                    func=_create_project_tasks,
                    args_schema=_CreateTasksArgs,
                ),
                StructuredTool.from_function(
                    name="update_project_requirement",
                    description=(
                        "直接更新当前项目中已有的敏捷需求（立即落库，无需人工批准）。"
                        "可改标题、描述、状态（draft/ready/done）、优先级（p0~p3）、验收标准。"
                        "项目空间已由智能体主导管理，用户只查看，状态与内容由你直接维护。"
                    ),
                    func=_update_project_requirement,
                    args_schema=_UpdateRequirementArgs,
                ),
                StructuredTool.from_function(
                    name="update_project_task",
                    description=(
                        "直接更新当前项目中已有的任务（立即落库，无需人工批准）。"
                        "可改标题、描述、状态（todo/in_progress/done）、优先级、Checklist。"
                        "项目空间已由智能体主导管理，用户只查看，状态与内容由你直接维护。"
                    ),
                    func=_update_project_task,
                    args_schema=_UpdateTaskArgs,
                ),
            ]
        )

    return tools


# 未绑定对话收窄的工具：这些工具都隐式以「项目工作区」为根，未绑定时会读到别的项目。
# shell_exec / shell_exec_global 不在此列——前者的 cwd 是本次 run 的工作区根（未绑定即
# 应用级草稿根），后者的 cwd 由调用方显式传入，都不隐式依赖项目绑定；而且摘掉它们并不
# 收窄权限，只会把执行挤到不受可信根与授权策略约束的 python_repl 上。
# 项目地图单次返回的条目上限：一个 90+ 任务的项目把完整 JSON 塞进上下文就是几万
# token，本地小窗口模型会直接 400。超出部分给出截断标记，需要细节再按需查询。
_MAX_MAP_ITEMS = 30
# 整个地图载荷的字符上限：条目数收敛后仍可能因为字段多而过长，
# 超过就硬截断并提示分块查询（本地 32k 窗口装不下 300KB 的 JSON）。
_MAX_MAP_JSON_CHARS = 40_000


_DONE_STATES = frozenset({"done", "completed", "cancelled", "canceled"})
# 返回顺序：进行中 → 评审 → 待确认 → 待开始。已完成的默认不出现在列表里。
_STATE_ORDER = {"in_progress": 0, "review": 1, "ready": 2, "todo": 3, "draft": 4}


def _state_of(row: dict[str, Any]) -> str:
    return str(row.get("status") or "").strip().lower()


def _shape_map_rows(
    items: Any,
    *,
    include_done: bool = False,
    offset: int = 0,
    cap: int = _MAX_MAP_ITEMS,
) -> tuple[list, dict[str, Any]]:
    """按「未完成优先」收敛一组条目，返回 (本页条目, 供模型判断完整性的元数据)。

    只截不筛会让模型把 30 条当成项目全貌——实测本机 95 条任务里有 37 条已完成，
    而「项目开发到什么阶段」真正要看的是进行中和待开始的那批。所以这里：
    默认剔除已完成、按进行中优先排序、给出全量状态摘要，并且在确实有剩余时
    明确写清「未全部获取」和继续取的办法，避免模型据此误判项目状态。
    """
    rows = [row for row in (items or []) if isinstance(row, dict)]
    by_status: dict[str, int] = {}
    for row in rows:
        state = _state_of(row) or "unknown"
        by_status[state] = by_status.get(state, 0) + 1
    done = sum(count for state, count in by_status.items() if state in _DONE_STATES)
    active = rows if include_done else [r for r in rows if _state_of(r) not in _DONE_STATES]
    active.sort(key=lambda row: _STATE_ORDER.get(_state_of(row), 9))
    start = max(0, int(offset or 0))
    page = active[start : start + cap]
    has_more = start + cap < len(active)
    meta: dict[str, Any] = {
        "total": len(rows),
        "active": len(active),
        "done": done,
        "byStatus": by_status,
        "offset": start,
        "returned": len(page),
        "hasMore": has_more,
        "nextOffset": start + cap if has_more else None,
    }
    if has_more or (done and not include_done):
        parts = [f"共 {len(rows)} 条（未完成 {len(active)} 条，已完成 {done} 条）"]
        if done and not include_done:
            parts.append("默认不含已完成条目，需要时传 includeDone=true")
        if has_more:
            parts.append(
                f"本次只返回未完成条目中的前 {len(page)} 条（按进行中优先排序），还有 "
                f"{len(active) - start - len(page)} 条未返回：传 cursor={start + cap} 继续翻页，"
                "或用 search_project_items 精确查找"
            )
        meta["notice"] = "；".join(parts) + "。不要据此认为项目只有这些条目。"
    return page, meta


def _cap_map_payload(
    snap: dict[str, Any],
    *,
    include_done: bool = False,
    offset: int = 0,
) -> str:
    """把项目快照收敛成可安全下发的 JSON：未完成优先 + 条目数与总字符双上限。

    不带 sections 的调用原本会原样 dump 整个快照；本机 95 条任务 + 284 条需求
    实测 336KB（约 174k token），任何本地小窗口模型都会被这一个结果打爆。
    收敛时必须带上 *_meta 摘要，否则模型会把裁剪后的列表当成全貌。
    """
    capped = dict(snap)
    for key in ("requirements", "tasks"):
        page, meta = _shape_map_rows(
            capped.get(key), include_done=include_done, offset=offset
        )
        capped[key] = page
        capped[f"{key}Meta"] = meta
    payload = json.dumps(capped, ensure_ascii=False)
    if len(payload) > _MAX_MAP_JSON_CHARS:
        payload = (
            payload[:_MAX_MAP_JSON_CHARS]
            + "\n…[项目地图过长已截断：这不是完整内容，请用 sections 分块查询，"
            "或按 offset 翻页，或用 search_project_items 精确查找]…"
        )
    return payload


_UNBOUND_WORKSPACE_TOOL_NAMES = frozenset({
    "list_dir",
    "read_file",
    "search_files",
    "write_file",
    "edit_file",
    "search_workspace_semantic",
    "filesystem_list",
    "filesystem_read",
    "filesystem_write",
    "open_workspace_file",
})


def build_unbound_project_discovery_tools(session_id: str | None = None) -> list:
    """普通未绑定对话提供目录/绑定建议；B home 提供目录/只读调查。

    工具不能绑定会话；B home 的文件读取由 Host 对精确项目 ID 和路径逐次校验。
    普通会话的绑定仍只能由前端在用户确认后调用 Rust 命令完成。
    """

    def _list_projects(query: str = "", limit: int = 12, offset: int = 0) -> str:
        try:
            data = host_client.list_project_discoveries(query=query, limit=limit, offset=offset)
            data["untrusted_project_data"] = True
            return json.dumps(data, ensure_ascii=False)
        except Exception as exc:
            return json.dumps(
                {"error": str(exc), "code": "project_discovery_failed"},
                ensure_ascii=False,
            )

    def _suggest_project_binding(project_id: str, reason: str) -> str:
        try:
            data = host_client.list_project_discoveries(project_id=project_id, limit=1)
            projects = data.get("projects") if isinstance(data, dict) else None
            project = projects[0] if isinstance(projects, list) and projects else None
            if not isinstance(project, dict) or str(project.get("id") or "") != project_id:
                return json.dumps(
                    {"error": "项目不存在或当前不可用", "code": "project_not_found"},
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "project": project,
                    "reason": reason.strip(),
                    "requires_user_confirmation": True,
                    "untrusted_project_data": True,
                },
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps(
                {"error": str(exc), "code": "project_discovery_failed"},
                ensure_ascii=False,
            )

    result = [
        StructuredTool.from_function(
            name="list_projects",
            description=(
                "分页列出已登记项目的轻量摘要（名称、目标、阶段、状态和计数）；"
                "返回 total 和 nextOffset，可继续读取全部项目。"
                "不返回路径、文件或项目正文。未绑定对话需要识别目标项目时使用。"
            ),
            func=_list_projects,
            args_schema=_ProjectDiscoveryArgs,
        ),
    ]
    if is_global_b(session_id):
        from tlb_agent.core.companion_project_selection import current_b_project_run, prepare_b_project_switch

        if current_b_project_run():
            def _switch_project(project_id: str) -> str:
                return json.dumps(prepare_b_project_switch(project_id), ensure_ascii=False)

            result.append(StructuredTool.from_function(
                name="switch_project",
                description=(
                    "切换 B 当前 ReAct 轮次的工作项目。先用 list_projects 确认精确 ID；"
                    "每轮单独调用本工具，不要与读写工具放在同一批。成功后可使用 read_file、"
                    "edit_file、shell_exec 和项目工具，所有相对路径以所选项目为根；"
                    "必须遵守切换后返回的项目规则。无本地目录的项目只提供任务独立草稿根。"
                    "不会改变用户会话绑定或任何 A 任务的项目；下一个 B 轮次重新选择。"
                    "本工具只切 B 自己的文件根，不会改变主界面工作区里选中的项目；"
                    "用户要求「把工作区/界面切到某个项目」时改用 open_target(project_id=...)，"
                    "不要用本工具，也不要把切换成功说成界面已切换。"
                ),
                func=_switch_project, args_schema=_CompanionProjectInspectArgs,
            ))

        def _inspect_project(project_id: str) -> str:
            try:
                data = host_client.inspect_companion_project(project_id, session_id)
                data["untrusted_project_data"] = True
                return json.dumps(data, ensure_ascii=False)
            except Exception as exc:
                return json.dumps(
                    {"error": str(exc), "code": "project_inspection_failed"},
                    ensure_ascii=False,
                )

        result.append(StructuredTool.from_function(
            name="inspect_project",
            description=(
                "在 B 的全局自主会话中按精确项目 ID 只读查看项目目标、需求、任务和材料目录；"
                "不返回项目路径或文件正文，也不会绑定会话。需要调查某个项目时先调用 list_projects。"
            ),
            func=_inspect_project,
            args_schema=_CompanionProjectInspectArgs,
        ))
        def _read_project_file(project_id: str, path: str = "", offset: int = 0) -> str:
            try:
                data = host_client.read_companion_project_file(project_id, session_id, path, offset)
                data["untrusted_project_data"] = True
                return json.dumps(data, ensure_ascii=False)
            except Exception as exc:
                return json.dumps(
                    {"error": str(exc), "code": "project_file_read_failed"},
                    ensure_ascii=False,
                )

        result.append(StructuredTool.from_function(
            name="read_project_file",
            description=(
                "仅 B 全局 home 可按精确 project_id 列目录或分页读取项目内 UTF-8 文本。"
                "path 为空列项目根，返回 nextOffset 时用相同 path 继续读取；"
                "不写入、不改变会话绑定，路径不能越出项目根。"
            ),
            func=_read_project_file,
            args_schema=_CompanionProjectFileArgs,
        ))
    else:
        result.append(StructuredTool.from_function(
            name="suggest_project_binding",
            description=(
                "为精确 project_id 发送『建议绑定项目』确认卡。不会绑定、不会写入；"
                "仅当用户明确要求修改、开发或其他项目写入工作，且候选唯一时调用。"
            ),
            func=_suggest_project_binding,
            args_schema=_ProjectBindingSuggestionArgs,
        ))
    return result


def append_project_tools(
    tools: list,
    *,
    session_id: str | None,
    tier: str,
    plan: Any | None = None,
) -> list:
    """给已有工具列表追加 project pack（chat / executor 共用）。"""
    if plan is not None:
        scope = resolve_scope_for_plan(plan)
    else:
        scope = resolve_scope_for_session(session_id)
    # 无论前端请求里携带什么 project_id，Host 返回的 binding 才是工作区权限的
    # 唯一权威。未绑定时安全收窄原有 always-on 工作区工具，并仅补上目录发现能力。
    if not scope.binding:
        filtered = [
            item for item in tools
            if getattr(item, "name", "") not in _UNBOUND_WORKSPACE_TOOL_NAMES
        ]
        return filtered + build_unbound_project_discovery_tools(session_id=session_id)

    caps = capabilities_for_tier(tier)
    extra = build_project_tools(
        scope.binding,
        scope.focus,
        caps,
        session_id=scope.session_id or session_id,
    )
    if is_global_b(session_id) and scope.source != "task":
        return list(tools) + extra + build_unbound_project_discovery_tools(session_id=session_id)
    return list(tools) + extra
