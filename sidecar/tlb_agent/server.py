import asyncio
import json
import logging
import os
import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from tlb_agent.a2ui.submission import resolve_submission
from tlb_agent.agents.research_agent import generate_chat_title
from tlb_agent.core.auth_gate import resolve_auth
from tlb_agent.core.context_usage import resolve_context_window
from tlb_agent.core.inference import get_reasoning_capabilities
from tlb_agent.core.settings import AgentSettings
from tlb_agent.core.workspace import activate_workspace
from tlb_agent.core.models import (
    ChatMessage,
    ChatRequest,
    ChatTitleRequest,
    ChatTitleResponse,
    DeleteIndexedDocumentRequest,
    EpubChapterOut,
    EpubImportRequest,
    IndexDocumentRequest,
    IndexNoteRequest,
    LatexExportRequest,
)
from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import TERMINAL_STATUSES, get_chat_supervisor
from tlb_agent.core.companion_routes import router as companion_router
from tlb_agent.core.agent_schedule.routes import router as schedule_router
from tlb_agent.core.inbox.routes import router as inbox_router
from tlb_agent.judgment_routes import router as judgment_router
from tlb_agent.core.companion_loop import (
    CompanionLoopController,
    _LoopHandle,
    companion_loop_registry,
)
from tlb_agent.core.inner_agent import InnerLoopHandle
from tlb_agent.component_runtime import (
    SCIENCE_PACKAGES,
    SOLVER_PACKAGES,
    activate_component,
    pip_install_command,
)
from tlb_agent.plans.models import PlanListItem, PlanRun
from tlb_agent.plans.storage import PlanStore
from tlb_agent.rag.store import WorkspaceSemanticIndex
from tlb_agent.rag.index_scheduler import NoteIndexScheduler
from tlb_agent.rag.zim_library import ZimBook, ZimLibrary
from tlb_agent.skills_loader import (
    create_skill,
    delete_skill,
    install_skills_from_github,
    list_all_skills,
    load_enabled_config,
    load_skill_prompt,
    set_skill_enabled,
)
from tlb_agent.tools.documents import extract_pdf_text, extract_word_markdown
from tlb_agent.tools.latex_export import run_latex_export
from tlb_agent.tools.latex_runtime import detect_latex_environment
from tlb_agent.solver_worker_client import get_solver_status
from tlb_agent.voice.routes import router as voice_router
from tlb_agent.voice.service import get_voice_service

logger = logging.getLogger(__name__)


_BACKGROUND_TASKS: set = set()


async def _reconnect_mcp_servers() -> None:
    """恢复上次标记为已连接的 MCP 服务。

    ``status`` 是持久化字段：进程重启后它只代表「上次是连着的」，不代表连接
    仍然存在。不重连的话工具包不会注册，模型侧会看到「服务已连接但没有任何
    工具可调用」，于是拒绝执行。
    """
    try:
        from tlb_agent.mcp import adapter, store

        for server in store.list_servers():
            if server.status != "connected":
                continue
            try:
                refreshed = await asyncio.to_thread(adapter.connect_verified, server.id)
                if refreshed.status == "connected":
                    adapter.sync_mcp_packs()
                else:
                    logger.warning(
                        "MCP 服务 %s 未能自动重连：%s（%s）",
                        server.name,
                        refreshed.status,
                        refreshed.last_error,
                    )
            except Exception as exc:
                logger.warning("MCP 服务 %s 自动重连失败: %s", server.name, exc)
    except Exception:
        logger.warning("MCP 自动重连跳过", exc_info=True)


def _prune_chat_run_events() -> dict:
    """裁剪 7 天前已终结 run 的 thought 事件并收缩 runs.db。"""
    supervisor = get_chat_supervisor()
    result = supervisor.prune_events(keep_thought_days=7)
    if result["deleted"]:
        logger.info(
            "chat run events pruned",
            extra={"deleted": result["deleted"], "vacuumed": result["vacuumed"]},
        )
    return result


async def _prune_chat_run_events_forever() -> None:
    """启动时补跑一次，之后每 24 小时一次。

    thought 占 chat_run_events 的 97% 且按 token 落库，没有裁剪就会无界增长
    （2026-11-12 实测 1.07 GB / 484 万行）。裁剪放后台线程，不阻塞启动。
    """
    while True:
        try:
            await asyncio.to_thread(_prune_chat_run_events)
        except Exception:
            logger.warning("chat run event prune failed", exc_info=True)
        await asyncio.sleep(24 * 3600)


def _macro_judge_once() -> dict:
    """每日宏观体检：只出判决书，不执行动作。

    刻意固定 ``apply=False``：定时任务没人看着，一旦自动改优先级或暂停目标，
    出了错也没人当场发现。放权的前提是先有一段时间的真实分布，而不是反过来。
    """
    import asyncio as _asyncio

    from tlb_agent.core.companion_desires import get_companion_desire_store
    from tlb_agent.core.companion_goals import CompanionGoalStore
    from tlb_agent.core.companion_judge import run_judge

    goals = CompanionGoalStore(get_companion_desire_store().db_path)
    outcome = _asyncio.run(run_judge(goals, apply=False))
    if outcome.ran and outcome.report:
        logger.info(
            "macro judge report",
            extra={"trigger": outcome.trigger, "status": outcome.status,
                   "verdicts": len(outcome.report.verdicts)},
        )
    return outcome.model_dump(mode="json")


async def _macro_judge_forever() -> None:
    """启动后先等 10 分钟（避开启动争抢），之后每 24 小时一次。"""
    await asyncio.sleep(600)
    while True:
        try:
            await asyncio.to_thread(_macro_judge_once)
        except Exception:
            logger.warning("macro judge failed", exc_info=True)
        await asyncio.sleep(24 * 3600)


