"""browser_act 的 upload 参数校验（不接触真实浏览器）。

上传的边界先由侧车挡住：数量、单文件字节、路径必须落到真实文件。宿主会再核
一遍——它才是真正读盘、并把路径交给页面的一方，两侧同口径。
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

from tlb_agent.core import workspace_context
from tlb_agent.tools import browser_cef


def _capture(monkeypatch: pytest.MonkeyPatch, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Replace the host bridge and record what the probe would receive."""
    seen: list[dict[str, Any]] = []
    window = state if state is not None else {"attached": True, "agent_may_operate": True}

    def fake(op: dict[str, Any]) -> dict[str, Any]:
        seen.append(op)
        return {"ok": True, "data": {"note": "已上传"}}

    monkeypatch.setattr(browser_cef.host_client, "browser_op", fake)
    monkeypatch.setattr(browser_cef.host_client, "browser_state", lambda: dict(window))
    return seen


def _call(**kwargs: Any) -> dict[str, Any]:
    return json.loads(browser_cef.browser_act.invoke(kwargs))


@pytest.fixture()
def workspace(tmp_path):
    token = workspace_context.set_run_workspace(root=tmp_path)
    try:
        yield tmp_path
    finally:
        workspace_context.reset_run_workspace(token)


def _file(root, name: str) -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return str(path)


def test_upload_sends_absolute_paths(monkeypatch, workspace):
    seen = _capture(monkeypatch)
    _file(workspace, "reports/q3.pdf")
    result = _call(action="upload", ref=5, files=["reports/q3.pdf"])
    assert result["ok"] is True
    assert seen == [
        {
            "kind": "act",
            "action": {
                "type": "upload",
                "ref": 5,
                "files": [str((workspace / "reports/q3.pdf").resolve())],
            },
        }
    ]


def test_upload_accepts_up_to_ten_files(monkeypatch, workspace):
    seen = _capture(monkeypatch)
    paths = [_file(workspace, f"f{index}.pdf") for index in range(browser_cef.MAX_UPLOAD_FILES)]
    result = _call(action="upload", ref=5, files=paths)
    assert result["ok"] is True
    assert len(seen[0]["action"]["files"]) == browser_cef.MAX_UPLOAD_FILES


def test_upload_rejects_more_than_ten_files(monkeypatch, workspace):
    _capture(monkeypatch)
    paths = [_file(workspace, f"f{index}.pdf") for index in range(browser_cef.MAX_UPLOAD_FILES + 1)]
    result = _call(action="upload", ref=5, files=paths)
    assert result["ok"] is False
    assert "最多" in result["message"]


def test_upload_rejects_oversized_file(monkeypatch, workspace):
    _capture(monkeypatch)
    big = workspace / "big.bin"
    big.write_bytes(b"")
    os.truncate(big, browser_cef.MAX_UPLOAD_FILE_BYTES + 1)
    result = _call(action="upload", ref=5, files=[str(big)])
    assert result["ok"] is False
    assert "25 MB" in result["message"]


def test_upload_rejects_missing_file_and_directory(monkeypatch, workspace):
    _capture(monkeypatch)
    missing = _call(action="upload", ref=5, files=[str(workspace / "nope.pdf")])
    assert missing["ok"] is False
    assert "找不到" in missing["message"]
    folder = _call(action="upload", ref=5, files=[str(workspace)])
    assert folder["ok"] is False


def test_upload_without_files_is_refused_before_any_op(monkeypatch, workspace):
    seen = _capture(monkeypatch)
    result = _call(action="upload", ref=5)
    assert result["ok"] is False
    assert "files" in result["message"]
    assert seen == []


def test_upload_relative_path_outside_any_workspace_is_refused(monkeypatch):
    """相对路径要么按工作区解析，要么无从解析——两种情况都不能发出空路径。

    本机配置了 vault 时它解析成 ``<vault>/relative/only.pdf``（于是报找不到文件）；
    没有配置时直接报路径不可解析。两种都是明确失败，不会把猜测交给页面。
    """
    _capture(monkeypatch)
    result = _call(action="upload", ref=5, files=["relative/only.pdf"])
    assert result["ok"] is False
    assert ("绝对路径" in result["message"]) or ("找不到" in result["message"])
