from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from pydantic import ValidationError
from websockets.exceptions import InvalidStatus, ConnectionClosed

import logging

from .models import (MAX_AUDIO_BYTES, CaptureStart, ControlRequest, NarrationRequest,
                     TtsRequest, VoiceError, VoiceRequest, DialogueRequest,
                     SessionRequest, TurnRequest, QueryCancelRequest, QueryResultsRequest, BNotificationAck,
                     ThreadDetailRequest, PlaybackAck, AuthDecision)
from .providers import DoubaoAsr, asr_frame, parse_asr_frame
from .local_provider import LocalAsrSession, LocalStreamSession
from .service import get_voice_service
from .speakers import DEFAULT_SPEAKER, speaker_catalog
from .dialogue import encoded_reply
from .results import ResultDisplayAck, ResultDisplayRequest, ResultReference, ResultStore
from .user_response import UserResponseInput
from . import observation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice")

# Transport liveness only: never speech, playback completion, or task progress.
DIALOGUE_HEARTBEAT_SECONDS = 2.0

# 旧实现把「主动开口」的长提示当成用户发言落了库（REQ-292 修正前）。那不是用户
# 说过的话，回到历史里只会显示成一条看不懂的气泡，恢复与详情都跳过它。
def _is_prompt_leak(turn) -> bool:
    from .threads import is_prompt_leak

    return is_prompt_leak(turn.role, turn.content)


def record_dialogue_turn(req: DialogueRequest, role: str, text: str, thread_id: str = "",
                         tools: list[dict] | None = None, lang: str = "") -> None:
    """持久化语音轮次的可见文本（不含音频）；失败不得影响语音链路。

    未持久化的旧语音历史无法回填，这里只保证从此以后可查。thread_id 让这些轮次
    归到某一段（REQ-196），恢复时才能按段取回最近几轮；tools 是该轮的工具轨迹
    （REQ-197），与结论同一行存放。
    """
    if not isinstance(text, str) or not text.strip():
        return
    try:
        from tlb_agent.core.paths import data_root
        from tlb_agent.memory.event_capture import record_voice_turn
        from .threads import VoiceThreadStore, is_prompt_leak

        if is_prompt_leak(role, text):
            # 占位轮（主动开口的省略号）与旧提示泄漏都不是用户说过的话。
            # 落库后会变成一串「用户：……」，模型会把它当真实发言评论。
            return

        root = data_root()
        record_voice_turn(root, turn_id=f"{req.request_id}:{role}", role=role, text=text,
                          project_id=None, created_at=time.time(), thread_id=thread_id or None,
                          tools=tools)
        if thread_id:
            # 先正文后索引：正文丢了而计数先涨，恢复时会读到「有段没内容」。
            VoiceThreadStore(root).record(thread_id, role, text, lang=lang)
    except Exception:  # noqa: BLE001 - 记忆失败不影响对话
        logger.warning("voice turn not recorded in memory", exc_info=True)


def resolve_thread(req: DialogueRequest) -> tuple[str, str]:
    """确定本轮属于哪一段，并取出该段开头该带的交接文本（REQ-196）。

    失败一律降级成「无段、无交接」：历史接不上比语音起不来代价小得多。
    """
    thread_id = (req.thread_id or "").strip()
    if not thread_id:
        # 没带段的请求（旧客户端、B 通知轮次）保持原行为：不建段、不写索引，
        # 轮次正文照旧落 voice-turns.jsonl。会话段由 /thread/resume 显式开启。
        return "", ""
    try:
        from tlb_agent.core.paths import data_root
        from .threads import VoiceThreadStore

        return thread_id, VoiceThreadStore(data_root()).pending_carry_over(thread_id)
    except Exception:  # noqa: BLE001 - 线程不可用不影响本轮对话
        logger.warning("voice thread resolve failed", exc_info=True)
        return thread_id, ""


def reply_language(req: DialogueRequest, thread_id: str, speaker: str = "",
                   fallback_speaker: str = "") -> str:
    """这一轮该用哪种语言回答（REQ-299）。

    主动开口没有本轮用户话语，直接落到「本段最近一次用户语种」；全新会话再退到
    界面语言；都判不出来返回空串，由调用方不加锁定（保守，不硬猜）。最后按当前
    音色收口：读不出来的语种换成英语，避免回答对了却整段没有声音。
    """
    from .speech_lang import resolve_reply_language, settle_reply_language

    proactive = bool(getattr(req, "proactive", False))
    utterance = "" if proactive else req.messages[-1].content
    thread_lang = ""
    if thread_id:
        try:
            from tlb_agent.core.paths import data_root
            from .threads import VoiceThreadStore

            thread_lang = VoiceThreadStore(data_root()).thread_language(thread_id)
        except Exception:  # noqa: BLE001 - 读不到语种就当这段没记录过
            thread_lang = ""
    lang = resolve_reply_language(utterance=utterance, thread_lang=thread_lang, locale=req.locale)
    return settle_reply_language(lang, speaker, fallback_speaker)