def _backfill_chat_run_cost() -> dict:
    """补算历史 run 的成本列。

    record_cost 在 2026-11-13 22:29 才接入 run 收尾，之前每一轮都没有成本列，
    界面上线后会把「没记账」显示成「没花钱」。幂等：只补还有 context_usage 事件
    且 model_calls 为 NULL 的 run，重复执行只会越来越空。
    """
    supervisor = get_chat_supervisor()
    result = supervisor.backfill_cost()
    if result["filled"]:
        logger.info(
            "chat run cost backfilled",
            extra={"filled": result["filled"], "model_calls": result["model_calls"]},
        )
    return result


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    prune_task: asyncio.Task | None = None
    try:
        supervisor = get_chat_supervisor()
        if supervisor.interrupted_count:
            logger.warning(
                "chat run supervisor marked %d interrupted runs",
                supervisor.interrupted_count,
            )
    except RuntimeError:
        logger.warning("chat run supervisor disabled: app data directory is not configured")
    try:
        prune_task = asyncio.create_task(_prune_chat_run_events_forever())
        _BACKGROUND_TASKS.add(prune_task)
        prune_task.add_done_callback(_BACKGROUND_TASKS.discard)
    except Exception:
        logger.warning("chat run event prune kickoff skipped", exc_info=True)
    # 成本回填与裁剪同一时机：都在启动后台做，只影响历史行，不影响新 run。
    try:
        backfill_task = asyncio.create_task(
            asyncio.to_thread(_backfill_chat_run_cost)
        )
        _BACKGROUND_TASKS.add(backfill_task)
        backfill_task.add_done_callback(_BACKGROUND_TASKS.discard)
    except Exception:
        logger.warning("chat run cost backfill kickoff skipped", exc_info=True)
    # 宏观体检与裁剪同一节奏：只出判决书，不执行动作。
    try:
        judge_task = asyncio.create_task(_macro_judge_forever())
        _BACKGROUND_TASKS.add(judge_task)
        judge_task.add_done_callback(_BACKGROUND_TASKS.discard)
    except Exception:
        logger.warning("macro judge kickoff skipped", exc_info=True)
    try:
        from tlb_agent.core.companion_b import get_companion_b_processor
        from tlb_agent.core.companion_a import get_companion_a_processor

        get_companion_a_processor().recover_pending()
        get_companion_b_processor().recover_pending()
        from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
        autonomy = get_companion_autonomy_controller()
        autonomy.start()
    except RuntimeError:
        logger.warning("companion B inbox disabled: app data directory is not configured")
    # Agent 日程：与自主循环并列的独立触发循环，只负责到点投递一次 run。
    try:
        from tlb_agent.core.agent_schedule.runtime import get_schedule_runtime

        get_schedule_runtime().start()
    except Exception:
        logger.warning("agent schedule loop disabled", exc_info=True)
    # 事件总线（REQ-EVENT-1）：Host 是权威日志，这里按位点拉取并在进程内分发。
    # 现阶段只挂内置自检订阅者，不接任何会自主行动的智能体。
    try:
        from tlb_agent.core.event_bus import start_event_bus

        await start_event_bus()
    except Exception:
        logger.warning("event bus disabled", exc_info=True)
    if LEGACY_EVENT_CAPTURE_ENABLED:
        try:
            from tlb_agent.memory.event_capture import get_capture_service

            get_capture_service().start()
        except Exception:
            logger.warning("memory event capture disabled", exc_info=True)
    try:
        from tlb_agent.memory.daily_digest import DailyDigestService

        # 惰性补跑：不要求应用常驻，启动时把落后的日期补齐即可。
        task = asyncio.create_task(asyncio.to_thread(DailyDigestService().run_if_due))
        _BACKGROUND_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_TASKS.discard)
    except Exception:
        logger.warning("memory digest kickoff skipped", exc_info=True)
    try:
        task = asyncio.create_task(_reconnect_mcp_servers())
        _BACKGROUND_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_TASKS.discard)
    except Exception:
        logger.warning("MCP 自动重连 kickoff skipped", exc_info=True)
    yield
    if prune_task is not None:
        prune_task.cancel()
    from tlb_agent.memory.event_capture import reset_capture_service

    reset_capture_service()
    try:
        from tlb_agent.core.event_bus import stop_event_bus

        await stop_event_bus()
    except Exception:
        pass
    from tlb_agent.voice.service import shutdown_voice_service

    await shutdown_voice_service()
    from tlb_agent.presentations.service import shutdown_presentations

    await shutdown_presentations()
    if 'autonomy' in locals():
        await autonomy.stop()
    try:
        from tlb_agent.core.agent_schedule.runtime import get_schedule_runtime

        await get_schedule_runtime().stop()
    except Exception:
        pass
    from tlb_agent.tools.visible_browser import visible_browser_manager

    await visible_browser_manager.close_all()


app = FastAPI(title="Trilobite Agent", version="0.1.0", lifespan=_lifespan)
app.include_router(voice_router)
from tlb_agent.presentations.routes import router as presentation_router
app.include_router(presentation_router)
app.include_router(companion_router)
app.include_router(schedule_router)
app.include_router(inbox_router)
app.include_router(judgment_router)
from tlb_agent.mcp.routes import router as mcp_router  # noqa: E402

