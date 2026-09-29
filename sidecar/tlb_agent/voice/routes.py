from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import ValidationError
from websockets.exceptions import InvalidStatus, ConnectionClosed

from .models import (MAX_AUDIO_BYTES, CaptureStart, ControlRequest, NarrationRequest,
                     TtsRequest, VoiceError, VoiceRequest)
from .providers import DoubaoAsr, asr_frame, parse_asr_frame
from .service import get_voice_service

router = APIRouter(prefix="/voice")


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


@router.get("/status", dependencies=[Depends(require_token)])
async def status():
    return get_voice_service().status()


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


async def run_job(request_id: str, request: Request, factory):
    service = get_voice_service()
    if service.jobs or service.captures:
        raise VoiceError("busy", "正在录音或生成语音，请先停止", 409)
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
        audio = await run_job(req.request_id, request, lambda: get_voice_service().tts(req.text, tone=req.tone))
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


@router.websocket("/asr")
async def asr(socket: WebSocket):
    await socket.accept()
    service = get_voice_service()
    capture_id = ""
    owned = False
    receivers = []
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
        if service.asr_lock.locked() or service.jobs:
            raise VoiceError("busy", "另一窗口正在使用语音", 409)
        await service.asr_lock.acquire()
        owned = True
        service.captures.add(task)
        provider = DoubaoAsr(service.settings.tlb_voice_doubao_api_key, service.config.doubao.asr_resource_id)
        async with provider.connection() as upstream:
            await provider.initialize(upstream)
            await socket.send_json({"type": "ready", "capture_id": capture_id})
            final_text = ""
            finished = asyncio.Event()

            async def receive_results():
                nonlocal final_text
                async for data in upstream:
                    if not isinstance(data, bytes):
                        raise VoiceError("provider_protocol_error", "识别响应异常", 502)
                    payload, last = parse_asr_frame(data)
                    result = payload.get("result") or payload.get("payload_msg", {}).get("result") or {}
                    if isinstance(result, dict) and "text" in result:
                        final_text = str(result["text"])
                    if last:
                        finished.set()
                        return
                raise VoiceError("provider_protocol_error", "识别连接未完整结束", 502)

            receiver = asyncio.create_task(receive_results())
            receivers.append(receiver)
            sequence, total, ending = 2, 0, False
            begin = time.monotonic()
            async with asyncio.timeout(50):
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
                        if total > MAX_AUDIO_BYTES or total / 32000 > time.monotonic() - begin + 1:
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
        if owned:
            service.asr_lock.release()
        try:
            await socket.close()
        except RuntimeError:
            pass
