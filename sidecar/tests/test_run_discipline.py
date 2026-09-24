"""条目 4 `feat-proc-run-discipline` 的单元测试。

覆盖运行时确定性行为：run brief 拼装、run_summary 文案推导、兜底写入去重。
所有 host 调用均通过 monkeypatch 打桩，不触网。
"""

from __future__ import annotations

import tlb_agent.core.run_discipline as rd


def test_build_run_brief_empty_ids_returns_none():
    assert rd.build_run_brief("", "") is None


def test_build_run_brief_includes_open_tasks_and_logs(monkeypatch):
    snapshot = {
        "project": {"stage": "development", "status": "active"},
        "tasks": [
            {"id": "t1", "title": "Do A", "status": "todo"},
            {"id": "t2", "title": "Done B", "status": "done"},
            {"id": "t3", "title": "C", "status": "in_progress"},
        ],
        "requirements": [
            {"id": "r1", "status": "in_progress", "acceptance_criteria": "- [ ] x"},
            {"id": "r2", "status": "done", "acceptance_criteria": ""},
        ],
    }
    logs = [
        {"type": "decision", "summary": "chose X"},
        {"type": "constraint", "summary": "must Y"},
    ]
    monkeypatch.setattr(rd.host_client, "get_project_snapshot", lambda p, s: snapshot)
    monkeypatch.setattr(rd.host_client, "list_dev_log", lambda p, s, **k: logs)

    brief = rd.build_run_brief("p1", "s1")
    assert brief is not None
    assert "development" in brief
    assert "Do A" in brief
    assert "Done B" not in brief  # done tasks excluded
    assert "C" in brief  # in_progress counts as open（REQ-STATUS-SLIM 后 review 已并入 in_progress）
    assert "chose X" in brief and "must Y" in brief
    assert "search_dev_log" in brief


def test_build_run_brief_survives_host_failure(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("host down")

    monkeypatch.setattr(rd.host_client, "get_project_snapshot", boom)
    monkeypatch.setattr(rd.host_client, "list_dev_log", boom)
    assert rd.build_run_brief("p1", "s1") is None


def test_build_run_context_returns_stage(monkeypatch):
    monkeypatch.setattr(
        rd.host_client,
        "get_project_snapshot",
        lambda p, s: {
            "project": {"stage": "development", "status": "active"},
            "tasks": [],
            "requirements": [],
        },
    )
    monkeypatch.setattr(rd.host_client, "list_dev_log", lambda p, s, **k: [])
    brief, stage = rd.build_run_context("p1", "s1")
    assert brief is not None and "development" in brief
    assert stage == "development"


def test_summarize_run_is_deterministic():
    s = rd.summarize_run(None, status="completed", event_counts={"tool_end": 3, "error": 1})
    assert "completed" in s
    assert "3" in s
    assert "1" in s
    f = rd.summarize_run(None, status="failed", error="boom")
    assert "failed" in f and "boom" in f


def test_should_fallback_run_summary_only_on_abnormal_run():
    # 降噪裁决：正常运行不写兜底
    assert rd.should_fallback_run_summary(status="completed") is False
    assert (
        rd.should_fallback_run_summary(
            status="completed", event_counts={"tool_end": 5}
        )
        is False
    )
    # status 非 completed
    assert rd.should_fallback_run_summary(status="failed") is True
    # 显式 error 文案
    assert rd.should_fallback_run_summary(status="completed", error="boom") is True
    # 有 error 事件（裁决 2：即使整体 completed 也算异常）
    assert (
        rd.should_fallback_run_summary(
            status="completed", event_counts={"error": 1}
        )
        is True
    )


def test_write_run_summary_skips_normal_run_without_touching_host(monkeypatch):
    """正常完成：完全不访问 host（不查重、不写）。"""
    calls = {"list": 0, "append": 0}
    monkeypatch.setattr(
        rd.host_client, "list_dev_log", lambda *a, **k: calls.__setitem__("list", calls["list"] + 1)
    )
    monkeypatch.setattr(
        rd.host_client, "append_dev_log", lambda *a, **k: calls.__setitem__("append", calls["append"] + 1)
    )
    assert rd.write_run_summary("p1", "s1", "abc", status="completed") is False
    assert calls["list"] == 0 and calls["append"] == 0


def test_write_run_summary_skips_when_agent_already_wrote(monkeypatch):
    monkeypatch.setattr(
        rd.host_client,
        "list_dev_log",
        lambda p, s, **k: [{"type": "run_summary", "refs": ["run:abc"]}],
    )
    called = {"n": 0}

    def fake_append(*a, **k):
        called["n"] += 1
        return {}

    monkeypatch.setattr(rd.host_client, "append_dev_log", fake_append)
    # 用异常运行验证去重逻辑本身仍生效
    assert rd.write_run_summary("p1", "s1", "abc", status="failed", error="e") is False
    assert called["n"] == 0


def test_write_run_summary_writes_when_absent(monkeypatch):
    monkeypatch.setattr(rd.host_client, "list_dev_log", lambda p, s, **k: [])
    seen = {}

    def fake_append(project_id, session_id, **k):
        seen.update(k)
        return {}

    monkeypatch.setattr(rd.host_client, "append_dev_log", fake_append)
    assert rd.write_run_summary("p1", "s1", "run-1", status="failed", error="e") is True
    assert seen["kind"] == "run_summary"
    assert seen["refs"] == ["run:run-1"]
    assert seen["run_id"] == "run-1"