def thread_view_payload(view) -> dict:
    return {
        "thread_id": view.thread_id,
        "resumed": view.resumed,
        "recent": [{"role": turn.role, "content": turn.content} for turn in view.recent
                   if not _is_prompt_leak(turn)],
        "has_previous": view.has_previous,
    }


def authenticated(token: str) -> bool:
    expected = get_voice_service().settings.tlb_voice_session_token
    return bool(expected) and secrets.compare_digest(token.encode(), expected.encode())


def require_token(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer ") or not authenticated(authorization[7:]):
        raise HTTPException(status_code=401, detail="voice_unauthorized")


def http_error(error: VoiceError):
    detail = {"code": error.code, "message": error.message}
    if error.speech_text:
        detail["speech_text"] = error.speech_text
    return HTTPException(status_code=error.status, detail=detail)


@router.get("/observation/model", dependencies=[Depends(require_token)])
async def observation_model():
    return observation.target(get_voice_service().settings)


@router.get("/observation/control", dependencies=[Depends(require_token)])
async def observation_control():
    service = get_voice_service()
    if not service.settings.tlb_voice_allowed:
        raise HTTPException(403, "observation_unavailable")
    notices = service.monitoring.notices(service_supervisor())
    command = service.monitoring.command
    if command and command["expires"] < time.time():
        service.monitoring.command = command = None
    return {"command": command, "notices": notices, "visual": service.monitoring.list()["visual"]}


def service_supervisor():
    from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
    return get_chat_supervisor()


@router.post("/observation/control", dependencies=[Depends(require_token)])
async def observation_report(request: Request):
    service = get_voice_service()
    if not service.settings.tlb_voice_allowed:
        raise HTTPException(403, "observation_unavailable")
    raw = await request.body()
    if len(raw) > 12_000:
        raise HTTPException(413, "report_too_large")
    try:
        report = observation.MonitorReport.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "invalid_report") from None
    monitor = service.monitoring
    if report.command_id and monitor.command and report.command_id == monitor.command["id"]:
        monitor.command = None
    for identity in report.ack:
        monitor.ack(identity)
    if report.surface == "preview" and report.state is not None:
        monitor.visual = {**report.model_dump(exclude={"command_id", "ack", "surface"}), "observed_at": time.time()}
        if report.state == "stopped":
            monitor.alerts.clear()
    return {"ok": True}


@router.post("/observation/compare", dependencies=[Depends(require_token)])
async def observation_compare(request: Request):
    # Do not let validation errors echo user images in a 422 response.
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 6_010_000:
            raise HTTPException(413, "observation_too_large")
        body.extend(chunk)
    try:
        pair = observation.Comparison.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "invalid_observation") from None
    if await request.is_disconnected():
        raise HTTPException(499, "observation_closed")
    return await observation.compare(get_voice_service().settings, pair)


@router.post("/observation/alert", dependencies=[Depends(require_token)])
async def observation_alert(req: observation.VisionAlert):
    """画面命中：写入语音通知队列，由 /b/notifications 取走后朗读。"""
    service = get_voice_service()
    if not service.settings.tlb_voice_allowed:
        raise HTTPException(403, "observation_unavailable")
    return service.monitoring.match(req.token, req.text)


@router.get("/status", dependencies=[Depends(require_token)])
async def status():
    return get_voice_service().status()


@router.get("/models", dependencies=[Depends(require_token)])
async def models():
    """本地语音引擎与模型就绪状态；设置页据此渲染下载入口。"""
    return get_voice_service().model_status()


@router.get("/speakers", dependencies=[Depends(require_token)])
async def speakers():
    """豆包音色候选（REQ-313）：设置页「音色」下拉的数据源。

    与 /models 不同，它不碰运行时——目录是静态数据，语音服务没就绪也应当能读，
    否则用户刚装好还没启用的那一刻，下拉会空着。
    """
    return {"speakers": speaker_catalog(), "default": DEFAULT_SPEAKER}


@router.post("/models/engine", dependencies=[Depends(require_token)])
async def models_engine():
    """安装本地语音解释器（独立 venv + sherpa-onnx）；进度见 GET /voice/models。"""
    return get_voice_service().start_engine_install()


@router.post("/models/download", dependencies=[Depends(require_token)])
async def models_download():
    """启动本地语音模型下载；进度通过 GET /voice/models 轮询。"""
    return get_voice_service().start_model_download()


@router.post("/control", dependencies=[Depends(require_token)])
async def control(req: ControlRequest):
    try:
        get_voice_service().control(req.enabled, req.narration_enabled)
        return get_voice_service().status()
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/cancel", dependencies=[Depends(require_token)])
async def cancel(req: VoiceRequest):
    service = get_voice_service()
    task = service.jobs.get(req.request_id)
    service.cancel(req.request_id)
    if task:
        await asyncio.gather(task, return_exceptions=True)
    return {"cancelled": True}


