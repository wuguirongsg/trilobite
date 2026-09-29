"""REQ-CONV-MEMORY B4：两阶段受控回读工具的语义与边界。"""

import json
import time
from pathlib import Path

from tlb_agent.tools import conversation_memory as cm


def _patch_data_root(monkeypatch, root: Path) -> None:
    monkeypatch.setattr(cm, "_resolve_data_root", lambda: root)


def _write_conv(root: Path, conv_id: str, messages: list[dict], *, title: str = "t", project: str = "", archived: bool = False) -> None:
    conv_dir = root / "conversations"
    conv_dir.mkdir(parents=True, exist_ok=True)
    (conv_dir / f"{conv_id}.json").write_text(json.dumps(messages), encoding="utf-8")
    index_path = conv_dir / "_index.json"
    entries = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else []
    entry = {"id": conv_id, "title": title}
    if project:
        entry["projectBinding"] = {"projectId": project}
    if archived:
        entry["status"] = "archived"
    entries = [e for e in entries if e.get("id") != conv_id] + [entry]
    index_path.write_text(json.dumps(entries), encoding="utf-8")


def _tools(session_id=None):
    return {t.name: t for t in cm.build_conversation_memory_tools(session_id)}


# ── 第二阶段：受控回读原文 ──────────────────────────────────────────────


def test_read_returns_only_visible_and_windows_around_anchor(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    _write_conv(
        tmp_path,
        "c1",
        [
            {"role": "user", "content": "问题1", "messageId": "m1"},
            {"role": "assistant", "content": "回答1", "messageId": "m2"},
            {"role": "assistant", "content": "", "messageId": "m3"},          # 空 → 不可见
            {"role": "plan", "content": "计划文本", "messageId": "m4"},       # 非可见角色
            {"role": "user", "content": "问题2", "messageId": "m5"},
            {"role": "assistant", "content": "回答2", "messageId": "m6"},
            {"role": "user", "content": "问题3", "messageId": "m7"},
            {"role": "assistant", "content": "回答3", "messageId": "m8"},
        ],
    )
    tools = _tools(session_id="other")
    out = tools["read_conversation_history"].invoke(
        {"conversation_id": "c1", "anchor_message_id": "m5", "before": 1, "after": 2}
    )
    assert "assistant: 回答1" in out     # before=1 → 命中前一条
    assert "user: 问题2" in out
    assert "assistant: 回答2" in out
    assert "user: 问题3" in out          # after=2
    assert "回答3" not in out            # 超出窗口
    assert "计划文本" not in out          # plan 角色从不回读
    assert "共 6 条" in out              # 6 条可见消息


def test_read_refuses_current_conversation(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    _write_conv(tmp_path, "cur", [{"role": "user", "content": "hi", "messageId": "m1"}])
    tools = _tools(session_id="cur")
    out = tools["read_conversation_history"].invoke(
        {"conversation_id": "cur", "anchor_message_id": "m1"}
    )
    assert "当前对话" in out


def test_read_missing_conversation_is_reported(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    tools = _tools(session_id="other")
    out = tools["read_conversation_history"].invoke({"conversation_id": "nope"})
    assert "不存在或不可读" in out


def test_read_without_anchor_starts_from_beginning(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    _write_conv(
        tmp_path,
        "c1",
        [{"role": "user", "content": f"msg{i}", "messageId": f"m{i}"} for i in range(1, 6)],
    )
    tools = _tools(session_id="other")
    out = tools["read_conversation_history"].invoke(
        {"conversation_id": "c1", "before": 0, "after": 2}
    )
    # 无锚点时从开头读：窗口 = before(0) + 1 + after(2) = 3 条
    assert "msg1" in out and "msg2" in out and "msg3" in out
    assert "msg4" not in out


# ── 第一阶段：候选检索的项目隔离与自身排除 ──────────────────────────────


class _FakeIndex:
    def __init__(self, rows):
        self._rows = rows
        self.calls: list[dict] = []

    @classmethod
    def get(cls, root=None):
        return _ACTIVE_FAKE

    def search(self, query, *, k=5, project_scope=None, exclude_conversation_id=None, archive_scope="all"):
        self.calls.append(
            {
                "query": query,
                "project_scope": project_scope,
                "exclude_conversation_id": exclude_conversation_id,
                "archive_scope": archive_scope,
            }
        )
        rows = self._rows
        if project_scope is not None:
            rows = [r for r in rows if r["project_id"] == project_scope]
        if exclude_conversation_id:
            rows = [r for r in rows if r["conversation_id"] != exclude_conversation_id]
        return rows[:k]


_ACTIVE_FAKE: "_FakeIndex | None" = None


def _install_fake(monkeypatch, rows):
    global _ACTIVE_FAKE
    _ACTIVE_FAKE = _FakeIndex(rows)

    import tlb_agent.rag.conversation_index as ci

    monkeypatch.setattr(ci, "ConversationSemanticIndex", _FakeIndex)
    return _ACTIVE_FAKE


def _row(conv, project, *, archived=False, text="片段"):
    return {
        "conversation_id": conv,
        "title": conv,
        "project_id": project,
        "start_message_id": f"{conv}-m1",
        "end_message_id": f"{conv}-m2",
        "created_at": 1,
        "speaker": "mixed",
        "text": text,
        "archived": archived,
        "distance": 0.1,
        "score": 0.1,
    }


def test_search_excludes_current_and_filters_project(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    fake = _install_fake(
        monkeypatch,
        [_row("c1", "p1"), _row("c2", "p1"), _row("c3", "p2"), _row("cur", "p1")],
    )
    monkeypatch.setattr(cm, "_resolve_project_scope", lambda sid: "p1")

    tools = _tools(session_id="cur")
    out = tools["search_conversation_history"].invoke({"query": "x"})
    call = fake.calls[-1]
    assert call["project_scope"] == "p1"
    assert call["exclude_conversation_id"] == "cur"
    assert "c3" not in out          # 另一个项目被过滤
    assert "cur" not in out         # 当前会话被排除


def test_search_cross_project_scope_passes_none(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    fake = _install_fake(monkeypatch, [_row("c1", "p1"), _row("c3", "p2")])
    monkeypatch.setattr(cm, "_resolve_project_scope", lambda sid: "p1")

    tools = _tools(session_id="cur")
    out = tools["search_conversation_history"].invoke({"query": "x", "project_scope": "*"})
    assert fake.calls[-1]["project_scope"] is None
    assert "c1" in out and "c3" in out


def test_search_empty_result_message(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    _install_fake(monkeypatch, [])
    monkeypatch.setattr(cm, "_resolve_project_scope", lambda sid: None)
    tools = _tools(session_id="cur")
    out = tools["search_conversation_history"].invoke({"query": "没有命中"})
    assert "未在历史对话中找到" in out


def test_search_marks_archived(tmp_path, monkeypatch):
    _patch_data_root(monkeypatch, tmp_path)
    _install_fake(monkeypatch, [_row("c9", "p1", archived=True)])
    monkeypatch.setattr(cm, "_resolve_project_scope", lambda sid: "p1")
    tools = _tools(session_id="cur")
    out = tools["search_conversation_history"].invoke({"query": "x"})
    assert "已归档" in out
