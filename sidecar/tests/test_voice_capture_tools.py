"""语音侧屏幕/摄像头四件套（REQ-208）。

重点不是"能不能截图"，而是失败不能被伪装成成功：没有屏幕录制权限、没配视觉模型
时，模型必须看到明确的失败，否则它会把"截了个空"当成"屏幕上什么都没有"。
"""

import asyncio

from tlb_agent.voice.read_tools import VoiceReadTools


def _tools():
    return VoiceReadTools.__new__(VoiceReadTools)


def test_capture_screen_reports_saved_path(monkeypatch):
    from tlb_agent.tools import device_capture

    async def fake(target="desktop"):
        return f"屏幕截图已保存: /tmp/captures/{target}.png"

    monkeypatch.setattr(device_capture, "_async_capture_screen", fake)
    result = asyncio.run(_tools().capture("capture_screen", {"target": "desktop"}))
    assert result["ok"] is True
    assert "captures" in result["result"]


def test_capture_failure_is_not_reported_as_success(monkeypatch):
    from tlb_agent.tools import device_capture

    async def fake(target="desktop"):
        return "屏幕截图失败: 没有屏幕录制权限"

    monkeypatch.setattr(device_capture, "_async_capture_screen", fake)
    result = asyncio.run(_tools().capture("capture_screen", {"target": "desktop"}))
    assert result["ok"] is False
    assert result["error"] == "capture_failed"
    assert "权限" in result["message"]


def test_inspect_screen_returns_vision_text(monkeypatch):
    from tlb_agent.tools import device_capture

    async def fake(prompt="", target="desktop", questions=None):
        return "### 图片识别结果: screen.png\n\n终端里有一行报错"

    monkeypatch.setattr(device_capture, "_async_inspect_screen", fake)
    result = asyncio.run(
        _tools().capture("inspect_screen", {"prompt": "读报错", "target": "app"})
    )
    assert result["ok"] is True
    assert "报错" in result["result"]


def test_inspect_screen_passes_questions_through(monkeypatch):
    from tlb_agent.tools import device_capture

    seen = {}

    async def fake(prompt="", target="desktop", questions=None):
        seen["questions"] = questions
        return "判定: has_error = 是 0.92"

    monkeypatch.setattr(device_capture, "_async_inspect_screen", fake)
    qs = [{"key": "has_error", "type": "noul", "question": "有报错吗"}]
    result = asyncio.run(
        _tools().capture("inspect_screen", {"target": "app", "questions": qs})
    )
    assert result["ok"] is True
    assert seen["questions"] == qs


def test_inspect_camera_without_vision_credentials_is_an_error(monkeypatch):
    from tlb_agent.tools import device_capture

    async def fake(prompt="", device_index=0, questions=None):
        return "错误: 未配置视觉模型"

    monkeypatch.setattr(device_capture, "_async_inspect_camera", fake)
    result = asyncio.run(
        _tools().capture("inspect_camera", {"prompt": "", "device_index": 0})
    )
    assert result["ok"] is False
    assert result["error"] == "capture_failed"


def test_capture_camera_uses_requested_device(monkeypatch):
    from tlb_agent.tools import device_capture

    seen = {}

    async def fake(device_index=0):
        seen["index"] = device_index
        return "摄像头照片已保存: /tmp/captures/cam.png"

    monkeypatch.setattr(device_capture, "_async_capture_camera", fake)
    result = asyncio.run(_tools().capture("capture_camera", {"device_index": 2}))
    assert result["ok"] is True
    assert seen["index"] == 2
