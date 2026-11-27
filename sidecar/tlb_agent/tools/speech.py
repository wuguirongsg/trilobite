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


UTTERANCE_TEXT_LIMIT = 2000


class SpeakArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=UTTERANCE_TEXT_LIMIT, pattern=r"\S", description="本次口语讲解，最多2000字；整段交给播放器按句预取并等待实际播放结束，不需要自己拆段。不包含代码、Markdown或长URL。")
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
        # 整段一次交给播放器：播放端按句切分并预取下一句，句与句之间不再有
        # 「等一次 HTTP 往返 + 重新合成首包」的停顿。原先在进程内 120 字处切段，
        # 每段都要重付一次首包延迟，长文朗读听起来就是一段一卡。
        utterance_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        identity = str(uuid.uuid5(uuid.NAMESPACE_URL, f"speech:{req.run_id}:{segment_id}:{tone}:{utterance_hash}"))
        action = build_user_action("voice.speak_text", {"text": text, "tone": tone}, "user requested spoken guidance")
        action.update(id=identity, idempotencyKey=f"speech:{req.run_id}:{segment_id}", sessionId=req.session_id, runId=req.run_id)

        def result(receipt=None, *, unknown=False):
            receipt = receipt or {}
            played = (receipt.get("status") == "completed"
                and (receipt.get("result") or {}).get("playback_completed") is True)
            return json.dumps({"ok": played, "action_id": identity, "segment_id": segment_id,
                "status": "unknown" if unknown else receipt.get("status", "unknown"),
                "playback_completed": played, "receipt": receipt,
                "completed_parts": 1 if played else 0, "total_parts": 1,
                "do_not_resubmit": unknown or receipt.get("status") == "accepted",
                "note": "仅playback_completed=true表示播放器确认结束；中断/失败/未知先停下来核对，不重播或翻到下一页。"}, ensure_ascii=False)

        try:
            receipt = await asyncio.to_thread(host_client.submit_app_action, action, timeout=2)
        except Exception:
            # A lost POST response is not permission to speak a second time.
            try:
                receipt = await asyncio.to_thread(host_client.get_app_action, identity, timeout=2)
            except Exception:
                return result(unknown=True)
        # 等待上限随文本增长：2000 字约 8 分钟，固定 125 秒会把正常朗读判成超时。
        deadline = time.monotonic() + min(900, max(125, len(text) / 3 + 60))
        while receipt.get("status") == "accepted" and time.monotonic() < deadline:
            current()
            await asyncio.sleep(.15)
            try:
                receipt = await asyncio.to_thread(host_client.get_app_action, identity, timeout=2)
            except Exception:
                return result(unknown=True)
        return result(receipt)

    return [StructuredTool.from_function(name="speak_text", args_schema=SpeakArgs, coroutine=speak_text,
        description="用户要求演讲、朗读、语音讲解或边操作边讲时，用此工具实际发声，无需用户指定工具名。每次最多2000字，整段交给播放器按句预取、连续播放，并等待实际播放结束（听感上不会一段一卡）。完整演示请求可自主逐页进行，不每页追问：先打开页面，依据返回结果核对当前页，再调用speak_text，playback_completed=true才继续下一页。每次使用稳定segment_id；失败/被打断/unknown先停止核对，不盲目重播。普通文字问答、仅制作讲稿或仅操作演示不自动发声。")]
