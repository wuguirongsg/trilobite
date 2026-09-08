import asyncio
import json
import logging
import os
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from inknote_agent.agents.ingest_agent import run_ingest
from inknote_agent.agents.research_agent import generate_chat_title, run_chat
from inknote_agent.autonomy import PerceptEvent, get_autonomy_runtime
from inknote_agent.autonomy.scheduler import AutonomyScheduler
from inknote_agent.autonomy.sensors.test_run import TestRunReport
from inknote_agent.core.auth_gate import resolve_auth
from inknote_agent.core.inference import get_reasoning_capabilities
from inknote_agent.core.settings import AgentSettings
from inknote_agent.core.models import (
    ChatRequest,
    ChatTitleRequest,
    ChatTitleResponse,
    DeleteIndexedDocumentRequest,
    EpubChapterOut,
    EpubImportRequest,
    IndexDocumentRequest,
    IndexNoteRequest,
    IngestRequest,
    LatexExportRequest,
)
from inknote_agent.core.run_cancellation import cancelable_stream, run_cancellation_registry
from inknote_agent.component_runtime import (
    SCIENCE_PACKAGES,
    SOLVER_PACKAGES,
    activate_component,
    pip_install_command,
)
from inknote_agent.note_operations.models import NoteOperation, NoteOperationStartRequest
from inknote_agent.note_operations.service import note_operation_service
from inknote_agent.plans.executor import run_plan_executor
from inknote_agent.plans.models import PlanCreateRequest, PlanListItem, PlanRun, PlanRunRequest, PlanStepRunRequest, PlanStepStatusUpdate
from inknote_agent.plans.runner import run_plan_step
from inknote_agent.plans.storage import PlanStore
from inknote_agent.rag.store import WorkspaceSemanticIndex
from inknote_agent.rag.index_scheduler import NoteIndexScheduler
from inknote_agent.rag.zim_library import ZimBook, ZimLibrary
from inknote_agent.skills_loader import (
    create_skill,
    delete_skill,
    install_skills_from_github,
    list_all_skills,
    load_enabled_config,
    load_skill_prompt,
    set_skill_enabled,
)
from inknote_agent.tools.documents import extract_pdf_text, extract_word_markdown
from inknote_agent.tools.latex_export import run_latex_export
from inknote_agent.tools.latex_runtime import detect_latex_environment
from inknote_agent.solver_worker_client import get_solver_status

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    scheduler: AutonomyScheduler | None = None
    try:
        scheduler = AutonomyScheduler(get_autonomy_runtime())
        await scheduler.start()
    except RuntimeError:
        logger.warning("autonomy scheduler disabled: app data directory is not configured")
    try:
        yield
    finally:
        if scheduler is not None:
            await scheduler.stop()


