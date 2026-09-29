"""REQ-62：写入路由与索引按目标项目落桶。

覆盖：
- ``paths.project_dir(explicit)`` 显式项目优先（索引/资产按目标项目分桶）；
- 索引调度器按「项目 + 路径」去重（同名文件在不同项目是两个文档）；
- 绑定项目的写入走 /workspace/write + project_id（Host 按该项目根写入并索引）；
- 未绑定对话的写入仍走 scoped 外部写（应用级草稿根，不索引）。
"""

from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core import workspace_context as wc
from tlb_agent.core.models import IndexNoteRequest
from tlb_agent.core.paths import project_dir
from tlb_agent.rag.index_scheduler import NoteIndexScheduler
from tlb_agent.tools import files as files_tool


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path / "trilobite"))
    monkeypatch.delenv("TLB_PROJECT_ID", raising=False)
    yield


def test_project_dir_prefers_explicit_project(monkeypatch, tmp_path):
    token = wc.set_run_workspace(
        root=tmp_path / "ws", project_id="proj-a", bound=True
    )
    try:
        assert project_dir().name == "proj-a"
        assert project_dir("proj-b").name == "proj-b"
    finally:
        wc.reset_run_workspace(token)
    # run 结束后回落进程解析（无 TLB_PROJECT_ID → default）
    assert project_dir().name == "default"
    assert project_dir("proj-c").name == "proj-c"


def test_scheduler_key_separates_projects():
    first = IndexNoteRequest(
        note_id="docs/x.md", title="t", content="c", project_id="p1"
    )
    second = IndexNoteRequest(
        note_id="docs/x.md", title="t", content="c", project_id="p2"
    )
    assert NoteIndexScheduler._key(first) != NoteIndexScheduler._key(second)
    assert NoteIndexScheduler._key(first).endswith("docs/x.md")


def test_scheduler_queues_same_path_for_two_projects():
    seen: list[str] = []

    async def worker(req: IndexNoteRequest) -> int:
        seen.append(req.project_id)
        return 1

    scheduler = NoteIndexScheduler(worker, quiet_seconds=0.0)

    async def main() -> tuple[str, str]:
        first = await scheduler.enqueue(
            IndexNoteRequest(note_id="a.md", title="t", content="c", project_id="p1")
        )
        second = await scheduler.enqueue(
            IndexNoteRequest(note_id="a.md", title="t", content="c", project_id="p2")
        )
        await asyncio.sleep(0.3)
        await scheduler.close()
        return first, second

    first_status, second_status = asyncio.run(main())
    # 不同项目不算重复，两条都要真排队
    assert first_status == "queued"
    assert second_status == "queued"
    assert set(seen) == {"p1", "p2"}


def _patch_writes(monkeypatch) -> dict:
    calls: dict = {}

    def fake_native(**kwargs):
        calls["native"] = kwargs
        return {"path": kwargs["path"], "created": True}

    def fake_scoped(**kwargs):
        calls["scoped"] = kwargs
        return {"path": kwargs["path"], "created": True}

    monkeypatch.setattr(files_tool.host_client, "write_workspace_file", fake_native)
    monkeypatch.setattr(
        files_tool.host_client, "write_workspace_file_scoped", fake_scoped
    )
    return calls


def test_bound_project_write_uses_project_rooted_host_write(monkeypatch, tmp_path):
    calls = _patch_writes(monkeypatch)
    project = tmp_path / "tuicode"
    (project / "docs").mkdir(parents=True)

    token = wc.set_run_workspace(
        root=project, project_id="proj-tuicode", bound=True
    )
    try:
        out = files_tool.write_file.invoke({"path": "docs/x.md", "content": "# hi\n"})
    finally:
        wc.reset_run_workspace(token)

    assert "已写入" in out
    assert "scoped" not in calls  # 绑定项目不再走外部写
    assert calls["native"]["project_id"] == "proj-tuicode"
    assert calls["native"]["path"] == "docs/x.md"


def test_unbound_run_write_stays_scoped_external(monkeypatch, tmp_path):
    calls = _patch_writes(monkeypatch)
    scratch = wc.unbound_scratch_root()
    scratch.mkdir(parents=True, exist_ok=True)

    token = wc.set_run_workspace(
        root=scratch, project_id=wc.UNBOUND_PROJECT_ID, bound=False
    )
    try:
        out = files_tool.write_file.invoke({"path": "notes/a.md", "content": "x\n"})
    finally:
        wc.reset_run_workspace(token)

    assert "已写入" in out
    assert "native" not in calls
    roots = [item["path"] for item in calls["scoped"]["trusted_roots"]]
    assert str(scratch) in roots
