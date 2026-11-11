"""Explicit main-agent speech over the existing Host action/receipt bridge."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from typing import Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from tlb_agent.core import host_client
from tlb_agent.core.chat_run_supervisor import get_chat_supervisor
from tlb_agent.tools.app_control import build_user_action


PLAYBACK_TEXT_LIMIT = 120
UTTERANCE_TEXT_LIMIT = 2000


def _split_speech(text: str) -> list[str]:
    """Prefer sentence/word boundaries; preserve Unicode text without truncation."""
    parts = []
    while len(text) > PLAYBACK_TEXT_LIMIT:
        window = text[:PLAYBACK_TEXT_LIMIT]
        end = next((i + 1 for i in range(len(window) - 1, -1, -1)
                    if window[i] in "。！？!?；;\n"), 0)
        if not end:
            end = next((i + 1 for i in range(len(window) - 1, -1, -1)
                        if window[i] in "，,、：:. \t"), 0)
        # Avoid tiny fragments when an early punctuation is followed by a long word.
        if end < PLAYBACK_TEXT_LIMIT // 2:
            end = PLAYBACK_TEXT_LIMIT
        if text[:end].strip():
            parts.append(text[:end])
        text = text[end:]
    if text.strip():
        parts.append(text)
    return parts


class SpeakArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=UTTERANCE_TEXT_LIMIT, pattern=r"\S", description="本次口语讲解，最多2000字；工具自动分段并等待逐段播放结束。不包含代码、Markdown或长URL。")
    segment_id: str = Field(min_length=1, max_length=80, description="本轮内本段的稳定ID，如workspace-intro；重试复用，相同ID不能换内容。")
    tone: Literal["自然", "疑问", "惊喜", "轻松", "认真"] = "自然"


def build_speech_tools(req) -> list:
    # This is a main-window output capability, never a B/A background speaker.
    if req.origin != "user" or not req.run_id or not req.session_id or req.session_id.startswith("companion:"):
        return []

    def current():
        run = get_chat_supervisor().get_run(req.run_id)
        if not run or run.conversation_id != req.session_id:
            raise ValueError("语音工具需要活动的主Agent界面运行，当前未提交播放")
        if run.cancel_requested or run.status != "running":
            raise asyncio.CancelledError

    async def speak_text(text: str, segment_id: str, tone: str = "自然") -> str:
        current()
        parts = _split_speech(text)
        utterance_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        # The segment key remains stable, while the lookup ID commits to content.
        # If a changed request loses its rejection response, it must not retrieve
        # the old content's completed receipt and accidentally continue speaking.
        root_id = uuid.uuid5(uuid.NAMESPACE_URL, f"speech:{req.run_id}:{segment_id}:{tone}:{utterance_hash}")
        completed_parts = 0
        identity = str(root_id)

        def result(receipt=None, *, unknown=False):
            receipt = receipt or {}
            played = completed_parts == len(parts)
            return json.dumps({"ok": played, "action_id": identity, "segment_id": segment_id,
                "status": "unknown" if unknown else receipt.get("status", "unknown"),
                "playback_completed": played, "receipt": receipt,
                "completed_parts": completed_parts, "total_parts": len(parts),
                "do_not_resubmit": unknown or receipt.get("status") == "accepted",
                "note": "仅playback_completed=true表示播放器确认结束；中断/失败/未知先停下来核对，不重播或翻到下一页。"}, ensure_ascii=False)

        for index, part in enumerate(parts):
            current()
            identity = str(root_id if index == 0 else uuid.uuid5(root_id, f"part:{index}"))
            args = {"text": part, "tone": tone}
            if len(parts) > 1:
                # Commit the entire text on every part: changing a later sentence
                # with the same segment ID must be rejected before any new speech.
                args["utteranceHash"] = utterance_hash
            action = build_user_action("voice.speak_text", args, "user requested spoken guidance")
            key = f"speech:{req.run_id}:{segment_id}" if index == 0 else f"speech-part:{root_id}:{index}"
            action.update(id=identity, idempotencyKey=key, sessionId=req.session_id, runId=req.run_id)
            try:
                receipt = await asyncio.to_thread(host_client.submit_app_action, action, timeout=2)
            except Exception:
                # A lost POST response is not permission to speak a second time.
                try:
                    receipt = await asyncio.to_thread(host_client.get_app_action, identity, timeout=2)
                except Exception:
                    return result(unknown=True)
            deadline = time.monotonic() + 125
            while receipt.get("status") == "accepted" and time.monotonic() < deadline:
                current()
                await asyncio.sleep(.15)
                try:
                    receipt = await asyncio.to_thread(host_client.get_app_action, identity, timeout=2)
                except Exception:
                    return result(unknown=True)
            if (receipt.get("status") != "completed"
                    or (receipt.get("result") or {}).get("playback_completed") is not True):
                return result(receipt)
            completed_parts += 1
        return result(receipt)

    return [StructuredTool.from_function(name="speak_text", args_schema=SpeakArgs, coroutine=speak_text,
        description="用户要求演讲、朗读、语音讲解或边操作边讲时，用此工具实际发声，无需用户指定工具名。每次最多2000字，自动按最多120字分段并等待全部实际播放结束。完整演示请求可自主逐页进行，不每页追问：先打开页面，依据返回结果核对当前页，再调用speak_text，playback_completed=true才继续下一页。每次使用稳定segment_id；失败/被打断/unknown先停止核对，不盲目重播。普通文字问答、仅制作讲稿或仅操作演示不自动发声。")]