app = FastAPI(title="Trilobite Agent", version="0.1.0", lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class AutonomyEventRequest(BaseModel):
    source: str
    kind: str
    summary: str
    salience: float = Field(default=0.5, ge=0, le=1)
    novelty: float = Field(default=0.5, ge=0, le=1)
    confidence: float = Field(default=0.8, ge=0, le=1)
    cost: float = Field(default=0.0, ge=0, le=1)
    risk: float = Field(default=0.0, ge=0, le=1)
    dedupe_key: str = ""
    payload_ref: str = ""
    related_goal_ids: list[str] = Field(default_factory=list)


class TestRunRequest(BaseModel):
    command: str
    exit_code: int
    error_type: str | None = None
    log_excerpt: str | None = None
    log_ref: str | None = None


class WebInterestsRequest(BaseModel):
    topics: list[str] = Field(default_factory=list)


def _record_autonomy_event(**kwargs) -> dict | None:
    """Best-effort observer: autonomy telemetry must never break /chat."""
    try:
        candidate = get_autonomy_runtime().ingest(PerceptEvent(**kwargs))
        return candidate.as_dict() if candidate else None
    except Exception:
        traceback.print_exc()
        return None


def _parse_sse_payload(chunk: str) -> dict | None:
    if not isinstance(chunk, str):
        return None
    for line in chunk.splitlines():
        if line.startswith("data:"):
            try:
                value = json.loads(line[5:].strip())
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


async def _observe_chat(req: ChatRequest):
    """Mirror chat events into the Generation-0 reflex engine."""
    user_message = next(
        (message for message in reversed(req.messages) if message.role == "user"),
        None,
    )
    if user_message is not None:
        _record_autonomy_event(
            source="user",
            kind="user_input",
            summary=user_message.content[:1000],
            salience=0.55,
            novelty=0.55,
            confidence=1.0,
            dedupe_key=f"chat:{req.session_id}:{user_message.content[:160]}",
            payload_ref=f"chat:{req.session_id}",
        )

    async for chunk in run_chat(req):
        payload = _parse_sse_payload(chunk)
        event_type = str((payload or {}).get("type") or "")
        if event_type == "tool_end":
            tool_name = str(payload.get("name") or "unknown")
            output = str(payload.get("output") or "")
            lowered = output.lower()
            failed = any(
                marker in lowered
                for marker in ("error", "exception", "failed", "失败", "错误", "超时")
            )
            _record_autonomy_event(
                source="tool",
                kind="tool_failure" if failed else "tool_result",
                summary=f"{tool_name}: {output[:600]}",
                salience=0.85 if failed else 0.45,
                novelty=0.65,
                confidence=0.9,
                dedupe_key=f"tool:{tool_name}:{'failure' if failed else 'result'}",
                payload_ref=f"chat:{req.session_id}",
            )
        elif event_type == "done":
            _record_autonomy_event(
                source="self",
                kind="task_completed",
                summary="Chat run completed",
                salience=0.35,
                novelty=0.25,
                confidence=1.0,
                dedupe_key=f"chat-completed:{req.session_id}",
                payload_ref=f"chat:{req.session_id}",
            )
        elif event_type == "error":
            _record_autonomy_event(
                source="self",
                kind="task_blocked",
                summary=str(payload.get("message") or "Chat run failed")[:1000],
                salience=0.95,
                novelty=0.75,
                confidence=1.0,
                dedupe_key="chat-runtime-error",
                payload_ref=f"chat:{req.session_id}",
            )
        yield chunk


async def _index_note_in_background(req: IndexNoteRequest) -> int:
    """Run the CPU-bound embedder off FastAPI's event loop."""
    return await asyncio.to_thread(
        WorkspaceSemanticIndex.get().index_document,
        req.note_id,
        req.title,
        req.content,
    )


# Autosave may produce several revisions of a large note within seconds.  Keep
# only the latest revision and run one embedding batch at a time so ONNX/FastEmbed
# cannot build overlapping high-memory batches.
_note_index_scheduler = NoteIndexScheduler(_index_note_in_background)


# ── 基础 ──────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health() -> dict:
    """Rust sidecar 管理器在 spawn 后轮询此接口，收到 {"status": "ok"} 才认为 sidecar 就绪。"""
    return {"status": "ok"}


@app.get("/autonomy/state")
async def autonomy_state() -> dict:
    """Expose the observe-only reflex state for inspection and replay tooling."""
    return get_autonomy_runtime().snapshot()


@app.post("/autonomy/events")
async def autonomy_event(req: AutonomyEventRequest) -> dict:
    """Accept a normalized event from a future sensor adapter."""
    candidate = get_autonomy_runtime().ingest(
        PerceptEvent(
            source=req.source,
            kind=req.kind,
            summary=req.summary,
            salience=req.salience,
            novelty=req.novelty,
            confidence=req.confidence,
            cost=req.cost,
            risk=req.risk,
            dedupe_key=req.dedupe_key,
            payload_ref=req.payload_ref,
            related_goal_ids=tuple(req.related_goal_ids),
        )
    )
    return {
        "accepted": True,
        "candidate": candidate.as_dict() if candidate else None,
        "state": get_autonomy_runtime().snapshot(),
    }


@app.post("/autonomy/tick")
async def autonomy_tick() -> dict:
    """Apply time decay and wake due goals without running the cognitive Agent."""
    return get_autonomy_runtime().tick()


@app.post("/autonomy/scheduler/pause")
async def pause_autonomy_scheduler() -> dict:
    return get_autonomy_runtime().set_scheduler_paused(True)


@app.post("/autonomy/scheduler/resume")
async def resume_autonomy_scheduler() -> dict:
    return get_autonomy_runtime().set_scheduler_paused(False)


@app.put("/autonomy/interests")
async def set_autonomy_interests(req: WebInterestsRequest) -> dict:
    return get_autonomy_runtime().set_web_interests(req.topics)


@app.post("/autonomy/sensors/web-world/poll")
async def poll_web_world_sensor() -> dict:
    return get_autonomy_runtime().poll_web_world()


@app.post("/autonomy/sensors/test-run")
async def ingest_test_run_sensor(req: TestRunRequest) -> dict:
    """Accept a structured test/process result without going through /chat."""
    try:
        candidate = get_autonomy_runtime().ingest_test_run(
            TestRunReport(
                command=req.command,
                exit_code=req.exit_code,
                error_type=req.error_type,
                log_excerpt=req.log_excerpt,
                log_ref=req.log_ref,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "accepted": True,
        "candidate": candidate.as_dict() if candidate else None,
        "state": get_autonomy_runtime().snapshot(),
    }


def _transition_autonomy_goal(goal_id: str, action: str) -> dict:
    try:
        goal = get_autonomy_runtime().transition_goal(goal_id, action)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Autonomy goal not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "goal": goal.as_dict(),
        "state": get_autonomy_runtime().snapshot(),
    }


@app.post("/autonomy/goals/{goal_id}/pause")
async def pause_autonomy_goal(goal_id: str) -> dict:
    return _transition_autonomy_goal(goal_id, "pause")


@app.post("/autonomy/goals/{goal_id}/resume")
async def resume_autonomy_goal(goal_id: str) -> dict:
    return _transition_autonomy_goal(goal_id, "resume")


@app.post("/autonomy/goals/{goal_id}/dismiss")
async def dismiss_autonomy_goal(goal_id: str) -> dict:
    return _transition_autonomy_goal(goal_id, "dismiss")


def _feedback_attention(item_id: str, action: str) -> dict:
    try:
        return get_autonomy_runtime().feedback_attention(item_id, action)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Attention item not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/autonomy/attention/{item_id}/adopt")
async def adopt_autonomy_attention(item_id: str) -> dict:
    return _feedback_attention(item_id, "adopt")


@app.post("/autonomy/attention/{item_id}/ignore")
async def ignore_autonomy_attention(item_id: str) -> dict:
    return _feedback_attention(item_id, "ignore")


@app.get("/latex/environment")
async def latex_environment(force: bool = False) -> dict:
    """Report local LaTeX/TikZ readiness; never downloads or installs anything."""
    return await asyncio.to_thread(detect_latex_environment, force=force)


@app.get("/llm/capabilities")
async def llm_capabilities(
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    settings = AgentSettings()
    return get_reasoning_capabilities(
        provider or settings.inknote_llm_provider,
        model or settings.inknote_llm_model,
    ).as_dict()


# ── 采集 ──────────────────────────────────────────────────────────────────────

@app.post("/ingest")
async def ingest(req: IngestRequest) -> StreamingResponse:
    """触发 URL/文件采集任务，SSE 流式返回进度与结果。

    调用时机：用户在采集面板提交链接或文件路径，Rust 转发到此接口。
    流事件格式：{"type": "progress"|"result"|"error", ...}
    """
    return StreamingResponse(run_ingest(req), media_type="text/event-stream", headers=_SSE_HEADERS)


# ── 对话 ──────────────────────────────────────────────────────────────────────

@app.post("/chat")
async def chat(req: ChatRequest) -> StreamingResponse:
    """普通 Agent 对话，SSE 流式返回 token、工具调用事件和最终消息。

    调用时机：AgentPanel 用户发送消息时由前端直接调用，是唯一的发送入口——
    是否需要先调研/反问、是否要建计划/改计划/推进计划，均由 Agent 根据
    research_agent 的核心契约、档位策略和当前绑定工具在循环内自主判断，
    不再有外部分类器预先分流。
    流事件格式：{"type": "token"|"tool_start"|"tool_end"|"auth_required"|"done", ...}
    """
    return StreamingResponse(
        cancelable_stream(req.run_id, _observe_chat(req)),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str) -> dict:
    """Stop one foreground SSE task; completed work is intentionally retained."""
    return {"run_id": run_id, "cancelled": run_cancellation_registry.cancel(run_id)}


@app.post("/chat/title")
async def chat_title(req: ChatTitleRequest) -> ChatTitleResponse:
    """为已有对话生成标题（一次性调用，非流式）。

    调用时机：对话第一轮结束后，前端异步调用以更新侧边栏标题。
    """
    return ChatTitleResponse(title=await generate_chat_title(req))


# ── 长笔记操作 ───────────────────────────────────────────────────────────────

@app.post("/note-operations")
async def start_note_operation(req: NoteOperationStartRequest) -> NoteOperation:
    """Create a background note operation. Drafts remain in agent-scratch until applied."""
    return await note_operation_service.start(req)


@app.get("/note-operations/{operation_id}")
async def get_note_operation(operation_id: str) -> NoteOperation:
    operation = note_operation_service.get(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="note operation not found")
    return operation


@app.post("/note-operations/{operation_id}/cancel")
async def cancel_note_operation(operation_id: str) -> NoteOperation:
    operation = await note_operation_service.cancel(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="note operation not found")
    return operation


@app.post("/note-operations/{operation_id}/retry")
async def retry_note_operation(operation_id: str) -> NoteOperation:
    operation = await note_operation_service.retry(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="note operation not found")
    return operation


@app.post("/note-operations/{operation_id}/apply")
async def apply_note_operation(operation_id: str) -> NoteOperation:
    operation = await note_operation_service.apply(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="note operation not found")
    return operation


# ── 技能 ──────────────────────────────────────────────────────────────────────

class SkillInfo(BaseModel):
    id: str
    name: str
    version: str
    description: str
    source: str  # "builtin" | "vault"
    enabled: bool


class SkillContent(BaseModel):
    id: str
    name: str
    version: str
    description: str
    source: str
    content: str


class SkillToggleRequest(BaseModel):
    vault_path: str
    enabled: bool


@app.get("/skills")
async def list_skills(vault_path: str = Query("")) -> list[SkillInfo]:
    return [SkillInfo(**s) for s in list_all_skills(vault_path)]


# ── 工具目录（只读）──────────────────────────────────────────────────────────


# ── 用户记忆管理（Settings「记忆」页）──────────────────────────────────────

def _user_memory_store(vault_path: str = ""):
    from inknote_agent.core.settings import AgentSettings
    from inknote_agent.memory.user_memory import UserMemoryStore

    path = (vault_path or "").strip() or AgentSettings().inknote_vault_path
    if not path:
        raise HTTPException(status_code=400, detail="vault path 未配置")
    return UserMemoryStore(path)


@app.get("/memory/user")
async def list_user_memory(vault_path: str = Query("")) -> dict:
    """列出当前 vault 的用户长期记忆（Settings 记忆页）。"""
    store = _user_memory_store(vault_path)
    items = store.list_all(include_disabled=True)
    items.sort(key=lambda r: float(r.get("last_used_at") or r.get("created_at") or 0), reverse=True)
    return {"items": items, "count": len(items)}


@app.delete("/memory/user/{entry_id}")
async def delete_user_memory(entry_id: str, vault_path: str = Query("")) -> dict:
    store = _user_memory_store(vault_path)
    ok = store.delete(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"memory not found: {entry_id}")
    return {"id": entry_id, "deleted": True}


@app.delete("/memory/user")
async def clear_user_memory(vault_path: str = Query("")) -> dict:
    store = _user_memory_store(vault_path)
    n = store.clear()
    return {"deleted": n}


@app.get("/tools/catalog")
async def tools_catalog() -> dict:
    """返回 Agent 可调用工具的只读分组目录（Settings「工具」页）。"""
    from inknote_agent.tools.catalog import build_tools_catalog

    return build_tools_catalog()


@app.get("/skills/{skill_id}")
async def get_skill(skill_id: str, vault_path: str = Query("")) -> SkillContent:
    content = load_skill_prompt(skill_id, vault_path)
    if content is None:
        raise HTTPException(status_code=404, detail=f"Skill not found: {skill_id}")
    skills = {s["id"]: s for s in list_all_skills(vault_path)}
    meta = skills.get(skill_id, {})
    return SkillContent(
        id=skill_id,
        name=meta.get("name", skill_id),
        version=meta.get("version", "0.0.0"),
        description=meta.get("description", ""),
        source=meta.get("source", "unknown"),
        content=content,
    )


@app.post("/skills/{skill_id}/toggle")
async def toggle_skill(skill_id: str, req: SkillToggleRequest) -> dict:
    set_skill_enabled(req.vault_path, skill_id, req.enabled)
    return {"id": skill_id, "enabled": req.enabled}


class SkillCreateRequest(BaseModel):
    vault_path: str
    id: str
    name: str
    description: str = ""
    content: str = ""


@app.post("/skills/create")
async def create_skill_endpoint(req: SkillCreateRequest) -> SkillInfo:
    try:
        meta = create_skill(req.vault_path, req.id, req.name, req.description, req.content)
        return SkillInfo(**meta)
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))


