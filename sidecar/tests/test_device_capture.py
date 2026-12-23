from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from PIL import Image

import pytest

from tlb_agent.core import host_client
from tlb_agent.tools import device_capture as cap_mod
from tlb_agent.tools.device_capture import (
    MacOSCameraCapture,
    MacOSScreenCapture,
    WindowsCameraCapture,
    WindowsScreenCapture,
    LinuxCameraCapture,
    LinuxScreenCapture,
    get_camera_backend,
    get_screen_backend,
    capture_camera,
    capture_screen,
    inspect_camera,
    inspect_screen,
    set_window_visibility,
)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _vault(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    data = tmp_path / "user_home" / ".trilobite"
    data.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(data))
    return vault


def test_get_screen_backend(monkeypatch):
    monkeypatch.setattr(cap_mod.sys, "platform", "darwin")
    assert isinstance(get_screen_backend(), MacOSScreenCapture)

    monkeypatch.setattr(cap_mod.sys, "platform", "win32")
    assert isinstance(get_screen_backend(), WindowsScreenCapture)

    monkeypatch.setattr(cap_mod.sys, "platform", "linux")
    assert isinstance(get_screen_backend(), LinuxScreenCapture)


def test_set_window_visibility_host_client_success(monkeypatch):
    monkeypatch.setattr(
        host_client, "set_app_window_visibility", lambda visible: {"ok": True}
    )
    res = asyncio.run(set_window_visibility(False))
    assert res is True

    res = asyncio.run(set_window_visibility(True))
    assert res is True


def test_capture_screen_desktop_hides_window(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)

    visibility_calls = []

    async def fake_set_visibility(vis: bool):
        visibility_calls.append(vis)
        return True

    monkeypatch.setattr(cap_mod, "set_window_visibility", fake_set_visibility)

    class DummyBackend:
        async def capture(self, out: Path) -> Path:
            out.write_bytes(TINY_PNG)
            return out

    monkeypatch.setattr(cap_mod, "get_screen_backend", lambda: DummyBackend())

    res = asyncio.run(capture_screen.ainvoke({"target": "desktop"}))
    assert "屏幕截图已保存" in res
    assert ".trilobite/cache/captures" in res
    # 验证避让逻辑：先 hide (False)，截屏后再 restore (True)
    assert visibility_calls == [False, True]


def test_capture_screen_app_target_does_not_hide_window(tmp_path, monkeypatch):
    _vault(tmp_path, monkeypatch)

    visibility_calls = []

    async def fake_set_visibility(vis: bool):
        visibility_calls.append(vis)
        return True

    monkeypatch.setattr(cap_mod, "set_window_visibility", fake_set_visibility)

    class DummyBackend:
        async def capture(self, out: Path) -> Path:
            out.write_bytes(TINY_PNG)
            return out

    monkeypatch.setattr(cap_mod, "get_screen_backend", lambda: DummyBackend())

    res = asyncio.run(capture_screen.ainvoke({"target": "app"}))
    assert "屏幕截图已保存" in res
    # target="app" 时不隐藏窗口
    assert visibility_calls == []