@router.post("/interrupt", dependencies=[Depends(require_token)])
async def interrupt(req: TurnRequest):
    service = get_voice_service()
    try:
        old_turn = service.tool_tasks.interrupt(req.session_id, req.window_id, req.turn_revision)
    except VoiceError as error:
        raise http_error(error) from error
    # Invalidate first, then release ONLY the response lease. Query jobs have
    # their own owner and may finish while this response is being cleaned up.
    task = service.jobs.get(old_turn)
    if task:
        service.cancel(old_turn)
        await asyncio.gather(asyncio.shield(task), return_exceptions=True)
        if service.jobs.get(old_turn) is task:
            service.jobs.pop(old_turn, None)
        service.dialogue_jobs.discard(old_turn)
    return {"interrupted": True}


@router.post("/playback/ack", dependencies=[Depends(require_token)])
async def playback_ack(req: PlaybackAck):
    try:
        speech = get_voice_service().speech_replies.get(req.request_id)
        if speech is None:
            raise VoiceError("speech_not_found", "讲解请求已结束或失效", 409)
        return speech.acknowledge(req)
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/auth/decision", dependencies=[Depends(require_token)])
async def auth_decision(req: AuthDecision):
    """用户对一条语音授权请求的决定（REQ-204）。

    已超时、已取消或根本不存在的请求返回 409：晚到的决策既不能放行任何东西，
    也不该让前端以为它批准的那次调用还会执行。
    """
    resolved = get_voice_service().auth_bridge.resolve(req.auth_id, req.approved)
    if not resolved:
        raise http_error(VoiceError("auth_stale", "这条授权请求已失效", 409))
    return {"resolved": True, "auth_id": req.auth_id, "approved": req.approved}


@router.post("/response-wait/input", dependencies=[Depends(require_token)])
async def response_wait_input(req: UserResponseInput):
    try:
        waiter = get_voice_service().user_response_waits.get(req.request_id)
        if waiter is None:
            raise VoiceError("stale_wait", "等待用户回应的轮次已结束", 409)
        receipt, _ = waiter.submit(req)
        return receipt
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/thread/resume", dependencies=[Depends(require_token)])
async def thread_resume(req: VoiceRequest):
    """这一轮该接哪一段，以及该段最近的原文（REQ-196）。

    切换依据只有空闲间隔与容量，不看日历：跨零点接着说仍是同一段；
    隔了一夜再开口会开新段，但带上上一段的交接。
    """
    from tlb_agent.core.paths import data_root
    from .threads import VoiceThreadStore

    try:
        view = VoiceThreadStore(data_root()).resolve()
    except Exception as error:  # noqa: BLE001 - 存储异常要如实报，不假装有空历史
        logger.warning("voice thread resume failed", exc_info=True)
        raise http_error(VoiceError("thread_unavailable", "语音历史暂不可用，请稍后重试", 503)) from error
    return thread_view_payload(view)


@router.post("/thread/list", dependencies=[Depends(require_token)])
async def thread_list(req: VoiceRequest):
    """历史对话列表（REQ-197）：按最近活动倒序，只列有轮次的段。

    读不出来时返回空列表而不是报错：面板空着比整页红字更有用，用户还能继续说话。
    """
    try:
        from tlb_agent.core.paths import data_root
        from .threads import VoiceThreadStore

        items = await asyncio.to_thread(VoiceThreadStore(data_root()).list_threads)
    except Exception:  # noqa: BLE001 - 历史不可读不该影响对话
        logger.warning("voice thread list failed", exc_info=True)
        items = []
    return {"threads": [
        {"thread_id": item.thread_id, "started_at": item.started_at, "last_at": item.last_at,
         "turns": item.turns, "preview": item.preview, "has_tools": item.has_tools}
        for item in items
    ]}


@router.post("/thread/detail", dependencies=[Depends(require_token)])
async def thread_detail(req: ThreadDetailRequest):
    """某一段的完整过程：双方原话 + 机器人每轮的工具链（REQ-197）。"""
    try:
        from tlb_agent.core.paths import data_root
        from .threads import VoiceThreadStore

        turns = await asyncio.to_thread(VoiceThreadStore(data_root()).turns, req.thread_id)
    except Exception:  # noqa: BLE001
        logger.warning("voice thread detail failed", exc_info=True)
        turns = []
    return {"thread_id": req.thread_id, "turns": [
        {"role": turn.role, "content": turn.content, "created_at": turn.created_at,
         "tools": list(turn.tools), "turn_id": turn.turn_id, "results": list(turn.results)}
        for turn in turns if not _is_prompt_leak(turn)
    ]}