class SkillUpdateRequest(BaseModel):
    vault_path: str
    content: str


@app.put("/skills/{skill_id}")
async def update_skill_endpoint(skill_id: str, req: SkillUpdateRequest) -> SkillInfo:
    from inknote_agent.skills_loader import edit_skill
    try:
        meta = edit_skill(req.vault_path, skill_id, req.content)
        return SkillInfo(**meta)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


@app.delete("/skills/{skill_id}")
async def delete_skill_endpoint(skill_id: str, vault_path: str = Query("")) -> dict:
    try:
        delete_skill(vault_path, skill_id)
        return {"id": skill_id, "deleted": True}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class SkillInstallRequest(BaseModel):
    vault_path: str
    github_url: str
    skill_ids: list[str] | None = None


@app.post("/skills/install")
async def install_skills_endpoint(req: SkillInstallRequest) -> list[SkillInfo]:
    try:
        installed = install_skills_from_github(req.vault_path, req.github_url, req.skill_ids)
        return [SkillInfo(**s) for s in installed]
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── 计划模式（Plan Mode） ─────────────────────────────────────────────────────
#
# 计划的读取/手动操作接口是共享的，但创建入口现在有两条：
#   1. AgentPanel 对话面板：不再走 POST /plans，而是 Agent 在 /chat 循环里自主
#      调用 create_plan 工具直接写入 PlanStore（见 plans/plan_tools.py）。
#   2. Project Workspace 的 PlanModePanel（项目内独立入口，遗留设计）：仍调用
#      本文件的 POST /plans，走 planner.py 的一次性 LLM 模板生成。
#   GET  /plans/{id}   → 前端 PlanCard 加载计划详情
#   PATCH /plans/{id}/steps/{step_id} → 用户手动勾选步骤完成
#   POST /plans/{id}/steps/{step_id}/run → 执行单个步骤，SSE 流式输出
#
# 运行时状态存 .inknote/agent-scratch/plans.db（Python 独占），
# 正式写入笔记库必须通过 Rust 命令（经用户确认），不在此处直接落盘。