def test_inspect_screen_combines_capture_and_vision(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    dummy_img = vault / "dummy.png"
    Image.new("RGB", (160, 100), (40, 90, 160)).save(dummy_img)

    # 模拟 capture 返回 dummy_img
    async def fake_do_capture(target="desktop"):
        return dummy_img

    monkeypatch.setattr(cap_mod, "_do_screen_capture", fake_do_capture)

    # 模拟 read_image 调用
    mock_tool = MagicMock()
    mock_tool.ainvoke = AsyncMock(
        return_value="### 图片识别结果: dummy.png\n\n屏幕上显示 VS Code 正在编辑代码。"
    )
    monkeypatch.setattr(cap_mod, "read_image", mock_tool)

    res = asyncio.run(
        inspect_screen.ainvoke({"prompt": "看下我的代码", "target": "desktop"})
    )
    assert "屏幕上显示 VS Code 正在编辑代码" in res
    mock_tool.ainvoke.assert_called_once_with({
        "path": str(dummy_img),
        "prompt": "看下我的代码",
    })


def test_capture_and_inspect_screen_sync_invocation(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    dummy_img = vault / "dummy.png"
    Image.new("RGB", (160, 100), (40, 90, 160)).save(dummy_img)

    async def fake_do_capture(target="desktop"):
        return dummy_img

    monkeypatch.setattr(cap_mod, "_do_screen_capture", fake_do_capture)

    # 验证同步 invoke 正常工作且不报错
    out_cap = capture_screen.invoke({"target": "desktop"})
    assert "屏幕截图已保存" in out_cap

    mock_tool = MagicMock()
    mock_tool.ainvoke = AsyncMock(return_value="### 图片识别结果: 同步正常")
    monkeypatch.setattr(cap_mod, "read_image", mock_tool)

    out_insp = inspect_screen.invoke({"prompt": "测试同步", "target": "desktop"})
    assert "### 图片识别结果: 同步正常" in out_insp


def test_get_camera_backend(monkeypatch):
    monkeypatch.setattr(cap_mod.sys, "platform", "darwin")
    assert isinstance(get_camera_backend(), MacOSCameraCapture)

    monkeypatch.setattr(cap_mod.sys, "platform", "win32")
    assert isinstance(get_camera_backend(), WindowsCameraCapture)

    monkeypatch.setattr(cap_mod.sys, "platform", "linux")
    assert isinstance(get_camera_backend(), LinuxCameraCapture)


def test_macos_camera_capture_ffmpeg_success(tmp_path, monkeypatch):
    out_file = tmp_path / "camera.jpg"

    monkeypatch.setattr(cap_mod.shutil, "which", lambda cmd: "/usr/local/bin/ffmpeg" if cmd == "ffmpeg" else None)

    async def fake_subprocess(*cmd, **kwargs):
        out_file.write_bytes(TINY_PNG)
        proc = MagicMock()
        proc.returncode = 0
        proc.communicate = AsyncMock(return_value=(b"", b""))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_subprocess)

    backend = MacOSCameraCapture()
    res = asyncio.run(backend.capture(out_file, device_index=0))
    assert res == out_file
    assert out_file.exists()


def test_macos_camera_capture_not_ready(tmp_path, monkeypatch):
    out_file = tmp_path / "camera.jpg"
    monkeypatch.setattr(cap_mod.shutil, "which", lambda cmd: None)
    monkeypatch.setattr(cap_mod, "_try_cv2_capture", AsyncMock(return_value=False))

    backend = MacOSCameraCapture()
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(backend.capture(out_file))
    assert "macOS 摄像头捕获工具未就绪" in str(exc_info.value)


def test_capture_camera_tool(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    dummy_img = vault / "cam.jpg"
    Image.new("RGB", (160, 100), (40, 90, 160)).save(dummy_img)

    async def fake_do_cam(device_index=0):
        return dummy_img

    monkeypatch.setattr(cap_mod, "_do_camera_capture", fake_do_cam)

    res_async = asyncio.run(capture_camera.ainvoke({"device_index": 0}))
    assert "摄像头照片已保存" in res_async
    assert "cam.jpg" in res_async

    res_sync = capture_camera.invoke({"device_index": 0})
    assert "摄像头照片已保存" in res_sync


def test_inspect_camera_tool(tmp_path, monkeypatch):
    vault = _vault(tmp_path, monkeypatch)
    dummy_img = vault / "cam.jpg"
    Image.new("RGB", (160, 100), (40, 90, 160)).save(dummy_img)

    async def fake_do_cam(device_index=0):
        return dummy_img

    monkeypatch.setattr(cap_mod, "_do_camera_capture", fake_do_cam)

    mock_tool = MagicMock()
    mock_tool.ainvoke = AsyncMock(return_value="### 图片识别结果: cam.jpg\n\n镜头前出现了一本书籍。")
    monkeypatch.setattr(cap_mod, "read_image", mock_tool)

    res = asyncio.run(inspect_camera.ainvoke({"prompt": "看下镜头前有什么", "device_index": 0}))
    assert "镜头前出现了一本书籍" in res
    mock_tool.ainvoke.assert_called_once_with({
        "path": str(dummy_img),
        "prompt": "看下镜头前有什么",
    })

    # 同步调用测试
    mock_tool.ainvoke.reset_mock()
    res_sync = inspect_camera.invoke({"prompt": "同步分析"})
    assert "镜头前出现了一本书籍" in res_sync


