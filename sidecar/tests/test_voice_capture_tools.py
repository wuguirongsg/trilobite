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

    async def fake(prompt="", target="desktop", questions=None, **kwargs):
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

    async def fake(prompt="", target="desktop", questions=None, **kwargs):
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


def test_unchanged_screen_stops_before_third_inference_despite_rephrasing(tmp_path, monkeypatch):
    from PIL import Image
    from unittest.mock import AsyncMock, MagicMock
    from tlb_agent.tools import device_capture as cap

    image = tmp_path / "screen.png"
    Image.new("RGB", (160, 100), (40, 90, 160)).save(image)
    monkeypatch.setattr(cap, "_do_screen_capture", AsyncMock(return_value=image))
    model = MagicMock(ainvoke=AsyncMock(return_value="同一个窗口"))
    monkeypatch.setattr(cap, "read_image", model)
    tools = _tools()

    async def run():
        a = await tools.capture("inspect_screen", {"prompt": "微信在哪"})
        b = await tools.capture("inspect_screen", {"prompt": "再确认输入框"})
        c = await tools.capture("inspect_screen", {"prompt": "看清楚了吗"})
        assert a["ok"] and b["ok"]
        assert "没有实质变化" in b["result"]
        assert not c["ok"] and c["error"] == "screen_no_progress"
        assert model.ainvoke.await_count == 2
        # A real screen transition permits further work, even in the same request.
        Image.new("RGB", (160, 100), (190, 130, 30)).save(image)
        assert (await tools.capture("inspect_screen", {"prompt": "新的聊天"}))["ok"]
        assert model.ainvoke.await_count == 3
    asyncio.run(run())


def test_black_and_transparent_screens_never_reach_visual_models(tmp_path, monkeypatch):
    from PIL import Image
    from unittest.mock import AsyncMock, MagicMock
    from tlb_agent.tools import device_capture as cap

    image = tmp_path / "empty.png"
    monkeypatch.setattr(cap, "_do_screen_capture", AsyncMock(return_value=image))
    model = MagicMock(ainvoke=AsyncMock())
    judge = AsyncMock()
    monkeypatch.setattr(cap, "read_image", model)
    monkeypatch.setattr(cap, "judge_image_file", judge)
    tools = _tools()

    async def run():
        for index, color in enumerate([(0, 0, 0, 255), (200, 200, 200, 0), (0, 0, 0, 255)]):
            Image.new("RGBA", (160, 100), color).save(image)
            result = await tools.capture("inspect_screen", {"questions": [{"key": "visible", "type": "noul", "question": "窗口可见吗"}]})
            assert result["error"] == ("screen_no_progress" if index == 2 else "screen_capture_empty")
        model.ainvoke.assert_not_awaited()
        judge.assert_not_awaited()
    asyncio.run(run())


def test_screen_progress_ignores_tiny_noise_but_preserves_gradual_changes():
    import pytest
    from tlb_agent.tools.device_capture import ScreenObservationGuard, ScreenObservationError
    guard = ScreenObservationGuard()
    anchor = bytes([40, 90, 160] * 16000)
    assert guard.observe("desktop", anchor) == 1
    noise = bytes([180, 90, 160] * 10) + anchor[30:]
    assert guard.observe("desktop", noise) == 2
    with pytest.raises(ScreenObservationError, match="连续三次"):
        guard.observe("desktop", anchor)
    changed = bytes([180, 90, 160] * 20) + anchor[60:]
    assert guard.observe("desktop", changed) == 1
    assert guard.observe("app", changed) == 1  # independent targets