@app.post("/plans")
async def create_plan(req: PlanCreateRequest) -> PlanRun:
    """调用 LLM 规划器根据用户目标生成计划，持久化到 plans.db 并返回完整 PlanRun。

    调用时机：Project Workspace 的 PlanModePanel 用户点击发送时调用（遗留入口）。
    AgentPanel 对话面板已改为 Agent 自主调用 create_plan 工具，不再经过此端点。
    mode/title 字段可不传，后端从 goal 文本自动推断。
    """
    return await PlanStore.get().create_plan(req)


@app.get("/plans")
async def list_plans() -> list[PlanListItem]:
    """返回所有计划的摘要列表（按最近更新排序）。

    调用时机：Agent 面板计划历史列表加载时。
    """
    return PlanStore.get().list_plans()


@app.get("/plans/{plan_id}")
async def get_plan(plan_id: str) -> PlanRun:
    """返回单个计划的完整详情，含所有步骤和产物。

    调用时机：PlanCard 组件挂载时加载，以及步骤执行完成后刷新状态。
    """
    plan = PlanStore.get().get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="plan not found")
    return plan


@app.patch("/plans/{plan_id}/steps/{step_id}")
async def update_plan_step(plan_id: str, step_id: str, req: PlanStepStatusUpdate) -> PlanRun:
    """更新单个步骤的状态（如用户手动勾选完成），返回最新 PlanRun。

    调用时机：用户在 PlanCard 里手动标记步骤完成/取消时。
    """
    plan = PlanStore.get().update_step_status(plan_id, step_id, req)
    if plan is None:
        raise HTTPException(status_code=404, detail="plan step not found")
    return plan