app.include_router(mcp_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_BROWSER_UI_ORIGINS = {
    "tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
    "http://localhost:31420", "http://127.0.0.1:31420",
}


def _browser_ui_request(request: Request) -> None:
    """Stop an external webpage from driving the new browser-control routes."""
    origin = request.headers.get("origin")
    if origin not in _BROWSER_UI_ORIGINS:
        raise HTTPException(status_code=403, detail="browser_control_requires_trilobite_ui")


@app.get("/visible-browser/{conversation_id}")
async def visible_browser_status(conversation_id: str, request: Request) -> dict:
    _browser_ui_request(request)
    from tlb_agent.tools.visible_browser import visible_browser_manager

    return visible_browser_manager.status(conversation_id)


@app.post("/visible-browser/{conversation_id}/start")
async def visible_browser_start(conversation_id: str, request: Request) -> dict:
    _browser_ui_request(request)
    from tlb_agent.tools.visible_browser import visible_browser_manager

    await visible_browser_manager.start(conversation_id)
    return visible_browser_manager.status(conversation_id)


@app.post("/visible-browser/{conversation_id}/takeover")
async def visible_browser_takeover(conversation_id: str, request: Request) -> dict:
    _browser_ui_request(request)
    from tlb_agent.tools.visible_browser import visible_browser_manager

    try:
        return await visible_browser_manager.takeover(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/visible-browser/{conversation_id}/return")
async def visible_browser_return(conversation_id: str, request: Request) -> dict:
    _browser_ui_request(request)
    from tlb_agent.tools.visible_browser import visible_browser_manager

    try:
        return await visible_browser_manager.return_to_agent(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/visible-browser/{conversation_id}/close")
async def visible_browser_close(conversation_id: str, request: Request) -> dict:
    _browser_ui_request(request)
    from tlb_agent.tools.visible_browser import visible_browser_manager

    await visible_browser_manager.close(conversation_id)
    return visible_browser_manager.status(conversation_id)

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse_event(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _index_note_in_background(req: IndexNoteRequest) -> int:
    """Run the CPU-bound embedder off FastAPI's event loop."""
    index = WorkspaceSemanticIndex.for_project(req.project_id)
    return await asyncio.to_thread(
        index.index_document,
        req.note_id,
        req.title,
        req.content,
    )


# Autosave may produce several revisions of a large note within seconds.  Keep
# only the latest revision and run one embedding batch at a time so ONNX/FastEmbed
# cannot build overlapping high-memory batches.
_note_index_scheduler = NoteIndexScheduler(_index_note_in_background)


# ── 历史会话情景记忆索引（REQ-CONV-MEMORY B3） ───────────────────────────────
#
# 会话结束后增量同步 conversations-v1 投影。与笔记索引一样，embedding 是 CPU
# 密集操作，放到独立线程；同一时刻只允许一个同步任务，避免对话密集时叠加占用。

_conv_index_sync_lock = threading.Lock()
_conv_index_sync_running = False


def _run_conversation_index_sync() -> None:
    global _conv_index_sync_running
    try:
        from tlb_agent.rag.conversation_index import ConversationSemanticIndex

        result = ConversationSemanticIndex.get().sync()
        if result.get("indexed") or result.get("deleted"):
            logger.info("conversation index synced: %s", result)
    except Exception:
        # 索引失败不得影响会话本身；原始会话才是权威源，可事后 rebuild。
        logger.exception("conversation episodic-memory sync failed")
    finally:
        with _conv_index_sync_lock:
            _conv_index_sync_running = False


def _schedule_conversation_index_sync() -> None:
    """回合结束后触发一次后台增量同步（已有任务在跑则跳过，下次收尾再补）。"""
    global _conv_index_sync_running
    with _conv_index_sync_lock:
        if _conv_index_sync_running:
            return
        _conv_index_sync_running = True
    try:
        thread = threading.Thread(
            target=_run_conversation_index_sync,
            name="conversation-index-sync",
            daemon=True,
        )
        thread.start()
    except Exception:
        with _conv_index_sync_lock:
            _conv_index_sync_running = False
        logger.exception("failed to start conversation index sync thread")


# ── 事件记忆捕获（M02） ───────────────────────────────────────────────────────
#
# 后台 worker 周期性扫描已持久化的原始记录并排队抽取；回合结束再 kick 一次，
# 让本轮对话尽快进入事件层。两者都在独立线程执行，失败不影响 /chat。

_memory_kick_lock = threading.Lock()
_memory_kick_running = False


def _run_memory_capture_once() -> None:
    global _memory_kick_running
    try:
        from tlb_agent.memory.event_capture import get_capture_service

        asyncio.run(get_capture_service().run_once())
    except Exception:
        logger.exception("memory event capture kick failed")
    finally:
        with _memory_kick_lock:
            _memory_kick_running = False


# 旧「扫描历史文本 + 模型归纳」的事件采集已由系统事件总线（REQ-EVENT-1）取代：
# 生产端不再做语义归纳（否则等于替订阅者下结论）。历史事件保留不删，
# 设置页的「历史归纳」Tab 仍可查。需要临时回滚时把它改回 True 即可。
LEGACY_EVENT_CAPTURE_ENABLED = False


def _schedule_memory_capture() -> None:
    global _memory_kick_running
    if not LEGACY_EVENT_CAPTURE_ENABLED:
        return
    with _memory_kick_lock:
        if _memory_kick_running:
            return
        _memory_kick_running = True
    try:
        threading.Thread(target=_run_memory_capture_once, name="memory-capture-kick", daemon=True).start()
    except Exception:
        with _memory_kick_lock:
            _memory_kick_running = False
        logger.exception("failed to start memory capture thread")


# ── 基础 ──────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health() -> dict:
    """Rust sidecar 管理器在 spawn 后轮询此接口，收到 {"status": "ok"} 才认为 sidecar 就绪。"""
    from tlb_agent.core.snn_prefetch import runtime_status

    return {"status": "ok", "snn_prefetch": await asyncio.to_thread(runtime_status, AgentSettings())}


@app.get("/events/bus")
async def events_bus_stats() -> dict:
    """事件总线自检视图：拉取位点、发布数、每个订阅者的投递与失败数。

    只读、无副作用。没有它就无法区分布线正确与「拉取其实断了」——
    只能看到一张正在写入的表。
    """
    from tlb_agent.core.event_bus import event_bus_stats

    return event_bus_stats()


@app.get("/latex/environment")
async def latex_environment(force: bool = False) -> dict:
    """Report local LaTeX/TikZ readiness; never downloads or installs anything."""
    return await asyncio.to_thread(detect_latex_environment, force=force)


@app.get("/a2ui/resource")
async def a2ui_resource(url: str, request: Request, ttl_seconds: int = 600) -> dict:
    """A2UI 数据绑定取数（REQ-114）。

    为什么前端不直连公网：网段黑名单、TTL 缓存、来源回填这三件事都已经在
    `tools/datasource.py` 里做对了，前端再写一份必然是两份各自漂移的判定。
    这里只做 HTTP 外壳，判定与缓存全部复用同一份实现。

    约束：
    - 只读、无凭据：不注入任何 Authorization，也不接受调用方带的请求头；
    - 与浏览器控制类端点同一道 Origin 闸门，避免任意网页借本机端口取数；
    - 上游拒绝原因原样回传（400），前端据此显示可读错误而不是白屏。
    """
    _browser_ui_request(request)
    from tlb_agent.tools.datasource import a2ui_resource_payload

    status, payload = await asyncio.to_thread(a2ui_resource_payload, url, ttl_seconds)
    if status != 200:
        raise HTTPException(status_code=status, detail=payload.get("error") or "取数失败")
    return payload


@app.get("/llm/capabilities")
async def llm_capabilities(
    provider: str | None = None,
    model: str | None = None,
    context_window_tokens: int | None = None,
    base_url: str | None = None,
) -> dict:
    settings = AgentSettings()
    resolved_provider = provider or settings.tlb_llm_provider
    resolved_model = model or settings.tlb_llm_model
    payload = get_reasoning_capabilities(resolved_provider, resolved_model).as_dict()
    # 上下文窗口一并下发：界面拿它给历史消息补分母，否则旧对话会一直停在「未知」。
    # 本地运行时（llama.cpp）只有 /props 说得准，且是回环调用、毫秒级；
    # 远程网关仍只读缓存，不为了一个数字让切换模型等三秒。
    from tlb_agent.core.context_probe import is_local_provider, probe_local_async

    # 探测必须问「这个 provider/model 自己的」地址：对话绑定了本地运行时，
    # 全局 base_url 可能还指着别的网关，拿它去问 /props 必然失败，最后只剩默认值。
    endpoint = (base_url or settings.tlb_llm_base_url or "").strip() or None
    local_window = None
    if is_local_provider(resolved_provider) and endpoint:
        local_window = await probe_local_async(endpoint)
    # 手动设置的窗口优先级最高：用户在设置里写了实际窗口，就不该再显示兜底值。
    window_tokens, window_source = resolve_context_window(
        resolved_provider,
        resolved_model,
        manual_override=context_window_tokens,
        local_runtime_window=local_window,
        base_url=endpoint,
    )
    payload["context_window_tokens"] = window_tokens
    payload["context_window_source"] = window_source
    return payload


class WorkspaceActivateRequest(BaseModel):
    vault_path: str
    project_id: str


@app.post("/workspace/activate")
async def workspace_activate(req: WorkspaceActivateRequest) -> dict:
    """Point this sidecar at another project without a process restart.

    Lexical/vector indexes live under ~/.trilobite/projects/{id}/, not in the
    git workspace. Switching only updates env pointers and drops process-local
    caches that were bound to the previous project id.
    """
    try:
        return {"ok": True, **activate_workspace(vault_path=req.vault_path, project_id=req.project_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── 对话 ──────────────────────────────────────────────────────────────────────

def _run_event_stream(run_id: str, after_seq: int = 0):
    """Replay persisted events then follow the live run without gaps or duplicates."""

    async def generate():
        supervisor = get_chat_supervisor()
        queue = supervisor.subscribe(run_id)
        last_seq = after_seq
        try:
            for event in supervisor.events_after(run_id, after_seq):
                last_seq = max(last_seq, int(event.get("seq", last_seq)))
                yield _sse_event(event)
            current = supervisor.get_run(run_id)
            if current is None or current.status in TERMINAL_STATUSES:
                for event in supervisor.events_after(run_id, last_seq):
                    yield _sse_event(event)
                return
            while True:
                item = await queue.get()
                if item is None:
                    return
                seq = int(item.get("seq", 0))
                if seq <= last_seq:
                    continue
                last_seq = seq
                yield _sse_event(item)
                if item.get("type") in ("done", "error", "cancelled"):
                    return
        finally:
            supervisor.unsubscribe(run_id, queue)
            # REQ-CONV-MEMORY B3：回合结束后把最新会话增量同步进情景记忆索引。
            # 后台线程执行（embedding 是 CPU 密集），失败不影响本轮结果。
            _schedule_conversation_index_sync()
            _schedule_memory_capture()

    return generate()


def _rejection_stream(
    kind: str,
    *,
    duplicate_of: str | None = None,
    duplicate_status: str | None = None,
    message: str = "",
):
    async def generate():
        if kind == "busy":
            yield _sse_event({
                "type": "error",
                "code": "conversation_busy",
                "message": "该对话已有进行中的回合，请等待完成或新建对话。",
            })
        elif kind == "ui_action_rejected":
            # L2：提交被拒也必须给出**可见原因**（不静默失败），且这条路径上
            # 没有任何执行发生——判定在 run 准入之前（设计文档 §11.3）。
            yield _sse_event({
                "type": "error",
                "code": "ui_action_rejected",
                "message": message,
            })
        else:
            yield _sse_event({
                "type": "duplicate",
                "run_id": duplicate_of,
                "status": duplicate_status,
            })
        yield _sse_event({"type": "done"})

    return generate()


def _ui_action_rejection(req: ChatRequest) -> str | None:
    """L2 提交回合的准入判定：返回非空表示必须拒绝，且此时**不创建 run**。

    这是「界面不成为授权旁路」的落点：提交被拒时不能半执行，也不能先建 run
    再让模型去忽略它。
    """
    outcome = resolve_submission(req.session_id, req.messages, req.turn_id)
    return outcome.reason if outcome.kind == "rejected" else None


async def _start_run(req: ChatRequest):
    settings = AgentSettings()
    result = await get_chat_supervisor().start(
        req,
        provider=settings.tlb_llm_provider,
        base_url=settings.tlb_llm_base_url,
    )
    if result.kind == "started":
        get_voice_service().remember_run(req, settings)
    return result


@app.post("/chat/runs")
async def create_chat_run(req: ChatRequest) -> dict:
    """Create or idempotently fetch a run; returns status and queue position."""
    rejected = _ui_action_rejection(req)
    if rejected:
        raise HTTPException(status_code=400, detail=rejected)
    result = await _start_run(req)
    if result.kind == "busy":
        raise HTTPException(status_code=409, detail="conversation_busy")
    return {"status": result.kind, "run": result.run.as_dict() if result.run else None}


@app.get("/chat/runs")
async def list_chat_runs(status: str = Query("active")) -> dict:
    """List non-terminal runs so the app can restore tasks after a reload."""
    runs = [record.as_dict() for record in get_chat_supervisor().active_runs()]
    return {"runs": runs, "status": status}


@app.get("/chat/inner-runs")
async def list_inner_runs(
    conversation_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    """列出 A/B 自驱循环的历史 run（含终态），供「自驱轨迹」页回看。

    只读接口：一次 A/B 循环对应一行，附初始目标摘要，便于点开后按 seq 回放。
    不影响 /chat/runs 的「活动态」语义。
    """
    supervisor = get_chat_supervisor()
    runs = supervisor.list_inner_runs(conversation_id, limit=limit, offset=offset)
    for run in runs:
        run["goal"] = supervisor.inner_run_goal(run["run_id"])
    return {"runs": runs, "limit": limit, "offset": offset}


@app.get("/chat/runs/{run_id}")
async def get_chat_run(run_id: str) -> dict:
    record = get_chat_supervisor().get_run(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    return record.as_dict()


@app.get("/chat/runs/{run_id}/events")
async def chat_run_events(run_id: str, after_seq: int = Query(0, ge=0)) -> StreamingResponse:
    """Replay events after_seq then stream live; reconnect is gap-free."""
    if get_chat_supervisor().get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    return StreamingResponse(
        _run_event_stream(run_id, after_seq),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.post("/chat/runs/{run_id}/cancel")
async def cancel_chat_run(run_id: str) -> dict:
    cancelled = await get_chat_supervisor().cancel(run_id)
    return {"run_id": run_id, "cancelled": cancelled}


_REPLACE_WAIT_SECONDS = 8.0


@app.post("/chat/runs/{run_id}/replace")
async def replace_chat_run(run_id: str, req: ChatRequest) -> StreamingResponse:
    """取消 run_id，等它释放执行 lane，再用 req 的 turn 启动新一轮。

    「立即发送」走这里。客户端点到「立即发送」时本地已经 abort 了旧流，但
    sidecar 侧的任务可能还在收尾；直接再 POST /chat 会撞 conversation_busy，
    用户刚写的那条消息就白丢了。取消与等待都放到服务端，准入仍只在
    chat_admission 一处判定。
    """
    rejected = _ui_action_rejection(req)
    if rejected:
        return StreamingResponse(
            _rejection_stream("ui_action_rejected", message=rejected),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )

    supervisor = get_chat_supervisor()
    record = supervisor.get_run(run_id)
    if record is not None and record.conversation_id != req.session_id:
        raise HTTPException(status_code=409, detail="run_conversation_mismatch")
    if record is not None:
        await supervisor.cancel(run_id)
    # 有界等待：真卡住的 run 不该把这次提交一起拖死，宁可如实报忙。
    if not await supervisor.wait_for_lane(run_id, timeout=_REPLACE_WAIT_SECONDS):
        return StreamingResponse(
            _rejection_stream("busy"),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )

    result = await _start_run(req)
    if result.kind == "busy":
        return StreamingResponse(
            _rejection_stream("busy"),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    if result.kind == "duplicate" or result.run is None:
        run = result.run
        return StreamingResponse(
            _rejection_stream(
                "duplicate",
                duplicate_of=run.run_id if run else None,
                duplicate_status=run.status if run else None,
            ),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    return StreamingResponse(
        _run_event_stream(result.run.run_id, 0),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


def _kick_memory_digest() -> None:
    """对话入口顺手补跑每日归纳。

    ``kick_if_due`` 在 pending 为空时只做一次日期计算；有落后日期时才起后台线程，
    因此不增加每轮对话的模型调用，也不阻塞 SSE 流。
    """
    try:
        from tlb_agent.memory.daily_digest import kick_if_due
    except Exception:  # noqa: BLE001 - 记忆模块不可用不影响对话
        return
    try:
        task = asyncio.create_task(asyncio.to_thread(kick_if_due))
    except RuntimeError:  # 无事件循环时退化为同步调用（仍是低成本的日期判断）
        try:
            kick_if_due()
        except Exception:  # noqa: BLE001
            logger.warning("memory digest kick skipped", exc_info=True)
        return
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


@app.post("/chat")
async def chat(req: ChatRequest) -> StreamingResponse:
    """Compatibility wrapper: create the run, then subscribe to its events.

    跨 conversation 可并行，同一 conversation 单活动回合；超出 Provider 并发额度的
    请求先收到 queued 事件并等待，重复 turn_id 幂等返回原 run。
    """
    rejected = _ui_action_rejection(req)
    if rejected:
        return StreamingResponse(
            _rejection_stream("ui_action_rejected", message=rejected),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    _kick_memory_digest()
    result = await _start_run(req)
    if result.kind == "busy":
        return StreamingResponse(
            _rejection_stream("busy"),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    if result.kind == "duplicate" or result.run is None:
        run = result.run
        return StreamingResponse(
            _rejection_stream(
                "duplicate",
                duplicate_of=run.run_id if run else None,
                duplicate_status=run.status if run else None,
            ),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )
    return StreamingResponse(
        _run_event_stream(result.run.run_id, 0),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@app.get("/chat/admission")
async def chat_admission_state() -> dict:
    """Diagnostics for in-process admission (queued/running runs)."""
    return {"runs": chat_admission.snapshot()}


# --------------------------------------------------------------------------- #
# 伙伴自循环（最小欲望实验）生命周期端点
# --------------------------------------------------------------------------- #
class CompanionLoopStartRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    session_id: str = Field(..., alias="sessionId")
    project_id: str | None = Field(default=None, alias="projectId")
    messages: list[dict] = Field(default_factory=list)
    context_scope: dict = Field(default_factory=dict)


async def _companion_loop_runner(req: ChatRequest):
    """把自循环挂到 supervisor 的 runner 上：事件经 supervisor._emit 入账本。

    run_id 使用外层 run，领域事件与工具事件共用同一 seq 序列，可重放。
    """
    supervisor = get_chat_supervisor()
    run_id = req.run_id
    handle = companion_loop_registry.get(req.session_id)
    if handle is None:
        handle = _LoopHandle(
            conversation_id=req.session_id, desire_id="", run_id=run_id
        )
        companion_loop_registry.register(handle)

    controller = CompanionLoopController(
        emit=lambda _rid, event: supervisor._emit(run_id, event),
    )
    await controller.run_loop(req, handle, emit_loop_started=True)
    # 整条自循环结束才发出最终 done（内部每轮 done 已被控制器过滤）。
    yield {"type": "done"}


@app.get("/companion/goals/status")
async def companion_goals_status() -> dict:
    """只读：每个活动目标的等待原因与进展水位。不写库、不触发调度。"""
    from tlb_agent.core.companion_autonomy import get_companion_autonomy_controller
    return get_companion_autonomy_controller().goal_runtime.status_projection()


@app.post("/companion/loop/start")
async def companion_loop_start(body: CompanionLoopStartRequest) -> dict:
    """启动伙伴自循环：绑定当前 conversation，占用其单活动 run。"""
    if companion_loop_registry.get(body.session_id) is not None:
        raise HTTPException(status_code=409, detail="companion_loop_already_running")
    req = ChatRequest(
        messages=[ChatMessage(role=m.get("role", "user"), content=m.get("content", ""))
                  for m in body.messages],
        session_id=body.session_id,
        project_id=body.project_id,
        context_scope=body.context_scope,
        origin="companion_loop",
    )
    settings = AgentSettings()
    # 先注册 handle，使 runner 执行时能取到（run_loop 在 finally 会 drop）。
    handle = _LoopHandle(conversation_id=body.session_id, desire_id="", run_id=req.run_id)
    companion_loop_registry.register(handle)
    result = await get_chat_supervisor().start(
        req,
        provider=settings.tlb_llm_provider,
        base_url=settings.tlb_llm_base_url,
        runner=_companion_loop_runner,
    )
    if result.kind == "busy":
        companion_loop_registry.drop(body.session_id)
        raise HTTPException(status_code=409, detail="conversation_busy")
    if result.kind == "duplicate" or result.run is None:
        companion_loop_registry.drop(body.session_id)
        raise HTTPException(status_code=409, detail="companion_loop_duplicate")
    handle.run_id = result.run.run_id
    return {"status": "started", "run_id": result.run.run_id}


@app.post("/companion/loop/{run_id}/pause")
async def companion_loop_pause(run_id: str) -> dict:
    """在轮次边界暂停循环，不启动下一轮。"""
    handle = _find_loop_by_run(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="companion_loop_not_found")
    handle.pause_requested = True
    return {"run_id": run_id, "pause_requested": True}


@app.post("/companion/loop/{run_id}/resume")
async def companion_loop_resume(run_id: str) -> dict:
    """从同一欲望继续：清除暂停标志，由控制器在下一轮边界继续。"""
    handle = _find_loop_by_run(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="companion_loop_not_found")
    handle.pause_requested = False
    return {"run_id": run_id, "pause_requested": False}


@app.post("/companion/loop/{run_id}/stop")
async def companion_loop_stop(run_id: str) -> dict:
    """停止循环：置停止标志并取消底层 run。"""
    handle = _find_loop_by_run(run_id)
    if handle is not None:
        handle.stop_requested = True
    cancelled = await get_chat_supervisor().cancel(run_id)
    return {"run_id": run_id, "stopped": cancelled or handle is not None}


def _find_loop_by_run(run_id: str) -> _LoopHandle | None:
    for handle in list(companion_loop_registry._loops.values()):
        if handle.run_id == run_id:
            return handle
    return None


# --------------------------------------------------------------------------- #
# 内在智能体 A/B 双智能体循环生命周期端点
# --------------------------------------------------------------------------- #
class InnerLoopStartRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    session_id: str = Field(..., alias="sessionId")
    goal: str = Field(default="")  # 用户填的初始方向（可模糊）
    project_id: str | None = Field(default=None, alias="projectId")
    context_scope: dict = Field(default_factory=dict)


async def _inner_loop_runner(req: ChatRequest):
    """把 A/B 循环挂到 supervisor 的 runner 上：B 的事件经 supervisor._emit 入账本。"""
    from tlb_agent.core.inner_agent import InnerAgentController, inner_loop_registry

    supervisor = get_chat_supervisor()
    run_id = req.run_id
    handle = inner_loop_registry.get(req.session_id)
    if handle is None:
        handle = InnerLoopHandle(
            conversation_id=req.session_id,
            run_id=run_id,
            b_session_id=f"{req.session_id}:b",
            a_session_id=f"{req.session_id}:a",
        )
        inner_loop_registry.register(handle)

    controller = InnerAgentController(
        emit=lambda _rid, event: supervisor._emit(run_id, event),
    )
    # 续跑时在新 run 的账本里显式记录父 run 关系（可追溯，不改写旧 run 记录）。
    # 放在 runner 内而非端点内：与本文件既有的「事件经 supervisor._emit 入账本」
    # 模式一致，也确保 run 已真正启动后才写入。
    if handle.parent_run_id:
        supervisor._emit(run_id, {
            "type": "inner_ab_loop_continued_from",
            "parent_run_id": handle.parent_run_id,
            "goal": req.messages[0].content if req.messages else "",
        })
    await controller.run_loop(req, handle, emit_loop_started=True)
    yield {"type": "done"}


@app.post("/companion/inner-loop/start")
async def inner_loop_start(body: InnerLoopStartRequest) -> dict:
    """启动 A/B 双智能体循环：B 先收到用户方向，细化欲望后驱动 A 执行。"""
    from tlb_agent.core.inner_agent import inner_loop_registry
    from tlb_agent.tools.project_tools import resolve_scope_for_session

    if inner_loop_registry.get(body.session_id) is not None:
        raise HTTPException(status_code=409, detail="inner_loop_already_running")
    goal = (body.goal or "").strip()
    if not goal:
        raise HTTPException(status_code=400, detail="goal_required")
    # project_id 只是客户端展示值，不能作为工具权限来源。启动前要求当前伙伴
    # 会话已由 Host 权威绑定，并拒绝 UI 选择值与真实绑定不一致的请求。
    authoritative_scope = resolve_scope_for_session(body.session_id)
    binding = authoritative_scope.binding
    if binding is None:
        raise HTTPException(status_code=409, detail="project_binding_required")
    if body.project_id and body.project_id != binding.project_id:
        raise HTTPException(status_code=409, detail="project_scope_mismatch")
    # 用户方向作为 B 的第一条 user 消息；B run 使用只读工具白名单（物理只读）。
    from tlb_agent.core.inner_agent import READ_ONLY_TOOL_NAMES

    req = ChatRequest(
        messages=[ChatMessage(role="user", content=goal)],
        # 外层 run 必须占用原 conversation 的唯一活动槽。这样 runner 能取回
        # 已注册 handle，普通伙伴对话也不会与自循环并发写同一作用域。
        session_id=body.session_id,
        project_id=binding.project_id,
        context_scope=body.context_scope,
        origin="inner_b",
        tool_allowlist=sorted(READ_ONLY_TOOL_NAMES),
    )
    settings = AgentSettings()
    handle = InnerLoopHandle(
        conversation_id=body.session_id,
        run_id=req.run_id,
        b_session_id=f"{body.session_id}:b",
        a_session_id=f"{body.session_id}:a",
    )
    inner_loop_registry.register(handle)
    result = await get_chat_supervisor().start(
        req,
        provider=settings.tlb_llm_provider,
        base_url=settings.tlb_llm_base_url,
        runner=_inner_loop_runner,
    )
    if result.kind == "busy":
        inner_loop_registry.drop(body.session_id)
        raise HTTPException(status_code=409, detail="conversation_busy")
    if result.kind == "duplicate" or result.run is None:
        inner_loop_registry.drop(body.session_id)
        raise HTTPException(status_code=409, detail="inner_loop_duplicate")
    handle.run_id = result.run.run_id
    return {"status": "started", "run_id": result.run.run_id,
            "b_session_id": handle.b_session_id, "a_session_id": handle.a_session_id}


def _find_inner_loop_by_run(run_id: str):
    from tlb_agent.core.inner_agent import inner_loop_registry

    for handle in list(inner_loop_registry._loops.values()):
        if handle.run_id == run_id:
            return handle
    return None


@app.post("/companion/inner-loop/{run_id}/continue")
async def inner_loop_continue(run_id: str) -> dict:
    """从一次已结束的 A/B 循环继续：新建 run，并让 B 先读父 run 的进度。

    语义要点（REQ-58）：
    - 续跑**新建 run_id**（不改写旧 run 记录），父 run 关系记入新 run 的事件；
    - 新 run 首轮 B 先拿到父 run 进度摘要（取证提示 + 未取证时兜底注入），
      不出现「失忆续跑」；
    - 只读直接父 run 全量 + 祖先链摘要，不做全链路递归。
    """
    from tlb_agent.core.inner_agent import (
        InnerLoopHandle,
        READ_ONLY_TOOL_NAMES,
        inner_loop_registry,
    )
    from tlb_agent.core.inner_resume import summarize_run_events
    from tlb_agent.tools.project_tools import resolve_scope_for_session

    supervisor = get_chat_supervisor()
    parent = supervisor.get_run(run_id)
    if parent is None:
        raise HTTPException(status_code=404, detail="run_not_found")

    session_id = parent.conversation_id
    if inner_loop_registry.get(session_id) is not None:
        raise HTTPException(status_code=409, detail="inner_loop_already_running")

    goal = supervisor.inner_run_goal(run_id)
    if not goal:
        raise HTTPException(status_code=409, detail="parent_goal_missing")

    authoritative_scope = resolve_scope_for_session(session_id)
    binding = authoritative_scope.binding
    if binding is None:
        raise HTTPException(status_code=409, detail="project_binding_required")

    # 父 run 全量事件 → 进度摘要（近 N 轮保留要点）
    parent_events = supervisor.inner_run_events(run_id)
    progress = summarize_run_events(run_id, parent_events)
    progress.status = parent.status
    parent_summary = progress.render()

    settings = AgentSettings()
    req = ChatRequest(
        messages=[ChatMessage(role="user", content=goal)],
        session_id=session_id,
        project_id=binding.project_id,
        origin="inner_b",
        tool_allowlist=sorted(READ_ONLY_TOOL_NAMES),
    )
    handle = InnerLoopHandle(
        conversation_id=session_id,
        run_id=req.run_id,
        b_session_id=f"{session_id}:b",
        a_session_id=f"{session_id}:a",
        parent_run_id=run_id,
        parent_summary=parent_summary,
    )
    inner_loop_registry.register(handle)
    result = await supervisor.start(
        req,
        provider=settings.tlb_llm_provider,
        base_url=settings.tlb_llm_base_url,
        runner=_inner_loop_runner,
    )
    if result.kind == "busy":
        inner_loop_registry.drop(session_id)
        raise HTTPException(status_code=409, detail="conversation_busy")
    if result.kind == "duplicate" or result.run is None:
        inner_loop_registry.drop(session_id)
        raise HTTPException(status_code=409, detail="inner_loop_duplicate")
    handle.run_id = result.run.run_id
    # 父 run 关系由 _inner_loop_runner 在 run 真正启动后写入账本（见该函数），
    # 此处不再直接访问 supervisor 的私有 _emit。
    return {
        "status": "started",
        "run_id": result.run.run_id,
        "parent_run_id": run_id,
        "b_session_id": handle.b_session_id,
        "a_session_id": handle.a_session_id,
    }


@app.post("/companion/inner-loop/{run_id}/pause")
async def inner_loop_pause(run_id: str) -> dict:
    handle = _find_inner_loop_by_run(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="inner_loop_not_found")
    handle.pause_requested = True
    return {"run_id": run_id, "pause_requested": True}


@app.post("/companion/inner-loop/{run_id}/resume")
async def inner_loop_resume(run_id: str) -> dict:
    handle = _find_inner_loop_by_run(run_id)
    if handle is None:
        raise HTTPException(status_code=404, detail="inner_loop_not_found")
    handle.pause_requested = False
    return {"run_id": run_id, "pause_requested": False}


@app.post("/companion/inner-loop/{run_id}/stop")
async def inner_loop_stop(run_id: str) -> dict:
    handle = _find_inner_loop_by_run(run_id)
    if handle is not None:
        handle.stop_requested = True
    cancelled = await get_chat_supervisor().cancel(run_id)
    return {"run_id": run_id, "stopped": cancelled or handle is not None}



@app.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str) -> dict:
    """Backward-compatible single-run cancel."""
    cancelled = await get_chat_supervisor().cancel(run_id)
    return {"run_id": run_id, "cancelled": cancelled}


@app.post("/chat/title")
async def chat_title(req: ChatTitleRequest) -> ChatTitleResponse:
    """为已有对话生成标题（一次性调用，非流式）。

    调用时机：对话第一轮结束后，前端异步调用以更新侧边栏标题。
    """
    return ChatTitleResponse(title=await generate_chat_title(req))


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


# ── 事件记忆（Settings「记忆」页 · 事件层）────────────────────────────────


def _event_memory_scope(project_id: str = ""):
    """设置页读取范围。

    设置页是用户本人查看自己的数据，因此默认可见全部；传入 ``project_id`` 时
    收窄到该项目 + 未绑定项目的记录。模型侧用的可信范围由工具自己解析，
    不经过这个函数。
    """
    from tlb_agent.memory.events import MemoryScope

    value = (project_id or "").strip()
    if not value:
        return MemoryScope(all_projects=True)
    return MemoryScope(project_ids=frozenset({value}), include_global=True)


def _event_memory_kind(kind: str) -> str | None:
    from tlb_agent.memory.events import EVENT_KINDS

    value = (kind or "").strip()
    if not value:
        return None
    if value not in EVENT_KINDS:
        raise HTTPException(status_code=400, detail=f"unknown kind: {value}")
    return value


@app.get("/memory/status")
async def event_memory_status() -> dict:
    """捕获队列、检索索引与总体记忆状态（设置页状态栏）。"""
    from tlb_agent.memory.event_capture import get_capture_service
    from tlb_agent.memory.overview import MemoryOverviewService

    service = get_capture_service()
    return {
        "capture": service.status(),
        "index": service.index_status(),
        "overview": MemoryOverviewService.get().status(),
    }


@app.get("/memory/overview")
async def event_memory_overview(project_id: str = Query("")) -> dict:
    """某个范围的总体记忆正文、更新时间、容量与失败状态。"""
    from tlb_agent.memory.overview import MemoryOverviewService

    service = MemoryOverviewService.get()
    scope_key = (project_id or "").strip()
    current = service.current(scope_key) or {}
    watermark = service.watermark(scope_key)
    created_at = float(current.get("created_at") or 0)
    invalidated = service.invalidated_at(scope_key) > created_at
    text = "" if invalidated else (current.get("text") or "")
    return {
        "scope": scope_key,
        "state": "invalidated" if invalidated else ("ready" if text else "empty"),
        "text": text,
        "version": current.get("version"),
        "updated_at": created_at or None,
        "chars": len(text),
        "max_chars": service.max_chars,
        "watermark": current.get("watermark", 0),
        "pending_events": watermark != current.get("watermark", 0),
        "generator": current.get("generator"),
        "error": current.get("error"),
    }


@app.post("/memory/overview/refresh")
async def refresh_event_memory_overview(background: BackgroundTasks, project_id: str = Query("")) -> dict:
    """后台重建总体记忆；生成可能调模型，因此不阻塞页面读取。"""
    from tlb_agent.memory.overview import MemoryOverviewService

    scope_key = (project_id or "").strip()

    def run() -> None:
        try:
            MemoryOverviewService.get().generate(scope_key, force=True)
        except Exception:  # noqa: BLE001 - 后台失败只记录
            logger.exception("memory overview refresh failed")

    background.add_task(run)
    return {"state": "scheduled", "scope": scope_key}

@app.get("/memory/core")
async def long_term_memory_core() -> dict:
    """常驻层两块 Markdown（REQ-165）：正文、字符预算与 token 估算。"""
    from tlb_agent.memory.core_store import get_store

    return get_store().status()


@app.put("/memory/core")
async def write_long_term_memory_core(payload: dict) -> dict:
    """整文件写入某一块；超预算返回 409，由调用方整合后重试。"""
    from tlb_agent.memory.core_store import CoreMemoryOverBudget, get_store

    kind = str(payload.get("kind") or "").strip()
    text = payload.get("text")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text_required")
    try:
        return get_store().write(kind, text)
    except CoreMemoryOverBudget as exc:
        raise HTTPException(status_code=409, detail={
            "code": exc.code, "kind": exc.kind, "chars": exc.chars, "budget": exc.budget,
        }) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/memory/daily")
async def long_term_memory_daily() -> dict:
    """日级归档列表；不返回正文，避免一次拉全量。"""
    from tlb_agent.memory.core_store import get_store

    days = get_store().list_days()
    return {"days": days, "count": len(days), "latest": days[0] if days else None}


@app.get("/memory/daily/{day}")
async def long_term_memory_daily_entry(day: str) -> dict:
    """某一天的归档正文。"""
    from tlb_agent.memory.core_store import get_store

    try:
        text = get_store().read_day(day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid_day") from exc
    if text is None:
        raise HTTPException(status_code=404, detail="memory_day_not_found")
    return {"day": day, "text": text, "chars": len(text)}


@app.post("/memory/digest")
async def run_memory_digest(background: BackgroundTasks, days: str = Query("")) -> dict:
    """补跑每日归纳；后台执行，不阻塞请求。"""
    from tlb_agent.memory.daily_digest import DailyDigestService

    targets = [item.strip() for item in (days or "").split(",") if item.strip()]

    def run() -> None:
        service = DailyDigestService()
        try:
            if targets:
                asyncio.run(service.run(days=targets))
            else:
                service.run_if_due()
        except Exception:  # noqa: BLE001 - 后台失败只记录
            logger.exception("memory digest failed")

    background.add_task(run)
    return {"state": "scheduled", "days": targets or "due"}


@app.get("/memory/events")
async def list_event_memory(q: str = Query(""), kind: str = Query(""), project_id: str = Query(""),
                            cursor: str = Query(""), limit: int = Query(20)) -> dict:
    """明细分页；带 q 时走关键词/语义检索，无 q 时按时间倒序分页。"""
    from tlb_agent.memory.event_index import EventMemoryIndex
    from tlb_agent.memory.event_store import EventMemoryStore

    try:
        scope = _event_memory_scope(project_id)
        kind_value = _event_memory_kind(kind)
        page = max(1, min(int(limit), 50))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    query = (q or "").strip()
    if query:
        result = EventMemoryIndex.get().search(query, scope=scope, limit=min(page, 30), kind=kind_value)
        return {"items": result["items"], "next_cursor": None, "has_more": False,
                "index_state": result.get("index_state"), "degraded": result.get("degraded")}
    try:
        page_result = EventMemoryStore().list(
            scope=scope, limit=page, cursor=(cursor or None), kind=kind_value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**page_result, "index_state": None, "degraded": False}


@app.get("/memory/events/{event_id}")
async def get_event_memory(event_id: str, project_id: str = Query("")) -> dict:
    from tlb_agent.memory.event_store import EventMemoryStore

    event = EventMemoryStore().get(event_id, scope=_event_memory_scope(project_id))
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    return event


@app.get("/memory/events/{event_id}/source")
async def get_event_memory_source(event_id: str, project_id: str = Query(""),
                                  offset: int = Query(0), limit: int = Query(4000)) -> dict:
    from tlb_agent.memory.event_store import EventMemoryStore

    try:
        return EventMemoryStore().read_source(
            event_id, scope=_event_memory_scope(project_id), offset=offset, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/memory/events/{event_id}")
async def delete_event_memory(event_id: str, project_id: str = Query("")) -> dict:
    """删除整条来源并让总体记忆立即失效（不是只隐藏这一条）。"""
    from tlb_agent.memory.event_store import EventMemoryStore

    deleted = EventMemoryStore().forget(event_id, scope=_event_memory_scope(project_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="event not found")
    return {"event_id": event_id, "deleted": deleted}


@app.post("/memory/events/clear")
async def clear_event_memory(background: BackgroundTasks, project_id: str = Query("")) -> dict:
    """清空事件记忆（用户主动重置）：概览立即失效，索引后台重建。"""
    from tlb_agent.memory.event_index import EventMemoryIndex
    from tlb_agent.memory.event_store import EventMemoryStore

    deleted = EventMemoryStore().clear(scope=_event_memory_scope(project_id))

    def run() -> None:
        try:
            EventMemoryIndex.get().sync()
        except Exception:  # noqa: BLE001 - 索引失败不影响清空结果
            logger.exception("memory index sync after clear failed")

    background.add_task(run)
    return {"deleted": deleted, "scope": (project_id or "").strip()}

@app.get("/memory/backfill/status")
async def memory_backfill_status(scope: str = Query("")) -> dict:
    """历史回填进度与覆盖报告；未处理完或存在失败时 partial 为真。"""
    from tlb_agent.memory.backfill import BackfillService

    service = BackfillService.get()
    status = service.status(scope)
    if not status.get("inventory"):
        status["inventory"] = service.inventory()
    return status


@app.post("/memory/backfill/start")
async def start_memory_backfill(scope: str = Query(""), dry_run: bool = Query(False)) -> dict:
    """开始回填。dry_run 只盘点不调用模型；真实回填在后台线程跑，可随时 pause。"""
    from tlb_agent.memory.backfill import BackfillService

    service = BackfillService.get()
    if dry_run:
        return service.start(scope_key=scope, dry_run=True)
    return service.start_background(scope_key=scope)


@app.post("/memory/backfill/pause")
async def pause_memory_backfill(scope: str = Query("")) -> dict:
    """暂停回填（进度与游标保留，可再次 start 续跑）。"""
    from tlb_agent.memory.backfill import BackfillService

    return BackfillService.get().pause(scope_key=scope)


@app.post("/memory/capture/retry")
async def retry_event_memory_capture(background: BackgroundTasks, source_kind: str = Query(""),
                                     source_id: str = Query("")) -> dict:
    """重试抽取失败的来源：可单条，也可一次全部。"""
    if not LEGACY_EVENT_CAPTURE_ENABLED:
        return {"state": "disabled", "retried": 0}
    from tlb_agent.memory.event_capture import get_capture_service

    service = get_capture_service()
    if source_kind and source_id:
        retried = 1 if service.queue.retry_one(source_kind, source_id) else 0
    else:
        retried = service.queue.retry_failed()

    def run() -> None:
        try:
            asyncio.run(service.run_once())
        except Exception:  # noqa: BLE001 - 后台失败只记录
            logger.exception("memory capture retry failed")

    background.add_task(run)
    return {"state": "scheduled", "retried": retried}


@app.get("/tools/catalog")
async def tools_catalog() -> dict:
    """返回 Agent 可调用工具的只读分组目录（Settings「工具」页）。"""
    from tlb_agent.tools.catalog import build_tools_catalog

    return build_tools_catalog()


@app.get("/trusted-roots")
async def list_trusted_roots() -> dict:
    """列出可信工作根（含未确认的 suggested 项）。"""
    from tlb_agent.core.trusted_roots import load_roots

    roots = load_roots(include_inactive=True)
    return {
        "roots": [
            {"path": r.path, "scope": r.scope, "source": r.source, "active": r.active()}
            for r in roots
        ]
    }


@app.post("/trusted-roots")
async def add_trusted_root(payload: dict) -> dict:
    """新增/更新一条可信工作根。宽目录会被拒绝。"""
    from tlb_agent.core.trusted_roots import add_root

    path = str(payload.get("path", "")).strip()
    scope = str(payload.get("scope", "rw")).strip() or "rw"
    source = str(payload.get("source", "user")).strip() or "user"
    try:
        root = add_root(path, scope=scope, source=source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"path": root.path, "scope": root.scope, "source": root.source}


@app.delete("/trusted-roots")
async def delete_trusted_root(path: str = Query(...)) -> dict:
    from tlb_agent.core.trusted_roots import remove_root

    removed = remove_root(path)
    if not removed:
        raise HTTPException(status_code=404, detail="root not found")
    return {"removed": True}


@app.get("/trusted-roots/suggest")
async def suggest_trusted_roots() -> dict:
    """推断候选可信根（monorepo 兄弟目录、应用数据根），不自动生效。

    仅返回建议项，需用户显式确认后才写入配置（source=user）。
    """
    import os
    from pathlib import Path

    from tlb_agent.core.paths import data_root
    from tlb_agent.core.settings import AgentSettings
    from tlb_agent.core.trusted_roots import is_wide_root, load_roots, _normalize

    existing = {_normalize(r.path) for r in load_roots(include_inactive=True)}
    candidates: list[dict] = []

    def _offer(path: str, reason: str) -> None:
        try:
            normalized = _normalize(path)
        except Exception:
            return
        if normalized in existing or is_wide_root(normalized):
            return
        if not Path(normalized).exists():
            return
        candidates.append({"path": normalized, "scope": "rw", "reason": reason})

    vault = (AgentSettings().tlb_vault_path or "").strip()
    if vault:
        vault_path = Path(vault).resolve()
        # 同 git 仓 / monorepo 根：向上找到最近的 .git 或 workspace 配置
        cursor = vault_path.parent
        for _ in range(6):
            if cursor == cursor.parent:
                break
            if (cursor / ".git").exists() or (cursor / "pnpm-workspace.yaml").exists():
                _offer(str(cursor), "monorepo / git 根")
                break
            cursor = cursor.parent
    _offer(str(data_root()), "Trilobite 数据根")
    return {"candidates": candidates}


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
    from tlb_agent.skills_loader import edit_skill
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
# 计划只经 /chat 工具写入 PlanStore（Agent 自主调用 create_plan 工具，见
# plans/plan_tools.py）；本文件只提供 GET 与 cancel。
#
# 运行时状态存 .inknote/agent-scratch/plans.db（Python 独占），
# 正式写入笔记库必须通过 Rust 命令（经用户确认），不在此处直接落盘。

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


# ── 授权门控 ──────────────────────────────────────────────────────────────────

class AuthDecision(BaseModel):
    approved: bool
    choice: str | None = None  # MCP 审批：once | session | always | deny


@app.post("/auth/{request_id}/decision")
async def auth_decision(request_id: str, body: AuthDecision) -> dict:
    """接收前端用户对高权限工具调用的授权决定，解除 Agent 的等待阻塞。

    调用时机：Agent 执行需要授权的工具（如 shell、python_repl）时，
    前端弹出确认对话框，用户点击「允许/拒绝」后调用此接口。
    """
    from tlb_agent.mcp import policy as mcp_policy

    if mcp_policy.pending_approval(request_id) is not None:
        # MCP 审批：支持 本会话 / 始终 等细分选项，写入策略后再唤醒等待方。
        choice = "deny" if not body.approved else (body.choice or "once")
        try:
            mcp_policy.resolve_approval(request_id, choice)  # type: ignore[arg-type]
        except mcp_policy.PolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        resolve_auth(request_id, choice != "deny")
        return {"ok": True, "choice": choice}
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
    from tlb_agent.importers.epub import parse_epub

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
    """Queue an incremental semantic update for a workspace text file.

    ``project_id`` 非空时写入该项目的索引桶（REQ-62）；为空时沿用进程解析结果。
    """
    status = await _note_index_scheduler.enqueue(
        IndexNoteRequest(
            note_id=req.path,
            title=req.title,
            content=req.content,
            project_id=req.project_id,
        )
    )
    return {"status": status}


@app.post("/index/document/delete")
async def delete_indexed_document(req: DeleteIndexedDocumentRequest) -> dict:
    # Queue an empty latest revision so a pending/in-flight autosave cannot
    # recreate stale vectors after a delete or move.
    status = await _note_index_scheduler.enqueue(
        IndexNoteRequest(
            note_id=req.path,
            title="",
            content="",
            project_id=req.project_id,
        )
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
