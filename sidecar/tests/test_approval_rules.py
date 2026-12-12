"""审批触发规则：关键命令才拦，纯读与项目内常规读写不打扰。

这些断言就是「会不会打断用户」的契约。任何人要放宽某条规则，都必须在这里
先改断言并说明理由，避免保护边界被静默收窄。
"""

from __future__ import annotations

from tlb_agent.core import approval_rules, workspace_context


def _needs(tool: str, **args) -> bool | None:
    return approval_rules.assess(tool, args)[0]


def test_shell_readonly_is_free() -> None:
    assert _needs("shell_exec", command="cat README.md") is False
    assert _needs("shell_exec", command="git status") is False
    assert _needs("shell_exec", command="rg TODO src/") is False


def test_shell_project_internal_write_is_free() -> None:
    assert _needs("shell_exec", command="git add -A") is False
    assert _needs("shell_exec", command="git commit -m 'x'") is False
    assert _needs("shell_exec", command="mkdir -p build") is False
    assert _needs("shell_exec", command="npm run build") is False


def test_shell_critical_actions_need_approval() -> None:
    assert _needs("shell_exec", command="rm -rf build") is True
    assert _needs("shell_exec", command="sudo rm -rf /") is True
    assert _needs("shell_exec", command="chmod 777 script.sh") is True
    assert _needs("shell_exec", command="pip install requests") is True
    assert _needs("shell_exec", command="git push origin main") is True
    assert _needs("shell_exec", command="curl -X POST https://example.com") is True


def test_shell_write_outside_project_needs_approval() -> None:
    assert _needs("shell_exec", command="cp a.txt ~/Documents/") is True
    assert _needs("shell_exec", command="echo x > /etc/hosts") is True


def test_python_readonly_is_free() -> None:
    assert _needs("python_repl", code="print(sum(range(10)))") is False
    assert _needs("python_repl", code="data = open('a.txt').read()") is False


def test_python_critical_actions_need_approval() -> None:
    assert _needs("python_repl", code="import subprocess; subprocess.run(['ls'])") is True
    assert _needs("python_repl", code="import requests; requests.get('https://x')") is True
    assert _needs("python_repl", code="import os; os.remove('a')") is True
    assert _needs("python_repl", code="open('/tmp/a', 'w').write('x')") is True


def test_curl_get_is_free_but_upload_needs_approval() -> None:
    assert _needs("curl_fetch", url="https://x", extra_args="") is False
    assert _needs("curl_fetch", url="https://x", extra_args="-X POST -d a=1") is True
    assert _needs("curl_fetch", url="https://x", extra_args="-F file=@a") is True
    assert _needs("curl_fetch", url="https://x", extra_args="-o out.bin") is True


def test_browser_readonly_is_free() -> None:
    assert _needs("browser_act", action="read") is False
    assert _needs("browser_act", action="click") is True
    assert _needs("browser_act", action="eval") is True


def test_browser_upload_inside_workspace_is_free(tmp_path) -> None:
    token = workspace_context.set_run_workspace(root=tmp_path)
    try:
        inside = str(tmp_path / "report.pdf")
        assert _needs("browser_act", action="upload", ref=3, files=[inside]) is False
        # 写法不同不该换个结论：相对路径就是工作区内的路径。
        assert _needs("browser_act", action="upload", ref=3, files=["reports/a.pdf"]) is False
        assert _needs("browser_act", action="upload", ref=3, files=[inside, "reports/b.pdf"]) is False
    finally:
        workspace_context.reset_run_workspace(token)


def test_browser_upload_outside_workspace_needs_approval(tmp_path) -> None:
    root = tmp_path / "ws"
    token = workspace_context.set_run_workspace(root=root)
    try:
        outside = str(tmp_path / "elsewhere.pdf")
        assert _needs("browser_act", action="upload", ref=3, files=[outside]) is True
        needs, reason = approval_rules.assess("browser_act", {"action": "upload", "files": [outside]})
        assert needs is True
        assert "工作区外" in reason
        # 混着一个工作区外文件就整次都要确认，不能只看第一个。
        assert _needs(
            "browser_act", action="upload", ref=3, files=[str(root / "a.pdf"), outside]
        ) is True
        # 参数不完整时宁可拦，也不猜。
        assert _needs("browser_act", action="upload", ref=3) is True
    finally:
        workspace_context.reset_run_workspace(token)


def test_playwright_readonly_is_free() -> None:
    assert _needs("playwright_interact", actions=[{"type": "get_content"}]) is False
    assert (
        _needs("playwright_interact", actions=[{"type": "click", "selector": "a"}]) is True
    )


def test_privacy_tools_always_need_approval() -> None:
    assert _needs("wget_download", url="https://x") is True
    assert _needs("capture_screen") is True
    assert _needs("inspect_camera") is True


def test_uncovered_tool_returns_none() -> None:
    # 未覆盖的工具交给调用方按原名单兜底，规则模块不擅自放行。
    assert _needs("write_file", path="a.md") is None