@app.post("/plans/{plan_id}/cancel")
async def cancel_plan(plan_id: str) -> PlanRun:
    """将计划标记为已取消，用户不想按此计划推进、改回普通对话时调用。

    调用时机：PlanCard 用户点击「取消计划」按钮。已完成的步骤/产物保留可查看，
    仅状态变为 cancelled，Agent 后续通过 list_conversation_plans 能看到不会误继续推进。
    """
    plan = PlanStore.get().cancel_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="plan not found")
    return plan


@app.post("/plans/{plan_id}/run")
async def run_plan_all(plan_id: str, req: PlanRunRequest) -> StreamingResponse:
    """用 LangGraph Agent 自驱动执行整个计划的所有待办步骤（单会话、上下文连续）。

    调用时机：PlanCard 用户点击「执行全部」按钮时。
    流事件格式：token | tool_start | tool_end | artifact | step_done | done | error
    """
    plan = PlanStore.get().get_plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="plan not found")
    return StreamingResponse(
        cancelable_stream(req.run_id, run_plan_executor(plan)),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.post("/plans/{plan_id}/steps/{step_id}/run")
async def run_plan_step_endpoint(plan_id: str, step_id: str, req: PlanStepRunRequest) -> StreamingResponse:
    """执行单个计划步骤，SSE 流式返回 token 和产物。

    调用时机：用户在 PlanCard 点击步骤「运行」按钮时。
    流事件格式：{"type": "step_running"|"token"|"artifact"|"done"|"error", ...}
    步骤产物写入 plan_artifacts 表，正式保存到笔记库须另行确认（feat-093）。
    """
    return StreamingResponse(
        cancelable_stream(req.run_id, run_plan_step(plan_id, step_id, req)),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


# ── 授权门控 ──────────────────────────────────────────────────────────────────

class AuthDecision(BaseModel):
    approved: bool


@app.post("/auth/{request_id}/decision")
async def auth_decision(request_id: str, body: AuthDecision) -> dict:
    """接收前端用户对高权限工具调用的授权决定，解除 Agent 的等待阻塞。

    调用时机：Agent 执行需要授权的工具（如 shell、python_repl）时，
    前端弹出确认对话框，用户点击「允许/拒绝」后调用此接口。
    """
    ok = resolve_auth(request_id, body.approved)
    if not ok:
        raise HTTPException(status_code=404, detail="auth request not found or already resolved")
    return {"ok": True}


# ── 参考面板预览 ───────────────────────────────────────────────────────────────

class DocumentPreviewRequest(BaseModel):
    file_path: str


class DocumentPreviewResponse(BaseModel):
    kind: str
    title: str
    markdown: str
    plain_text: str


@app.post("/preview/document")
async def preview_document(req: DocumentPreviewRequest) -> DocumentPreviewResponse:
    """读取本地材料文件，返回编辑器参考面板使用的只读文本/Markdown 预览。

    调用时机：编辑器参考面板打开 PDF/Word/文本材料。Python 只做读取和抽取，
    不写入笔记库；用户插入片段仍由前端编辑器走现有 Rust save_note 流程保存。
    """
    path = Path(req.file_path).expanduser()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")

    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            text = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: extract_pdf_text(str(path), with_page_markers=True),
            )
            return DocumentPreviewResponse(
                kind="pdf",
                title=path.name,
                markdown=text,
                plain_text=text,
            )
        if suffix == ".docx":
            markdown = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: extract_word_markdown(str(path)),
            )
            return DocumentPreviewResponse(
                kind="word",
                title=path.name,
                markdown=markdown,
                plain_text=markdown,
            )
        if suffix in {".txt", ".md", ".markdown", ".csv", ".json", ".log"}:
            text = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: path.read_text(encoding="utf-8", errors="replace"),
            )
            return DocumentPreviewResponse(
                kind="text",
                title=path.name,
                markdown=text,
                plain_text=text,
            )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc

    raise HTTPException(status_code=400, detail=f"unsupported file type: {suffix or 'unknown'}")


# ── 导入 ──────────────────────────────────────────────────────────────────────

@app.post("/import/epub")
async def import_epub(req: EpubImportRequest) -> dict:
    """解析 EPUB 文件，返回各章节的标题和 Markdown 正文列表。

    调用时机：用户在导入面板选择 EPUB 文件后，Rust 传入本地路径触发此接口。
    前端拿到章节列表后逐章调用 Rust save_note 保存，Python 不直接写笔记库。
    解析为 CPU 阻塞操作，放线程池执行。
    """
    from inknote_agent.importers.epub import parse_epub

    try:
        chapters = await asyncio.get_event_loop().run_in_executor(None, parse_epub, req.file_path, req.target_folder)
    except Exception as exc:
        print(f"[import_epub] failed file_path={req.file_path!r}: {type(exc).__name__}: {exc}", flush=True)
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc
    return {
        "chapters": [EpubChapterOut(title=ch.title, content=ch.content).model_dump() for ch in chapters]
    }


# ── 语义索引 ──────────────────────────────────────────────────────────────────