@router.post("/results/read", dependencies=[Depends(require_token)])
async def read_result(req: ResultReference):
    from tlb_agent.core.paths import data_root
    try:
        return ResultStore(data_root()).read(req.result_id, req.revision)
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/results/delete", dependencies=[Depends(require_token)])
async def delete_result(req: ResultReference):
    from tlb_agent.core.paths import data_root
    try:
        return ResultStore(data_root()).delete(req.result_id, req.revision)
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/results/validate", dependencies=[Depends(require_token)])
async def validate_result_display(req: ResultDisplayRequest):
    try:
        get_voice_service().tool_tasks.current(req.session_id, req.window_id, req.request_id, req.turn_revision)
        return {"current": True}
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/results/ack", dependencies=[Depends(require_token)])
async def acknowledge_result_display(req: ResultDisplayAck):
    service = get_voice_service()
    try:
        service.tool_tasks.current(req.session_id, req.window_id, req.request_id, req.turn_revision)
        pending = service.result_displays.get(req.display_id)
        if pending is None:
            raise VoiceError("result_display_expired", "展示请求已失效", 409)
        original, result, receipt = pending
        if ((original.session_id, original.window_id, original.request_id, original.turn_revision)
                != (req.session_id, req.window_id, req.request_id, req.turn_revision)
                or (result["result_id"], result["revision"]) != (req.result_id, req.revision)):
            raise VoiceError("stale_turn", "展示不属于当前语音轮次", 409)
        shown = req.shown
        if shown and result.get("kind") == "presentation":
            from tlb_agent.presentations.service import get_presentations
            presentations = get_presentations()
            shown = False
            for _ in range(32):
                service.tool_tasks.current(req.session_id, req.window_id, req.request_id, req.turn_revision)
                if any(v["result_id"] == req.result_id and v["revision"] == req.revision and v["ready"]
                       and v["display_request_id"] == req.request_id and time.monotonic() - v["last_seen"] < 10
                       for v in presentations.instances.values()):
                    shown = True
                    break
                await asyncio.sleep(.25)
        if not receipt.done():
            receipt.set_result(shown)
        return {"shown": shown}
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/thread/previous", dependencies=[Depends(require_token)])
async def thread_previous(req: VoiceRequest):
    """强制续接上一条段（「接着上一段说」）。没有更早的段时返回空 thread_id。"""
    from tlb_agent.core.paths import data_root
    from .threads import VoiceThreadStore

    try:
        view = VoiceThreadStore(data_root()).previous()
    except Exception:  # noqa: BLE001
        logger.warning("voice thread previous failed", exc_info=True)
        view = None
    if view is None:
        return {"thread_id": "", "resumed": False, "recent": [], "has_previous": False}
    return thread_view_payload(view)


@router.post("/session/close", dependencies=[Depends(require_token)])
async def close_session(req: SessionRequest):
    service = get_voice_service()
    try:
        await service.close_session(req.session_id, req.window_id)
    except VoiceError as error:
        raise http_error(error) from error
    return {"closed": True}


@router.post("/queries/results", dependencies=[Depends(require_token)])
async def query_results(req: QueryResultsRequest):
    try:
        return get_voice_service().tool_tasks.results(req.session_id, req.window_id, req.request_id,
                                                     req.turn_revision, req.after_seq)
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/queries/cancel", dependencies=[Depends(require_token)])
async def cancel_query(req: QueryCancelRequest):
    try:
        return await get_voice_service().tool_tasks.cancel(req.session_id, req.window_id, req.tool_task_id)
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/b/notifications", dependencies=[Depends(require_token)])
async def b_notifications(req: SessionRequest):
    service = get_voice_service()
    try:
        service.tool_tasks.session(req.session_id, req.window_id)
        with service.b_bridge.connect() as db:
            revision = db.execute("SELECT COALESCE(MAX(created_at),0) FROM delegations").fetchone()[0]
        return {"notifications": (service.monitoring.notices(service_supervisor()) +
                                 service.b_bridge.events(req.session_id))[:1], "directory_revision": revision}
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/b/notifications/ack", dependencies=[Depends(require_token)])
async def b_notification_ack(req: BNotificationAck):
    service = get_voice_service()
    try:
        service.tool_tasks.session(req.session_id, req.window_id)
        if req.notification_id.startswith(("watch-", "vision-")):
            service.monitoring.ack(req.notification_id)
        else:
            service.b_bridge.ack(req.session_id, req.notification_id)
        return {"acked": True}
    except VoiceError as error:
        raise http_error(error) from error


async def run_job(request_id: str, request: Request, factory):
    service = get_voice_service()
    service.assert_can_synthesize()
    task = asyncio.create_task(factory())
    service.jobs[request_id] = task

    async def watch_disconnect():
        while not await request.is_disconnected():
            await asyncio.sleep(0.1)
        task.cancel()

    watcher = asyncio.create_task(watch_disconnect())
    try:
        return await task
    except asyncio.CancelledError as error:
        raise VoiceError("cancelled", "语音已停止", 409) from error
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        service.jobs.pop(request_id, None)


