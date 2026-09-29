import asyncio
from unittest.mock import AsyncMock

import pytest

from tlb_agent.tools import device_capture as cap


def test_dshow_uses_enumerated_video_name(tmp_path, monkeypatch):
    output = tmp_path / "camera.jpg"
    monkeypatch.setattr(cap, "_try_cv2_capture", AsyncMock(return_value=False))
    monkeypatch.setattr(cap.shutil, "which", lambda _: "C:/ffmpeg.exe")
    calls = []

    async def run(argv, timeout=12):
        calls.append(argv)
        if "-list_devices" in argv:
            return 1, '[dshow] "麦克风" (audio)\n[dshow] "USB 中文 Camera" (video)\n'
        output.write_bytes(b"simulated")
        return 0, ""

    monkeypatch.setattr(cap, "_dshow_command", run)
    asyncio.run(cap.WindowsCameraCapture().capture(output))
    assert "video=USB 中文 Camera" in calls[1] and "video=0" not in calls[1]


def test_desktop_reports_unavailable_window_hiding(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cap, "set_window_visibility", AsyncMock(return_value=False))
    out = asyncio.run(cap.capture_screen.ainvoke({"target": "desktop"}))
    assert "窗口避让不可用" in out and "已保存" not in out


def test_cancel_during_compositor_delay_restores_window(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    visibility = AsyncMock(return_value=True)
    monkeypatch.setattr(cap, "set_window_visibility", visibility)

    async def run():
        task = asyncio.create_task(cap._do_screen_capture())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert [call.args for call in visibility.call_args_list] == [(False,), (True,)]


def test_no_video_device_and_out_of_range_are_diagnostic(tmp_path, monkeypatch):
    monkeypatch.setattr(cap, "_dshow_command", AsyncMock(return_value=(1, "no devices")))
    with pytest.raises(RuntimeError, match="未枚举"):
        asyncio.run(cap._dshow_video_devices("ffmpeg"))
    monkeypatch.setattr(cap, "_try_cv2_capture", AsyncMock(return_value=False))
    monkeypatch.setattr(cap.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(cap, "_dshow_video_devices", AsyncMock(return_value=["Camera"]))
    with pytest.raises(RuntimeError, match="超出范围"):
        asyncio.run(cap.WindowsCameraCapture().capture(tmp_path / "camera.jpg", device_index=2))