@app.post("/index/note")
async def index_note(req: IndexNoteRequest) -> dict:
    """为单篇笔记建立/更新语义向量索引（LanceDB）。

    调用时机：Rust save_note / host API draft/save 成功落盘后异步推送，确保索引与笔记库同步。
    embedding 为 CPU 阻塞操作，放线程池执行，避免阻塞事件循环。
    """
    status = await _note_index_scheduler.enqueue(req)
    return {"status": status}


@app.post("/index/document")
async def index_document(req: IndexDocumentRequest) -> dict:
    """Queue an incremental semantic update for a workspace text file."""
    status = await _note_index_scheduler.enqueue(
        IndexNoteRequest(note_id=req.path, title=req.title, content=req.content)
    )
    return {"status": status}


@app.post("/index/document/delete")
async def delete_indexed_document(req: DeleteIndexedDocumentRequest) -> dict:
    # Queue an empty latest revision so a pending/in-flight autosave cannot
    # recreate stale vectors after a delete or move.
    status = await _note_index_scheduler.enqueue(
        IndexNoteRequest(note_id=req.path, title="", content="")
    )
    return {"status": status}


# ── ZIM 本地知识库 ─────────────────────────────────────────────────────────────

class ZimBookRequest(BaseModel):
    file_path: str


def _zim_book_out(book: ZimBook) -> dict:
    return {
        "book_id": book.book_id,
        "file_path": book.file_path,
        "title": book.title,
        "language": book.language,
        "article_count": book.article_count,
        "main_entry_path": book.main_entry_path,
        "has_fulltext_index": book.has_fulltext_index,
    }


@app.get("/zim/books")
async def list_zim_books() -> dict:
    """列出当前 vault 已注册的 ZIM 书目。"""
    books = ZimLibrary.get().list_books()
    return {"books": [_zim_book_out(book) for book in books]}