@router.post("/tts", dependencies=[Depends(require_token)])
async def tts(req: TtsRequest, request: Request):
    try:
        # preview=True 是设置页试听：只用配置里的主语色，不换备用/专用音色。
        preview = {"preview": True} if req.preview else {}
        audio = await run_job(req.request_id, request,
                              lambda: get_voice_service().tts(req.text, tone=req.tone, **preview))
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/narration", dependencies=[Depends(require_token)])
async def narration(req: NarrationRequest, request: Request):
    try:
        result = await run_job(req.request_id, request, lambda: get_voice_service().narration(req))
        if result is None:
            return Response(status_code=204)
        text, audio, tone = result
        return {"request_id": req.request_id, "speech_text": text, "tone": tone,
                "audio": {"mime_type": "audio/wav", "data_base64": base64.b64encode(audio).decode()}}
    except VoiceError as error:
        raise http_error(error) from error


@router.post("/dialogue", dependencies=[Depends(require_token)])
async def dialogue(req: DialogueRequest):
    service = get_voice_service()
    notification_text = None
    try:
        service.require_ready()
        service.assert_can_synthesize()
        if req.notification_id:
            if not req.session_id:
                raise VoiceError("session_required", "任务通知需要有效语音会话", 409)
            service.tool_tasks.session(req.session_id, req.window_id)
            if req.notification_id.startswith(("watch-", "vision-")):
                notices = service.monitoring.notices(service_supervisor())
                notice = next((n for n in notices if n["notification_id"] == req.notification_id), None)
                if notice is None:
                    raise VoiceError("notice_stale", "这条任务通知已失效", 409)
                notification_text = notice["text"]
            else:
                notification_text = service.b_bridge.notification(req.session_id, req.notification_id)
        if req.messages[-1].role != "user":
            raise VoiceError("invalid_dialogue", "语音对话必须以用户消息结束")
        if req.session_id:
            service.tool_tasks.begin_turn(req.session_id, req.window_id, req.request_id, req.turn_revision)
    except VoiceError as error:
        raise http_error(error) from error

    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=16)
    thread_id, carry_over = resolve_thread(req)
    # 本轮语言在这里一次算清并写回请求（REQ-299）：下游拼提示词、播报进度都读
    # req.language，不再各自按「最后一条消息」猜一遍，也就不会两处判出两个答案。
    language = reply_language(
        req, thread_id, service.config.doubao.speaker, service.config.doubao.fallback_speaker
    )
    proactive = bool(getattr(req, "proactive", False))
    updates: dict = {"language": language}
    if proactive and thread_id:
        updates["thread_id"] = thread_id
    req = req.model_copy(update=updates)
    if not proactive and not req.notification_id:
        # 主动开口不落用户轮（REQ-292）：否则下次进历史会显示成一条用户没说过的话。
        record_dialogue_turn(req, "user", req.messages[-1].content, thread_id, lang=language)

    def current():
        if req.session_id:
            try:
                service.tool_tasks.current(req.session_id, req.window_id, req.request_id, req.turn_revision)
            except VoiceError:
                return False
        return True

    async def produce():
        # 只在确实有额外上下文时才传关键字参数：既保住对旧调用方式的兼容，
        # 也让每个分支的入参一眼可读（无段、无通知就是最朴素的两参数调用）。
        if carry_over:
            stream = encoded_reply(req, service, notification_text=notification_text, carry_over=carry_over)
        elif notification_text is not None:
            stream = encoded_reply(req, service, notification_text=notification_text)
        else:
            stream = encoded_reply(req, service)
        answer: list[str] = []
        answer_req = req
        try:
            async for data in stream:
                if not current():
                    return
                try:
                    event = json.loads(data)
                except ValueError:
                    event = None
                if (isinstance(event, dict) and event.get("type") == "sentence"
                        and event.get("kind") == "answer" and isinstance(event.get("text"), str)):
                    answer.append(event["text"])
                if (isinstance(event, dict) and event.get("type") == "user_wait"
                        and event.get("phase") == "finished" and event.get("response_text")):
                    split_req = req.model_copy(update={"request_id": f"{req.request_id}:{event['wait_id']}"})
                    # The first assistant piece keeps the original stable ID:
                    # saved presentation refs already point to that turn.
                    record_dialogue_turn(answer_req, "assistant", "".join(answer), thread_id)
                    answer.clear()
                    record_dialogue_turn(split_req, "user", event["response_text"], thread_id)
                    answer_req = split_req
                await queue.put(data)
        finally:
            await stream.aclose()
            # 轨迹与结论同批落盘（REQ-197）；take 是取走即清，同一轮不会重复记两次。
            record_dialogue_turn(answer_req, "assistant", "".join(answer), thread_id,
                                 tools=service.take_dialogue_trace(req.request_id))
            if service.jobs.get(req.request_id) is asyncio.current_task():
                service.jobs.pop(req.request_id, None)
            service.dialogue_jobs.discard(req.request_id)

    # Reserve before returning HTTP headers: concurrent requests cannot both pass
    # the busy check while their lazy response iterators have not started yet.
    worker = asyncio.create_task(produce())
    service.jobs[req.request_id] = worker
    service.dialogue_jobs.add(req.request_id)

    def release(_):
        # Also covers cancellation before produce() gets its first instruction.
        if service.jobs.get(req.request_id) is worker:
            service.jobs.pop(req.request_id, None)
            service.dialogue_jobs.discard(req.request_id)

    worker.add_done_callback(release)

    def output(data: str) -> str:
        # One metadata record per paragraph, no speech text or PCM payload.
        event = json.loads(data)
        if event.get("type") == "sentence_end":
            logger.info("Voice sentence_end output segment=%s playback_id=%s bytes=%s",
                        event.get("segment"), event.get("playback_id"), len(data.encode("utf-8")),
                        extra={"run_id": req.request_id, "event": "voice.dialogue"})
        return data

    async def body():
        pending = None
        try:
            while current():
                if pending is None:
                    # Drain already queued events before considering worker EOF.
                    # Keep this same waiter across heartbeats: cancelling/replacing
                    # it can strand or consume a paragraph's final event.
                    if not queue.empty():
                        yield output(queue.get_nowait())
                        continue
                    if worker.done():
                        if not worker.cancelled():
                            worker.result()
                        break
                    pending = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait((pending, worker), timeout=DIALOGUE_HEARTBEAT_SECONDS,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not current():
                    break
                if pending.done():
                    data = pending.result()
                    pending = None
                    yield output(data)
                elif not done:
                    # Keep the HTTP stream moving while the model/PCM receipt is
                    # pending. No synthesized/played claim and no new tool call.
                    identity = {"session_id": req.session_id, "turn_revision": req.turn_revision} if req.session_id else {}
                    yield json.dumps({"type": "heartbeat", "request_id": req.request_id} | identity) + "\n"
                else:
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
                    pending = None
        finally:
            if pending is not None:
                pending.cancel()
            if not worker.done() and not worker.cancelling():
                worker.cancel()
            await asyncio.gather(asyncio.shield(worker), *([pending] if pending else []), return_exceptions=True)
            if service.jobs.get(req.request_id) is worker:
                service.jobs.pop(req.request_id, None)
            service.dialogue_jobs.discard(req.request_id)

    return StreamingResponse(body(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


async def _capture_local(socket: WebSocket, service, start: CaptureStart, capture_id: str) -> None:
    """本地识别入口。

    单段录音沿用整段识别；连续会话转 ``_capture_local_stream``，按前端报上来的
    段边界分段识别。两条路径共用同一套录音契约（分包大小、实时速率），区别只在
    何时把音频送进引擎——SenseVoice 非流式，所以任何一条路径都不产生 partial。
    """
    engine = service.local_engine
    if engine is None:
        raise VoiceError(
            "local_engine_unavailable", "本地语音未配置解释器或模型目录", 409
        )

    if start.continuous:
        await _capture_local_stream(socket, service, start, capture_id)
        return

    session = LocalAsrSession(engine)
    await socket.send_json({"type": "ready", "capture_id": capture_id})
    total = 0
    begin = time.monotonic()
    async with asyncio.timeout(50):
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            audio = message.get("bytes")
            if audio is not None:
                if not audio or len(audio) % 2 or len(audio) > 6400:
                    raise VoiceError("invalid_audio", "音频分包无效")
                total += len(audio)
                if total > MAX_AUDIO_BYTES or total / 32000 > time.monotonic() - begin + 1:
                    raise VoiceError("invalid_audio", "音频超出时长或实时发送限制")
                session.feed(audio)
                continue

            control_text = message.get("text") or "{}"
            if len(control_text) > 4096:
                raise VoiceError("invalid_audio", "录音控制消息过大")
            command = json.loads(control_text)
            if not isinstance(command, dict):
                raise VoiceError("invalid_audio", "录音控制消息无效")
            if command.get("type") == "cancel":
                return
            if command.get("type") != "finish":
                raise VoiceError("invalid_audio", "录音控制消息无效")
            if not total:
                raise VoiceError("no_speech", "没有可识别的语音")

            text = await session.finish()
            if not text.strip():
                raise VoiceError("no_speech", "没有识别到语音，请重新录制")
            service.tested["asr"] = "verified"
            await socket.send_json({
                "type": "transcript",
                "capture_id": capture_id,
                "text": text.strip(),
                "duration_ms": total * 1000 // 32000,
            })
            return


async def _capture_local_stream(
    socket: WebSocket, service, start: CaptureStart, capture_id: str
) -> None:
    """本地连续会话：按前端 VAD 报的段边界分段识别。

    ready 里带 ``segment_end_required``，前端据此在每个语音段结束时发
    ``segment_end``。服务端不重复跑一套能量 VAD：只把两次段边界之间的 PCM
    整段送进引擎，回传 ``end_time``。两套自适应门限必然差几十到几百毫秒，
    而前端会用 ``after_local_end`` 丢掉越界结果，所以边界只认前端那一套。
    """
    engine = service.local_engine
    assert engine is not None
    session = LocalStreamSession(engine)
    # 连续会话必须同时开一个工具会话。ready 不带 session_id 时，前端不会把
    # 后续 /dialogue 当会话请求发（它拿不到 session_id），后端 dialogue 于是
    # 落到 plain_text 分支，模型一个工具都没有，只能回「还没接联网」。
    # 豆包连续路径同样在发 ready 前 open，两条路径必须一致。
    session_id = uuid.uuid4().hex
    service.tool_tasks.open(session_id, start.window_id)
    try:
        await socket.send_json({
            "type": "ready",
            "capture_id": capture_id,
            "session_id": session_id,
            "segment_end_required": True,
        })
        begin = time.monotonic()
        total = 0
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            audio = message.get("bytes")
            if audio is not None:
                if not audio or len(audio) % 2 or len(audio) > 6400:
                    raise VoiceError("invalid_audio", "音频分包无效")
                total += len(audio)
                # 只限制「发得比实时快」，不限制总时长：连续会话本来就该能开很久。
                if total / 32000 > time.monotonic() - begin + 1:
                    raise VoiceError("invalid_audio", "音频超出实时发送限制")
                session.feed(audio)
                continue

            control_text = message.get("text") or "{}"
            if len(control_text) > 4096:
                raise VoiceError("invalid_audio", "录音控制消息过大")
            command = json.loads(control_text)
            if not isinstance(command, dict):
                raise VoiceError("invalid_audio", "录音控制消息无效")
            kind = command.get("type")
            if kind == "cancel":
                return
            if kind not in {"segment_end", "finish"}:
                raise VoiceError("invalid_audio", "录音控制消息无效")

            text, end_ms = await session.flush()
            if text.strip():
                service.tested["asr"] = "verified"
                await socket.send_json({
                    "type": "transcript",
                    "capture_id": capture_id,
                    "text": text.strip(),
                    "end_time": end_ms,
                })
            if kind == "finish":
                return
    finally:
        try:
            if service._tool_tasks is not None:
                await service.close_session(session_id, start.window_id)
        except (RuntimeError, WebSocketDisconnect):
            pass


@router.websocket("/asr")
async def asr(socket: WebSocket):
    await socket.accept()
    service = get_voice_service()
    capture_id = ""
    owned = False
    receivers = []
    session_id = None
    task = asyncio.current_task()
    try:
        raw = await asyncio.wait_for(socket.receive_text(), 5)
        if len(raw) > 4096:
            raise VoiceError("invalid_audio", "录音参数过大")
        start = CaptureStart.model_validate_json(raw)
        capture_id = start.capture_id
        if not authenticated(start.token):
            raise VoiceError("permission_denied", "语音会话鉴权失败", 401)
        service.require_ready()
        if start.audio != {"sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"}:
            raise VoiceError("invalid_audio", "音频需要16kHz单声道PCM16")
        service.assert_can_capture()
        await service.asr_lock.acquire()
        owned = True
        service.captures.add(task)
        if service.config.asr_provider == "local":
            await _capture_local(socket, service, start, capture_id)
            return
        provider = DoubaoAsr(service.settings.tlb_voice_doubao_api_key, service.config.doubao.asr_resource_id,
                             streaming=start.continuous)
        async with provider.connection() as upstream:
            await provider.initialize(upstream)
            if start.continuous:
                session_id = uuid.uuid4().hex
                service.tool_tasks.open(session_id, start.window_id)
            await socket.send_json({"type": "ready", "capture_id": capture_id,
                                    **({"session_id": session_id} if session_id else {})})
            final_text = ""
            finished = asyncio.Event()

            async def receive_results():
                nonlocal final_text
                confirmed_end = -1
                partial = ""
                async for data in upstream:
                    if not isinstance(data, bytes):
                        raise VoiceError("provider_protocol_error", "识别响应异常", 502)
                    payload, last = parse_asr_frame(data)
                    result = payload.get("result") or payload.get("payload_msg", {}).get("result") or {}
                    if isinstance(result, dict) and "text" in result:
                        final_text = str(result["text"])
                    if start.continuous and isinstance(result, dict):
                        utterances = result.get("utterances") or []
                        for utterance in utterances:
                            if not isinstance(utterance, dict) or utterance.get("definite") is not True:
                                continue
                            end = utterance.get("end_time")
                            text = str(utterance.get("text") or "").strip()
                            if not isinstance(end, (int, float)) or end <= confirmed_end or not text:
                                continue
                            confirmed_end = end
                            service.tested["asr"] = "verified"
                            await socket.send_json({"type": "transcript", "capture_id": capture_id,
                                                    "text": text, "end_time": end})
                        unstable = [u for u in utterances if isinstance(u, dict) and u.get("definite") is not True]
                        current = "".join(str(u.get("text") or "") for u in unstable)
                        if current != partial:
                            partial = current
                            end_times = [u["end_time"] for u in unstable if isinstance(u.get("end_time"), (int, float))]
                            await socket.send_json({"type": "partial", "capture_id": capture_id, "text": current,
                                                    "end_time": max(end_times) if end_times else None})
                    if last:
                        finished.set()
                        return
                raise VoiceError("provider_protocol_error", "识别连接未完整结束", 502)

            receiver = asyncio.create_task(receive_results())
            receivers.append(receiver)
            sequence, total, ending = 2, 0, False
            begin = time.monotonic()
            # A bounded session, not a 30-second utterance. Disconnect releases the
            # same capture lease; no per-utterance reconnect or trailing lock.
            async with asyncio.timeout(3600 if start.continuous else 50):
                while True:
                    incoming = asyncio.create_task(socket.receive())
                    receivers.append(incoming)
                    done, _ = await asyncio.wait((incoming, receiver), timeout=15 if ending else 32,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if incoming not in done:
                        incoming.cancel()
                        await asyncio.gather(incoming, return_exceptions=True)
                    if receiver in done:
                        await receiver
                        if not ending:
                            raise VoiceError("provider_protocol_error", "识别服务提前结束", 502)
                        break
                    if incoming not in done:
                        raise VoiceError("timeout", "等待语音结果超时", 504)
                    message = incoming.result()
                    receivers.remove(incoming)
                    if message["type"] == "websocket.disconnect":
                        return
                    audio = message.get("bytes")
                    if audio is not None:
                        if ending or not audio or len(audio) % 2 or len(audio) > 6400:
                            raise VoiceError("invalid_audio", "音频分包无效")
                        total += len(audio)
                        if (not start.continuous and total > MAX_AUDIO_BYTES) or total / 32000 > time.monotonic() - begin + 1:
                            raise VoiceError("invalid_audio", "音频超出时长或实时发送限制")
                        await upstream.send(asr_frame(audio, sequence))
                        sequence += 1
                    else:
                        control_text = message.get("text") or "{}"
                        if len(control_text) > 4096:
                            raise VoiceError("invalid_audio", "录音控制消息过大")
                        command = json.loads(control_text)
                        if not isinstance(command, dict):
                            raise VoiceError("invalid_audio", "录音控制消息无效")
                        if command.get("type") == "cancel":
                            return
                        if command.get("type") != "finish" or ending:
                            raise VoiceError("invalid_audio", "录音控制消息无效")
                        if not total:
                            raise VoiceError("no_speech", "没有可识别的语音")
                        ending = True
                        await upstream.send(asr_frame(b"", sequence, last=True))
                if not finished.is_set():
                    raise VoiceError("provider_protocol_error", "缺少最终识别结果", 502)
                if start.continuous:
                    return  # Definite utterances were already delivered individually.
                if not final_text.strip():
                    raise VoiceError("no_speech", "没有识别到语音，请重新录制")
                service.tested["asr"] = "verified"
                await socket.send_json({"type": "transcript", "capture_id": capture_id,
                                        "text": final_text.strip(), "duration_ms": total * 1000 // 32000})
    except WebSocketDisconnect:
        pass
    except (VoiceError, TimeoutError, ValidationError, ValueError, OSError, InvalidStatus, ConnectionClosed) as error:
        if isinstance(error, VoiceError):
            code, message = error.code, error.message
        elif isinstance(error, TimeoutError):
            code, message = "timeout", "语音连接或转写超时"
        elif isinstance(error, InvalidStatus):
            code, message = "provider_auth_failed", "识别连接被拒绝，请核对Key与资源"
        else:
            code, message = "provider_protocol_error", "语音识别失败，请检查配置或网络"
        if owned:
            service.tested["asr"] = "failed"
        try:
            await socket.send_json({"type": "error", "capture_id": capture_id, "code": code, "message": message})
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        for receiver in receivers:
            receiver.cancel()
        await asyncio.gather(*receivers, return_exceptions=True)
        service.captures.discard(task)
        try:
            if session_id and service._tool_tasks is not None:
                await service.close_session(session_id, start.window_id)
        finally:
            if owned:
                service.asr_lock.release()
        try:
            await socket.close()
        except RuntimeError:
            pass
