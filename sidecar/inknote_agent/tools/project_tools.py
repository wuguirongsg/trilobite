"""项目工具包：统一 scope resolver + build_project_tools。

权限权威来自 Rust Host API（conversation binding/focus），不信任前端瞬时 scope。
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

from inknote_agent.core import host_client

logger = logging.getLogger(__name__)

ProjectCapability = Literal["none", "read", "delegated_write", "proposal"]


@dataclass
class ConversationProjectBinding:
    vault_id: str
    project_id: str
    bound_at: int = 0
    binding_version: int = 1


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


def resolve_scope_for_session(session_id: str | None) -> ResolvedProjectScope:
    if not session_id:
        return ResolvedProjectScope(None, None, None, "none")
    try:
        data = host_client.get_conversation_project_scope(session_id)
    except Exception as e:
        logger.warning("resolve_scope_for_session failed: %s", e)
        return ResolvedProjectScope(session_id, None, None, "none")
    binding = _parse_binding(data.get("binding"))
    focus = _parse_focus(data.get("focus"))
    return ResolvedProjectScope(session_id, binding, focus, "conversation" if binding else "none")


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
    lines = [
        f"# Project map (bound)",
        f"- id: {project.get('id')}",
        f"- title: {project.get('title')}",
        f"- goal: {project.get('goal')}",
        f"- status: {project.get('status')} / stage: {project.get('stage')}",
        f"- scope_revision: {snap.get('scopeRevision')}",
        "",
        f"## Materials ({len(snap.get('materials') or [])})",
    ]
    for m in (snap.get("materials") or [])[:30]:
        lines.append(f"- {m.get('id')}: {m.get('title')} [{m.get('sourceType')}]")
    lines.append(f"\n## Context ({len(snap.get('contextItems') or [])})")
    for c in (snap.get("contextItems") or [])[:30]:
        lines.append(f"- {c.get('id')}: {c.get('title')} ({c.get('typeKey')}, {c.get('status')})")
    lines.append(f"\n## Tasks ({len(snap.get('tasks') or [])})")
    for t in (snap.get("tasks") or [])[:40]:
        lines.append(f"- {t.get('id')}: {t.get('title')} [{t.get('status')}] p={t.get('priority')}")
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
        description="Optional sections: settings,structure,materials,context,tasks,whiteboards",
    )
    cursor: int | None = Field(default=None, description="Pagination offset for large lists")


class _SearchArgs(BaseModel):
    query: str = Field(description="Search query matched against titles/tags/status")
    kinds: list[str] | None = Field(
        default=None,
        description="Optional: materials,context,tasks,chapters,whiteboards",
    )
    cursor: int | None = Field(default=0, description="Result offset")
    limit: int | None = Field(default=20, description="Max results (1-50)")


class _ReadRef(BaseModel):
    kind: str = Field(description="material | context | task | chapter")
    id: str = Field(description="Entity id from project map/search")


class _ReadArgs(BaseModel):
    refs: list[_ReadRef] = Field(description="Focus items to read; max 5 per call for tiny/light")
    range: str | None = Field(
        default=None,
        description="Optional page/range for materials, e.g. page=1",
    )


class _WhiteboardArgs(BaseModel):
    whiteboard_id: str = Field(description="Whiteboard id from project map")


class _ContextCandidateArgs(BaseModel):
    type_key: str = Field(description="Context type key from project context types")
    title: str
    content: str = ""
    tags: list[str] | None = None
    linked_node_ids: list[str] | None = None
    source_material_ids: list[str] | None = None
    idempotency_key: str | None = Field(
        default=None,
        description="Stable key to prevent duplicate pending contexts on retry",
    )


class _StructureNodeSpec(BaseModel):
    title: str
    parent_id: str | None = Field(
        default=None,
        description="Existing deliverable node id; omit for root",
    )
    temp_id: str | None = Field(
        default=None,
        description="Local id for this batch so later nodes can set parent_temp_id",
    )
    parent_temp_id: str | None = Field(
        default=None,
        description="Parent temp_id from an earlier node in the same call",
    )
    summary: str | None = None
    idempotency_key: str | None = None


class _AddStructureNodesArgs(BaseModel):
    nodes: list[_StructureNodeSpec] = Field(
        description="Chapters/nodes to create immediately (max 30). Modify existing structure via propose_project_changes.",
    )


class _ChangeOp(BaseModel):
    kind: str = Field(
        description=(
            "Allowlist (modify only): structure.update_title | structure.update_summary | "
            "structure.replace_context_links | context.update | task.create | "
            "task.update_description | task.update_checklist. "
            "Rename a chapter with structure.update_title + patch.title. "
            "To add chapters use add_project_structure_nodes."
        )
    )
    target_id: str | None = None
    base_revision: str | None = Field(
        default=None,
        description="Target entity updatedAt from map/read; required for safe updates",
    )
    patch: dict[str, Any] = Field(default_factory=dict)


class _ProposeArgs(BaseModel):
    operations: list[_ChangeOp]
    reason: str
    evidence_refs: list[str] | None = None
    idempotency_key: str | None = None


class _StatusArgs(BaseModel):
    proposal_ids: list[str] | None = None


class _TaskStatusArgs(BaseModel):
    task_id: str = Field(description="Delegated task id")
    status: str = Field(
        description=(
            "Allowed: todo→in_progress; in_progress→need_material|need_rewrite|need_review; "
            "need_material|need_rewrite→in_progress. Cannot set done."
        )
    )
    reason: str = ""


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

    if allow is None or "materials" in allow:
        for m in snap.get("materials") or []:
            if match_text(m.get("title"), m.get("sourceType"), " ".join(m.get("tags") or [])):
                hits.append({"kind": "material", "id": m.get("id"), "title": m.get("title"), "meta": m})
    if allow is None or "context" in allow:
        for c in snap.get("contextItems") or []:
            if match_text(c.get("title"), c.get("typeKey"), c.get("status"), " ".join(c.get("tags") or [])):
                hits.append({"kind": "context", "id": c.get("id"), "title": c.get("title"), "meta": c})
    if allow is None or "tasks" in allow:
        for t in snap.get("tasks") or []:
            if match_text(t.get("title"), t.get("status")):
                hits.append({"kind": "task", "id": t.get("id"), "title": t.get("title"), "meta": t})
    if allow is None or "chapters" in allow:
        for ch in _flatten_chapters(snap.get("deliverables") or []):
            if match_text(ch.get("title"), ch.get("status"), ch.get("summary")):
                hits.append(ch)
    if allow is None or "whiteboards" in allow:
        for w in snap.get("whiteboards") or []:
            if match_text(w.get("name"), w.get("description")):
                hits.append({"kind": "whiteboard", "id": w.get("id"), "title": w.get("name"), "meta": w})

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

    def _get_project_map(sections: list[str] | None = None, cursor: int | None = None) -> str:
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
            if "structure" in allow:
                filtered["deliverables"] = snap.get("deliverables")
            if "materials" in allow:
                filtered["materials"] = snap.get("materials")
            if "context" in allow:
                filtered["contextItems"] = snap.get("contextItems")
            if "tasks" in allow:
                filtered["tasks"] = snap.get("tasks")
            if "whiteboards" in allow:
                filtered["whiteboards"] = snap.get("whiteboards")
            return json.dumps(filtered, ensure_ascii=False)
        # optional shallow pagination on materials list
        if cursor is not None:
            mats = snap.get("materials") or []
            start = max(0, int(cursor))
            snap["materials"] = mats[start : start + 50]
            snap["truncated"] = start + 50 < len(mats)
            snap["next_cursor"] = start + 50 if snap["truncated"] else None
        return json.dumps(snap, ensure_ascii=False)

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

            if kind in ("context", "task", "chapter"):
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

    tools: list = [
        StructuredTool.from_function(
            name="get_project_map",
            description=(
                "读取当前绑定项目的轻量地图（设置/结构/材料元数据/上下文元数据/任务摘要/白板列表）。"
                "不返回材料或上下文正文。project 已由对话绑定，勿传 project_id。"
            ),
            func=_get_project_map,
            args_schema=_MapArgs,
        ),
        StructuredTool.from_function(
            name="search_project_items",
            description=(
                "在绑定项目内按标题/标签/状态搜索材料、上下文、任务、章节或白板。"
                "只返回元数据（含 id）；读取正文请用 read_project_items（绑定项目内可按需读取）。"
            ),
            func=_search_project_items,
            args_schema=_SearchArgs,
        ),
    ]

    if model_capabilities.allow_read:
        tools.append(
            StructuredTool.from_function(
                name="read_project_items",
                description=(
                    "按 map/search 返回的 id 批量读取绑定项目内实体正文"
                    "（material/context/task/chapter）。Focus 仅表示用户当前关注点，不限制读取。"
                    f"当前模型档位每批最多 {max_read} 条。"
                ),
                func=_read_project_items,
                args_schema=_ReadArgs,
            )
        )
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
                    "任务状态已按委派授权更新。完成产物请标 need_review，不要标 done。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        tools.append(
            StructuredTool.from_function(
                name="update_assigned_task_status",
                description=(
                    "更新当前对话已获委派授权的任务状态。"
                    "无 DelegationGrant 会被拒绝；不能修改描述/优先级，也不能标记 done。"
                ),
                func=_update_assigned_task_status,
                args_schema=_TaskStatusArgs,
            )
        )

    if model_capabilities.allow_proposal:
        def _add_project_structure_nodes(nodes: list[Any]) -> str:
            payload: list[dict[str, Any]] = []
            for n in nodes or []:
                if isinstance(n, dict):
                    key = (n.get("idempotency_key") or n.get("idempotencyKey") or "").strip()
                    if not key:
                        key = str(uuid.uuid4())
                    payload.append(
                        {
                            "title": n.get("title"),
                            "parentId": n.get("parent_id") or n.get("parentId"),
                            "tempId": n.get("temp_id") or n.get("tempId"),
                            "parentTempId": n.get("parent_temp_id") or n.get("parentTempId"),
                            "summary": n.get("summary"),
                            "idempotencyKey": key,
                        }
                    )
                else:
                    key = (getattr(n, "idempotency_key", None) or "").strip() or str(uuid.uuid4())
                    payload.append(
                        {
                            "title": getattr(n, "title", None),
                            "parentId": getattr(n, "parent_id", None),
                            "tempId": getattr(n, "temp_id", None),
                            "parentTempId": getattr(n, "parent_temp_id", None),
                            "summary": getattr(n, "summary", None),
                            "idempotencyKey": key,
                        }
                    )
            try:
                data = host_client.add_structure_nodes(
                    project_id,
                    session_id,
                    nodes=payload,
                )
                data["message"] = (
                    "结构节点已直接创建（status=planning）。"
                    "修改已有节点摘要/关联请用 propose_project_changes，勿声称已修改既有结构。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _add_project_context_candidate(
            type_key: str,
            title: str,
            content: str = "",
            tags: list[str] | None = None,
            linked_node_ids: list[str] | None = None,
            source_material_ids: list[str] | None = None,
            idempotency_key: str | None = None,
        ) -> str:
            key = (idempotency_key or "").strip() or str(uuid.uuid4())
            try:
                data = host_client.create_context_candidate(
                    project_id,
                    session_id,
                    type_key=type_key,
                    title=title,
                    content=content,
                    tags=tags,
                    linked_node_ids=linked_node_ids,
                    source_material_ids=source_material_ids,
                    idempotency_key=key,
                )
                data["message"] = (
                    "候选上下文已进入 pending，用户确认前不要当作正式上下文使用。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _propose_project_changes(
            operations: list[Any],
            reason: str,
            evidence_refs: list[str] | None = None,
            idempotency_key: str | None = None,
        ) -> str:
            key = (idempotency_key or "").strip() or str(uuid.uuid4())
            ops_payload: list[dict[str, Any]] = []
            for op in operations or []:
                if isinstance(op, dict):
                    ops_payload.append(
                        {
                            "kind": op.get("kind"),
                            "targetId": op.get("target_id") or op.get("targetId"),
                            "baseRevision": op.get("base_revision") or op.get("baseRevision"),
                            "patch": op.get("patch") or {},
                        }
                    )
                else:
                    ops_payload.append(
                        {
                            "kind": getattr(op, "kind", None),
                            "targetId": getattr(op, "target_id", None),
                            "baseRevision": getattr(op, "base_revision", None),
                            "patch": getattr(op, "patch", {}) or {},
                        }
                    )
            try:
                data = host_client.create_change_proposal(
                    project_id,
                    session_id,
                    operations=ops_payload,
                    reason=reason,
                    idempotency_key=key,
                    evidence_refs=evidence_refs,
                )
                data["message"] = (
                    "已提交修改建议（pending），尚未应用到项目；请用 get_project_change_status 查询，勿声称已修改。"
                )
                return json.dumps(data, ensure_ascii=False)
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "write_failed", "status": "error"},
                    ensure_ascii=False,
                )

        def _get_project_change_status(proposal_ids: list[str] | None = None) -> str:
            try:
                rows = host_client.get_change_proposal_status(
                    project_id, session_id, proposal_ids
                )
                return json.dumps(
                    {
                        "proposals": rows,
                        "count": len(rows),
                        "untrusted_project_data": True,
                    },
                    ensure_ascii=False,
                )
            except Exception as e:
                return json.dumps(
                    {"error": str(e), "code": "read_failed"},
                    ensure_ascii=False,
                )

        tools.extend(
            [
                StructuredTool.from_function(
                    name="add_project_structure_nodes",
                    description=(
                        "直接新增项目结构章节/节点（立即落库，status=planning），用于全局大纲规划。"
                        "可用 temp_id/parent_temp_id 在一次调用内搭树。"
                        "修改已有节点摘要或上下文关联请用 propose_project_changes（需用户批准）。"
                        "不能删除或重排节点。"
                    ),
                    func=_add_project_structure_nodes,
                    args_schema=_AddStructureNodesArgs,
                ),
                StructuredTool.from_function(
                    name="add_project_context_candidate",
                    description=(
                        "新增候选上下文，直接进入 pending 审阅区；用户确认前不是正式上下文。"
                        "不要声称已写入正式设定。"
                    ),
                    func=_add_project_context_candidate,
                    args_schema=_ContextCandidateArgs,
                ),
                StructuredTool.from_function(
                    name="propose_project_changes",
                    description=(
                        "提交项目变更提案（章节改名 structure.update_title、摘要、上下文链接、"
                        "上下文更新、任务创建与描述清单）。不会立即落库，需用户批准。"
                        "新增章节请用 add_project_structure_nodes。"
                    ),
                    func=_propose_project_changes,
                    args_schema=_ProposeArgs,
                ),
                StructuredTool.from_function(
                    name="get_project_change_status",
                    description="查询 ProjectChangeProposal 状态（pending/approved/rejected/stale）。",
                    func=_get_project_change_status,
                    args_schema=_StatusArgs,
                ),
            ]
        )

    return tools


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
    caps = capabilities_for_tier(tier)
    extra = build_project_tools(
        scope.binding,
        scope.focus,
        caps,
        session_id=scope.session_id or session_id,
    )
    if not extra:
        return tools
    return list(tools) + extra