@app.post("/zim/books")
async def add_zim_book(req: ZimBookRequest) -> dict:
    """注册本地 ZIM 文件到知识库（不拷贝文件，仅记录路径）。"""
    try:
        book = await asyncio.get_event_loop().run_in_executor(
            None, ZimLibrary.get().add_book, req.file_path
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="libzim is not installed in the sidecar environment",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc
    return _zim_book_out(book)


@app.delete("/zim/books/{book_id}")
async def remove_zim_book(book_id: str) -> dict:
    """从注册表移除 ZIM 书目（不删除原文件）。"""
    removed = ZimLibrary.get().remove_book(book_id)
    if not removed:
        raise HTTPException(status_code=404, detail="book not found")
    return {"status": "ok"}


@app.get("/zim/books/{book_id}/search")
async def search_zim_book(
    book_id: str,
    q: str = Query("", min_length=1),
    k: int = Query(10, ge=1, le=50),
) -> dict:
    """在指定 ZIM 书目内做全文检索。"""
    library = ZimLibrary.get()
    if library.get_book(book_id) is None:
        raise HTTPException(status_code=404, detail="book not found")
    try:
        results = await asyncio.get_event_loop().run_in_executor(
            None, lambda: library.search(q, book_id=book_id, k=k)
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc
    return {"results": results}


@app.get("/zim/books/{book_id}/content/{entry_path:path}")
async def get_zim_entry_content(book_id: str, entry_path: str) -> Response:
    """按 ZIM 内部路径直出原始内容，供前端 iframe 渲染。"""
    library = ZimLibrary.get()
    if library.get_book(book_id) is None:
        raise HTTPException(status_code=404, detail="book not found")
    try:
        content, mimetype = await asyncio.get_event_loop().run_in_executor(
            None, library.get_entry_content, book_id, entry_path
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc
    return Response(content=content, media_type=mimetype)


@app.get("/zim/books/{book_id}/article/{entry_path:path}")
async def get_zim_entry_article(book_id: str, entry_path: str) -> dict:
    """按 ZIM 内部路径返回纯文本文章，供参考面板选区插入。"""
    library = ZimLibrary.get()
    if library.get_book(book_id) is None:
        raise HTTPException(status_code=404, detail="book not found")
    try:
        return await asyncio.get_event_loop().run_in_executor(
            None, library.get_entry_article, book_id, entry_path
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}") from exc


# ── 科学数据分析工具安装 ──────────────────────────────────────────────────────


class ScienceInstallResponse(BaseModel):
    success: bool
    message: str
    packages: list[str] = []


def _is_cn_user() -> bool:
    """综合检测系统 Locale、语言及时区环境，判断用户是否处于中国大陆地区。"""
    try:
        import locale
        import time

        loc = (locale.getdefaultlocale()[0] or "").lower()
        if "zh" in loc or "cn" in loc:
            return True

        lang = os.environ.get("LANG", "").lower()
        if "zh" in lang or "cn" in lang:
            return True

        tz = time.tzname
        tz_str = "".join(tz).lower() if isinstance(tz, (tuple, list)) else str(tz).lower()
        if "cst" in tz_str or "china" in tz_str or "prc" in tz_str:
            return True
    except Exception:
        pass
    return False


def _ensure_pip_available() -> bool:
    """确保当前 Python 运行环境中存在 pip，若不存在则尝试 ensurepip 自愈。"""
    import importlib.util

    if importlib.util.find_spec("pip") is not None:
        return True
    try:
        import ensurepip

        ensurepip.bootstrap(upgrade=True, default_pip=True)
        return importlib.util.find_spec("pip") is not None
    except Exception:
        return False


def _exec_smart_pip_install(
    kind: str,
    packages: list[str],
    timeout_sec: int = 180,
) -> tuple[bool, str]:
    """智能选择 pip 安装源：国内环境优先使用清华镜像源，海外优先使用官方 PyPI 源，自动回退保底。"""
    import subprocess

    if not _ensure_pip_available():
        return (
            False,
            "失败: Python 环境缺少 pip 模块且无法自动补齐。请在 sidecar 目录执行 'uv pip install pip' 后重试。",
        )

    is_cn = _is_cn_user()
    if is_cn:
        attempts = [
            ("https://pypi.tuna.tsinghua.edu.cn/simple", "清华镜像源"),
            (None, "官方 PyPI 源"),
        ]
    else:
        attempts = [
            (None, "官方 PyPI 源"),
            ("https://pypi.tuna.tsinghua.edu.cn/simple", "清华镜像源"),
        ]

    last_err = ""
    for index_url, source_name in attempts:
        try:
            cmd = pip_install_command(kind, packages, index_url)
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                creationflags=0x0800_0000 if os.name == "nt" else 0,
            )
            if result.returncode == 0:
                return True, f"完成 (通过{source_name})"
            last_err = (result.stderr.strip() or result.stdout.strip())[-800:]
        except subprocess.TimeoutExpired:
            last_err = f"{source_name} 下载超时（{timeout_sec}s）"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)

    if "No module named pip" in last_err:
        return (
            False,
            f"失败 ({last_err})。Python 环境缺少 pip 模块，请在 sidecar 目录执行 'uv pip install pip' 后重试。",
        )
    return False, f"失败 ({last_err})。请检查网络后重试"


@app.post("/science/install", response_model=ScienceInstallResponse)
async def install_science_packages() -> ScienceInstallResponse:
    """按需安装 pandas / numpy / matplotlib 到 sidecar venv。

    由前端 Settings 页「科学数据分析工具」开关触发。
    """
    activate_component("science")
    packages = ["numpy", "pandas", "matplotlib"]
    already = []
    for pkg in packages:
        try:
            __import__(pkg)
            already.append(pkg)
        except ImportError:
            pass

    if len(already) == len(packages):
        return ScienceInstallResponse(
            success=True,
            message="科学数据分析工具已安装，无需重复操作。",
            packages=already,
        )

    success, detail = _exec_smart_pip_install(
        "science",
        list(SCIENCE_PACKAGES),
        timeout_sec=600,
    )
    if success:
        activate_component("science")
        return ScienceInstallResponse(
            success=True,
            message=f"安装{detail}: {', '.join(packages)}。重启 AI 引擎后即可使用。",
            packages=packages,
        )
    return ScienceInstallResponse(
        success=False,
        message=f"科学工具安装{detail}",
    )


# ── 推理求解器安装 ─────────────────────────────────────────────────────────────


class SolversInstallResponse(BaseModel):
    success: bool
    message: str
    packages: list[str] = Field(default_factory=list)


class SolversStatusResponse(BaseModel):
    packages: dict[str, bool]
    diagnostics: dict[str, str] = Field(default_factory=dict)


@app.get("/solvers/status", response_model=SolversStatusResponse)
async def get_solvers_status() -> SolversStatusResponse:
    """通过隔离工作进程执行真实能力探测，不在主 sidecar 内导入求解器。"""
    packages, diagnostics = await asyncio.to_thread(get_solver_status)
    return SolversStatusResponse(packages=packages, diagnostics=diagnostics)


@app.post("/solvers/install", response_model=SolversInstallResponse)
async def install_solver_packages() -> SolversInstallResponse:
    """按需安装锁定版本的 Z3 / OR-Tools / OpenSpiel 到 AppData。"""
    packages, _diagnostics = await asyncio.to_thread(get_solver_status)
    required = tuple(requirement.partition("==")[0] for requirement in SOLVER_PACKAGES)
    if all(packages.get(package, False) for package in required):
        return SolversInstallResponse(
            success=True,
            message="推理求解器已安装且功能检查通过，无需重复安装。",
            packages=list(required),
        )

    missing_requirements = [
        requirement
        for requirement in SOLVER_PACKAGES
        if not packages.get(requirement.partition("==")[0], False)
    ]

    success, detail = await asyncio.to_thread(
        _exec_smart_pip_install,
        "solvers",
        missing_requirements,
        900,
    )
    if not success:
        return SolversInstallResponse(
            success=False,
            message=f"推理求解器安装{detail}",
        )
    packages, diagnostics = await asyncio.to_thread(get_solver_status)
    installed = [name for name, ready in packages.items() if ready]
    if not all(packages.values()):
        failed = "; ".join(
            f"{name}: {diagnostics.get(name, '功能检查失败')}"
            for name, ready in packages.items()
            if not ready
        )
        return SolversInstallResponse(
            success=False,
            message=f"依赖下载完成，但功能检查未通过：{failed}",
            packages=installed,
        )
    return SolversInstallResponse(
        success=True,
        message=f"安装{detail}。重启 AI 引擎后即可使用。",
        packages=installed,
    )


# ── 知识图谱 ──────────────────────────────────────────────────────────────────

class GraphExtractRequest(BaseModel):
    note_id: str
    title: str
    content: str
    generation_focus: str | None = None


class GraphEntity(BaseModel):
    id: str
    name: str
    type: str
    subtype_label: str = ""
    source_quote: str = ""


class GraphRelation(BaseModel):
    from_id: str
    to_id: str
    type: str
    confidence: float
    evidence: str = ""


class NoteGraphResponse(BaseModel):
    entities: list[GraphEntity]
    relations: list[GraphRelation]


@app.post("/graph/extract")
async def extract_graph(req: GraphExtractRequest) -> StreamingResponse:
    _ = req

    async def retired():
        yield f"data: {json.dumps({'type': 'error', 'message': '知识图谱已下线'}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        retired(),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.get("/graph/note/{note_id:path}")
async def get_note_graph(note_id: str) -> NoteGraphResponse:
    _ = note_id
    return NoteGraphResponse(entities=[], relations=[])


# ── 图谱实体描述 ──────────────────────────────────────────────────────────────

class EntityNeighbor(BaseModel):
    name: str
    type: str
    relation: str
    direction: str = "outgoing"  # "outgoing" | "incoming"


class EntityDescribeRequest(BaseModel):
    note_id: str
    entity_name: str
    entity_type: str
    subtype_label: str = ""
    neighbors: list[EntityNeighbor] = []


class RelationNarrative(BaseModel):
    from_name: str
    relation: str
    to_name: str
    description: str


class EntityDescribeResponse(BaseModel):
    entity_description: str
    relations: list[RelationNarrative] = []


_ENTITY_DESCRIBE_PROMPT = """你是一位知识图谱解读助手。用户在自己的笔记中创建了一个知识图谱，其中包含实体和它们之间的关系。当用户点击某个实体节点时，你需要帮助解读这个实体。

请根据提供的实体信息，生成两段内容：
1. entity_description：用一句话简洁描述这个实体是什么（结合实体名称和类型）
2. relations：对每条关系生成一句自然语言描述，解释两者之间的关系含义

请以 JSON 格式回复：
{"entity_description": "...", "relations": [{"from_name": "...", "relation": "RELATION_TYPE", "to_name": "...", "description": "..."}]}
"""


@app.post("/graph/entity/describe")
async def describe_entity(req: EntityDescribeRequest) -> EntityDescribeResponse:
    from inknote_agent.core.llm import get_llm

    try:
        llm = get_llm()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"LLM 不可用: {exc}"
        ) from exc

    type_display = req.entity_type
    if req.entity_type == "Other" and req.subtype_label:
        type_display = f"Other({req.subtype_label})"

    neighbor_lines: list[str] = []
    for nb in req.neighbors:
        arrow = " → " if nb.direction == "outgoing" else " ← "
        neighbor_lines.append(
            f"- [{nb.relation}]{arrow}{nb.name} (Type: {nb.type})"
        )

    neighbors_text = "\n".join(neighbor_lines) if neighbor_lines else "（暂无关系）"

    prompt = f"""实体名称：{req.entity_name}
实体类型：{type_display}

关系列表：
{neighbors_text}"""

    try:
        from langchain_core.messages import SystemMessage, HumanMessage
        response = await llm.ainvoke([
            SystemMessage(content=_ENTITY_DESCRIBE_PROMPT),
            HumanMessage(content=prompt),
        ])
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"LLM 调用失败: {exc}"
        ) from exc

    content = (response.content if hasattr(response, "content") else str(response)).strip()

    import json as _json
    try:
        data = _json.loads(content)
    except _json.JSONDecodeError:
        import re as _re
        m = _re.search(r"\{[\s\S]*\}", content)
        if m:
            try:
                data = _json.loads(m.group())
            except _json.JSONDecodeError:
                data = {"entity_description": content, "relations": []}
        else:
            data = {"entity_description": content, "relations": []}

    entity_desc = str(data.get("entity_description", "")).strip()
    raw_relations = data.get("relations", [])

    return EntityDescribeResponse(
        entity_description=entity_desc or f"{req.entity_name} 是一个 {type_display} 类型的实体。",
        relations=[
            RelationNarrative(
                from_name=str(r.get("from_name", req.entity_name)),
                relation=str(r.get("relation", "")),
                to_name=str(r.get("to_name", "")),
                description=str(r.get("description", "")),
            )
            for r in (raw_relations if isinstance(raw_relations, list) else [])
        ],
    )


# ── LaTeX 导出 ────────────────────────────────────────────────────────────────

@app.post("/export/latex/stream")
async def export_latex_stream(req: LatexExportRequest) -> StreamingResponse:
    """将笔记导出为 LaTeX + PDF，SSE 流式返回进度与结果。

    调用时机：Rust 读好笔记 body 后调用此接口；前端直接订阅 SSE 流获取进度。
    流事件格式：
      event: progress  data: {"step": str, "msg": str}
      event: result    data: {"tex_path": str, "pdf_path": str, "log": str}
      event: error     data: {"msg": str, "log": str, "errors": list[str]}
    """
    async def generate():
        async for chunk in run_latex_export(
            note_id=req.note_id,
            markdown_body=req.markdown_body,
            note_title=req.note_title,
            compiler=req.compiler,
            use_llm_enhance=req.use_llm_enhance,
            vault_root=req.vault_root,
            note_dir=req.note_dir,
            scratch_dir=req.scratch_dir,
        ):
            yield chunk

    return StreamingResponse(generate(), media_type="text/event-stream", headers=_SSE_HEADERS)
