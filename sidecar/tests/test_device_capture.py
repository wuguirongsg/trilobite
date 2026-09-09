from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from inknote_agent.core import host_client
from inknote_agent.tools import device_capture as cap_mod
from inknote_agent.tools.device_capture import (
    MacOSScreenCapture,
    WindowsScreenCapture,
    LinuxScreenCapture,
    get_screen_backend,
    capture_screen,
    inspect_screen,
    set_window_visibility,
)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _vault(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(vault))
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
    dummy_img.write_bytes(TINY_PNG)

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
    dummy_img.write_bytes(TINY_PNG)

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

