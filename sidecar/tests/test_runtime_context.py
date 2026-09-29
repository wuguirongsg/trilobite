import platform
import sys

import pytest

from tlb_agent.core import runtime_context as runtime


def test_context_matches_actual_python_os_and_budget():
    block = runtime.runtime_context_block()
    assert sys.executable in block and platform.system() in block
    assert "timeout_seconds=1–600" in block
    assert "不代表浏览器二进制" in block


def test_missing_dependencies_are_not_reported_as_capabilities(monkeypatch):
    monkeypatch.setattr(runtime.shutil, "which", lambda _: None)
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda _: None)
    block = runtime.runtime_context_block()
    assert "curl=unavailable" in block and "PIL=unavailable" in block
    assert "Windows 默认 cmd.exe" in block if sys.platform == "win32" else "默认 /bin/sh" in block


def test_native_browser_user_agent_matches_platform():
    pytest.importorskip("playwright")
    from tlb_agent.tools.browser import _run_playwright
    output = _run_playwright([{"type": "evaluate", "script": "navigator.userAgent"}], "data:text/html,offline")
    expected = "Windows" if sys.platform == "win32" else "Macintosh" if sys.platform == "darwin" else "Linux"
    assert expected in output
