import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice import read_tools
from tlb_agent.voice.query_worker import file_query


def setup(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("project", (str(root),)))
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(root / "data")))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session", turn_revision=1,
                          messages=[{"role": "user", "content": "看看文件"}])
    return root, service, read_tools.VoiceReadTools(req, service)


async def completed(tools, name, args, call_id="call"):
    result = await tools.invoke(name, args, call_id)
    if result.get("status") in {"queued", "running"}:
        job = tools.manager._job(tools.current(), result["tool_task_id"])
        await asyncio.wait([job.worker])
        result = tools.manager.snapshot(tools.req.session_id, tools.req.window_id, job.task_id)
    return result


def test_real_file_workers_page_read_hash_and_search_names_or_contents(tmp_path, monkeypatch):
    async def exercise():
        root, service, tools = setup(tmp_path, monkeypatch)
        (root / "README.md").write_text("第一行\n目标是实时语音\n第三行\n", encoding="utf-8")
        (root / "hello.py").write_text("# 实时语音\n", encoding="utf-8")
        (root / "ignored.txt").write_text("实时语音\n", encoding="utf-8")
        (root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        (root / ".env").write_text("DO_NOT_READ=实时语音\n", encoding="utf-8")
        listing = await completed(tools, "list_dir", {"limit": 1}, "list")
        data = json.loads(listing["result"])["data"]
        assert len(data["entries"]) == 1 and data["next_offset"] == 1
        read = await completed(tools, "read_file", {"path": "README.md", "offset": 2, "limit": 1}, "read")
        data = json.loads(read["result"])["data"]
        assert data["content"] == "目标是实时语音" and len(data["content_hash"]) == 64 and data["next_line"] == 3
        search = await completed(tools, "search_files", {"query": "实时语音", "glob": "*.py"}, "search")
        data = json.loads(search["result"])["data"]
        assert data["matches"] == [{"path": "hello.py", "line": 1, "text": "# 实时语音"}]
        names = await completed(tools, "search_files", {"query": "readme", "mode": "name"}, "names")
        assert json.loads(names["result"])["data"]["matches"] == [{"path": "README.md"}]
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("name,args,error", [
    ("list_dir", {"path": "missing"}, "path_not_found"),
    ("read_file", {"path": "missing.txt"}, "path_not_found"),
    ("list_dir", {"path": "regular.txt"}, "not_a_directory"),
])
def test_real_worker_reports_filesystem_errors_without_generic_failure(tmp_path, monkeypatch, name, args, error):
    async def run():
        root, service, tools = setup(tmp_path, monkeypatch)
        (root / "regular.txt").write_text("text")
        try:
            result = await completed(tools, name, args)
            payload = json.loads(result["result"])
            assert payload["ok"] is False and payload["error"] == error
            assert result["project_id"] == "project"
            assert str(root) not in payload["error"]
        finally:
            await service.shutdown()
    asyncio.run(run())


@pytest.mark.parametrize("path", ["../outside.txt", ".env", ".aws/credentials", ".git/config", "escape.txt"])
def test_worker_rejects_escape_secret_and_symlink_paths(tmp_path, path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("PRIVATE")
    (root / "escape.txt").symlink_to(outside)
    with pytest.raises((ValueError, OSError)):
        file_query("read_file", {"path": path, "offset": 1, "limit": 10, "encoding": "auto"}, root)


def test_special_and_hardlinked_files_are_rejected_without_blocking(tmp_path):
    root = tmp_path.resolve()
    (root / "file").write_text("private")
    os.link(root / "file", root / "linked")
    with pytest.raises(ValueError):
        file_query("read_file", {"path": "linked", "offset": 1, "limit": 10, "encoding": "auto"}, root)
    if os.name == "posix":
        os.mkfifo(root / "fifo")
        with pytest.raises(ValueError):
            file_query("read_file", {"path": "fifo", "offset": 1, "limit": 10, "encoding": "auto"}, root)


def test_long_lines_expose_a_continuation_cursor_instead_of_silently_losing_text(tmp_path):
    body = "中文长行" * 1500
    (tmp_path / "long.txt").write_text(body, encoding="utf-8")
    args = {"path": "long.txt", "offset": 1, "limit": 1, "encoding": "auto"}
    found = ""
    while True:
        result = file_query("read_file", args, tmp_path.resolve())
        found += result["content"]
        if not result["next_line"]:
            break
        args.update(offset=result["next_line"], char_offset=result["next_char_offset"])
    assert found == body


def test_voice_keeps_only_the_existing_shell_tools():
    names = {schema["function"]["name"] for schema in read_tools.tool_schemas()}
    assert "readonly_shell" not in names
    assert {"shell_exec", "shell_exec_global"} <= names
    assert "readonly_shell" not in read_tools.ARGUMENTS


def test_clock_and_web_queries_use_typed_arguments_and_minimal_worker_credentials(tmp_path, monkeypatch):
    async def exercise():
        _, service, tools = setup(tmp_path, monkeypatch)
        result = await completed(tools, "current_time", {}, "clock")
        assert "+08:00" in result["result"]
        calls = []
        async def worker(name, args, root, settings):
            calls.append((name, args))
            return json.dumps({"ok": True, "data": {"results": [{"title": "source", "url": "https://example.invalid"}]}})
        monkeypatch.setattr(read_tools, "run_worker", worker)
        result = await completed(tools, "web_search", {"query": "语音", "max_results": 3}, "web")
        assert calls == [("web_search", {"query": "语音", "max_results": 3})] and "example.invalid" in result["result"]
        assert (await tools.invoke("read_file", {"path": "x", "limit": "200"}, "invalid"))["error"] == "invalid_tool_or_arguments"
        await service.shutdown()
    asyncio.run(exercise())
    monkeypatch.setenv("TLB_HOST_TOKEN", "private-host")
    monkeypatch.setenv("TLB_API_KEY", "private-model")
    settings = AgentSettings(tlb_tavily_api_key="web-only")
    assert "TLB_HOST_TOKEN" not in read_tools.worker_environment(settings, "web_search")
    assert "TLB_API_KEY" not in read_tools.worker_environment(settings, "web_search")
    assert read_tools.worker_environment(settings, "web_search")["TLB_TAVILY_API_KEY"] == "web-only"
    assert "TLB_TAVILY_API_KEY" not in read_tools.worker_environment(settings, "read_file")


def test_project_changes_invalidate_cached_files_but_keep_global_queries(tmp_path, monkeypatch):
    async def exercise():
        root, service, tools = setup(tmp_path, monkeypatch)
        (root / "file.txt").write_text("project-one")
        clock = await completed(tools, "current_time", {}, "clock")
        file = await completed(tools, "read_file", {"path": "file.txt"}, "file")
        assert "project-one" in file["result"]
        other = root / "other"
        other.mkdir()
        monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("project-two", (str(other),)))
        await tools.file_scope()
        receipts = await tools.receipts()
        assert all("project-one" not in str(r) for r in receipts)
        assert any(r["tool_task_id"] == clock["tool_task_id"] for r in receipts)
        await service.shutdown()
    asyncio.run(exercise())


def test_unavailable_scope_never_falls_back_to_cwd_and_time_still_works(tmp_path, monkeypatch):
    async def exercise():
        _, service, tools = setup(tmp_path, monkeypatch)
        def unavailable():
            raise RuntimeError("host unavailable")
        monkeypatch.setattr(read_tools, "resolve_scope", unavailable)
        with pytest.raises(Exception, match="范围不可用"):
            await tools.invoke("list_dir", {}, "file")
        assert (await completed(tools, "current_time", {}, "clock"))["status"] == "succeeded"
        await service.shutdown()
    asyncio.run(exercise())


def test_cancel_does_not_require_host_scope_or_return_cached_file_bytes(tmp_path, monkeypatch):
    async def exercise():
        _, service, tools = setup(tmp_path, monkeypatch)
        async def operation():
            return "CACHED_PRIVATE_FILE"
        manager = service.tool_tasks
        task_id = manager.submit("session", "companion-control", "turn", 1, "file", tools.current().scope,
                                 operation, tool_name="read_file")
        await manager.wait("session", "companion-control", task_id)
        def unavailable():
            raise AssertionError("cancel must not query Host")
        monkeypatch.setattr(read_tools, "resolve_scope", unavailable)
        result = await tools.invoke("cancel_query", {"tool_task_id": task_id}, "cancel")
        assert result["status"] == "succeeded" and "CACHED_PRIVATE_FILE" not in str(result)
        await service.shutdown()
    asyncio.run(exercise())


def test_scope_comes_from_validated_host_snapshot_not_model_path_or_process_cwd(tmp_path, monkeypatch):
    from tlb_agent.core import host_client, trusted_roots
    seen = []
    def config(*, timeout):
        seen.append(timeout)
        return {"environment": {"projectId": "registered", "workspacePath": str(tmp_path)}}
    monkeypatch.setattr(host_client, "get_app_config", config)
    monkeypatch.setattr(trusted_roots, "active_roots", lambda: [])
    assert read_tools.resolve_scope() == ("registered", (str(tmp_path.resolve()),))
    assert seen == [2]
    monkeypatch.setattr(host_client, "get_app_config", lambda **_: {"environment": {"projectId": "p", "workspacePath": "relative/path"}})
    with pytest.raises(ValueError, match="workspace_unavailable"):
        read_tools.resolve_scope()


def test_scope_revoked_while_reading_hides_result_before_exposing_it(tmp_path, monkeypatch):
    async def exercise():
        root, service, tools = setup(tmp_path, monkeypatch)
        (root / "private.txt").write_text("OLD_PROJECT_PRIVATE")
        real_worker = read_tools.run_worker
        async def worker(*args):
            result = await real_worker(*args)
            monkeypatch.setattr(read_tools, "resolve_scope", lambda: ("other", (str(root / "other"),)))
            return result
        monkeypatch.setattr(read_tools, "run_worker", worker)
        result = await completed(tools, "read_file", {"path": "private.txt"})
        assert result["status"] == "failed" and result["result"] is None
        assert "OLD_PROJECT_PRIVATE" not in str(result)
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize("name,args", [("web_search", {"query": "fixture"}),
                                      ("fetch_webpage", {"url": "https://example.com"}),
                                      ("playwright_browse", {"url": "https://example.com"}),
                                      ("fetch_json", {"url": "https://example.com/data"})])
def test_cancel_reaps_worker_and_its_child_instead_of_cancelling_only_waiter(tmp_path, monkeypatch, name, args):
    if os.name != "posix":
        pytest.skip("POSIX process group test")
    async def exercise():
        root, service, tools = setup(tmp_path, monkeypatch)
        real_create = asyncio.create_subprocess_exec
        procs = []
        marker = root / "orphan-output"
        ready = root / "worker-ready"
        child = f"import time,pathlib;time.sleep(1);pathlib.Path({str(marker)!r}).write_text('orphan')"
        program = (f"import subprocess,sys,time,pathlib;subprocess.Popen([sys.executable,'-c',{child!r}]);"
                   f"pathlib.Path({str(ready)!r}).write_text('ready');time.sleep(60)")
        async def create(*_args, **kwargs):
            proc = await real_create(sys.executable, "-c", program, **kwargs)
            procs.append(proc)
            return proc
        monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
        result = await tools.invoke(name, args, "slow")
        async with asyncio.timeout(2):
            while not ready.exists():
                await asyncio.sleep(.01)
        await service.tool_tasks.cancel("session", "companion-control", result["tool_task_id"])
        assert procs[0].returncode is not None
        await asyncio.sleep(1.1)
        assert not marker.exists()
        await service.shutdown()
    asyncio.run(exercise())



@pytest.mark.skipif(sys.platform != "win32", reason="目录联接是 Windows 专有概念")
def test_junction_directory_cannot_redirect_reads_outside_the_root(tmp_path):
    """根目录内的目录联接指向外面时，读取、枚举与搜索都必须拒绝。

    Windows 用重解析点同时表达符号链接和目录联接，后者比符号链接更宽松（不需要
    额外权限即可创建），POSIX 的 O_NOFOLLOW 语义覆盖不到它，所以单独验一次。
    """
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("PRIVATE", encoding="utf-8")
    link = root / "bridge"
    created = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                             capture_output=True, text=True)
    if created.returncode != 0:
        pytest.skip(f"无法创建目录联接：{(created.stderr or created.stdout).strip()}")
    scope = root.resolve()
    with pytest.raises(ValueError):
        file_query("read_file", {"path": "bridge/secret.txt", "offset": 1, "limit": 10, "encoding": "auto"}, scope)
    with pytest.raises(ValueError):
        file_query("list_dir", {"path": "bridge", "offset": 0, "limit": 10}, scope)
    listing = file_query("list_dir", {"path": "", "offset": 0, "limit": 10}, scope)
    assert "bridge" not in {entry["name"] for entry in listing["entries"]}
    search = file_query("search_files", {"query": "PRIVATE", "mode": "content", "glob": "", "limit": 10,
                                         "offset": 0}, scope)
    assert search["matches"] == []


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows 上验证句柄级读取的字节完整性")
def test_binary_read_preserves_crlf_bytes(tmp_path):
    """按字节读取不能做换行转换：content_hash 必须对应磁盘上的真实内容。"""
    root = tmp_path.resolve()
    payload = b"line1\r\nline2\r\n"
    (root / "crlf.txt").write_bytes(payload)
    result = file_query("read_file", {"path": "crlf.txt", "offset": 1, "limit": 10, "encoding": "auto"}, root)
    assert result["content_hash"] == hashlib.sha256(payload).hexdigest()
