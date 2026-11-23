"""日程提醒的主动语音播报。

与对话内讲解不同：日程触发时没有前台运行中的对话，也不能要求用户正看着窗口
（提醒恰恰发生在用户不看窗口时）。所以走独立的 ``voice.announce`` 动作，
由 UI 用不检查窗口可见性的播放路径执行。

任何一步失败都只降级、不重试：语音没播出来，系统通知仍然会发。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from tlb_agent.core import host_client

# 夜间只发通知，不发声。
QUIET_START_HOUR = 22
QUIET_END_HOUR = 8
TEXT_LIMIT = 120
RECEIPT_TIMEOUT_SECONDS = 20


def in_quiet_hours(now: float | None = None) -> bool:
    hour = time.localtime(now if now is not None else time.time()).tm_hour
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


def voice_ready() -> tuple[bool, str]:
    """语音是否可用。

    每次触发都重新读，不缓存——用户可能在中途把语音关掉，缓存会让关掉的功能继续发声。
    注意 ``status()["tts"]`` 是上次自测结果，``None`` 只表示没测过，不能当失败判据，
    所以这里只认"配置是否齐备"。
    """
    try:
        from tlb_agent.voice.service import get_voice_service

        status = get_voice_service().status()
    except Exception:
        return False, "voice_unavailable"
    if not status.get("allowed"):
        return False, "voice_not_allowed"
    if not status.get("enabled"):
        return False, "voice_disabled"
    if not status.get("narration_enabled"):
        return False, "narration_disabled"
    config = status.get("config") or {}
    provider = str(config.get("tts_provider") or "").strip()
    if not provider:
        return False, "tts_not_configured"
    if provider == "doubao" and not status.get("key_loaded"):
        return False, "credential_missing"
    if status.get("busy"):
        return False, "voice_busy"
    if status.get("capturing"):
        return False, "voice_capturing"
    return True, ""


def announce_text(schedule: dict[str, Any]) -> str:
    """优先用创建时由模型生成的播报词；没有才回退「标题 + 原话」。"""
    spoken = str(schedule.get("announce_text") or "").strip()
    if spoken:
        return spoken[:TEXT_LIMIT]
    title = str(schedule.get("title") or "").strip()
    intent = str(schedule.get("intent_text") or "").strip()
    text = f"{title}。{intent}" if intent and intent != title else title
    return text[:TEXT_LIMIT]


async def announce(schedule: dict[str, Any]) -> dict[str, Any]:
    """尝试播报一次，返回 ``{"spoken": bool, "reason": str}``。不抛异常。"""
    if in_quiet_hours():
        return {"spoken": False, "reason": "quiet_hours"}
    ready, reason = voice_ready()
    if not ready:
        return {"spoken": False, "reason": reason}
    text = announce_text(schedule)
    if not text:
        return {"spoken": False, "reason": "empty_text"}
    try:
        # 延迟导入：避免 sidecar 启动时把工具链一起拉进来。
        from tlb_agent.tools.app_control import build_user_action

        action = build_user_action(
            "voice.announce",
            {"text": text, "tone": "自然", "source": f"schedule:{schedule['id']}"},
            "日程提醒播报",
        )
        receipt = await asyncio.to_thread(host_client.submit_app_action, action, timeout=3)
        deadline = time.monotonic() + RECEIPT_TIMEOUT_SECONDS
        while receipt.get("status") == "accepted" and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
            receipt = await asyncio.to_thread(host_client.get_app_action, action["id"], timeout=3)
        played = (receipt.get("result") or {}).get("playback_completed") is True
        return {
            "spoken": played,
            "reason": "" if played else str(receipt.get("code") or receipt.get("status") or "not_played"),
        }
    except Exception as exc:  # 播报失败不影响提醒本身
        return {"spoken": False, "reason": f"error:{type(exc).__name__}"}
