"""REQ-CONV-MEMORY B3：conversations-v1 索引的分块、过滤、增量与可重建。

不依赖真实 embedding / LanceDB：用 object.__new__ 绕过 __init__，注入 fake table 与 _embed。
"""

import json
import threading
from pathlib import Path

from tlb_agent.rag import conversation_index as ci
from tlb_agent.rag.conversation_index import (
    ConversationRecord,
    ConversationSemanticIndex,
    chunk_conversation,
    is_visible,
    load_conversation_records,
    visible_text,
)


class _FakeTable:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def delete(self, predicate: str) -> None:
        marker = "conversation_id = '"
        start = predicate.find(marker)
        if start < 0:
            return
        target = predicate[start + len(marker):].split("'", 1)[0].replace("''", "'")
        self.rows = [row for row in self.rows if row["conversation_id"] != target]

    def add(self, rows: list[dict]) -> None:
        self.rows.extend(rows)

    def count_rows(self) -> int:
        return len(self.rows)


def _bare_index(tmp_path: Path) -> ConversationSemanticIndex:
    index = object.__new__(ConversationSemanticIndex)
    index._data_root = tmp_path
    index._db_dir = tmp_path / "memory" / "conversations-v1"
    index._db_dir.mkdir(parents=True, exist_ok=True)
    index._manifest_path = index._db_dir / "manifest.json"
    index._manifest = {"version": ci._MANIFEST_VERSION, "conversations": {}}
    index._lock = threading.RLock()
    index._table = _FakeTable()
    index._embed = lambda texts: [[0.0] * 512 for _ in texts]
    return index


def _write_conversation(root: Path, conv_id: str, messages: list[dict], *, title: str, project: str, archived: bool = False) -> None:
    conv_dir = root / "conversations"
    conv_dir.mkdir(parents=True, exist_ok=True)
    (conv_dir / f"{conv_id}.json").write_text(json.dumps(messages), encoding="utf-8")
    index_path = conv_dir / "_index.json"
    entries = []
    if index_path.exists():
        entries = json.loads(index_path.read_text(encoding="utf-8"))
    entry = {"id": conv_id, "title": title}
    if project:
        entry["projectBinding"] = {"projectId": project}
    if archived:
        entry["status"] = "archived"
    entries = [e for e in entries if e.get("id") != conv_id] + [entry]
    index_path.write_text(json.dumps(entries), encoding="utf-8")


# ── 可见内容与过滤 ───────────────────────────────────────────────────────


def test_visible_text_excludes_thought_and_tool_args() -> None:
    message = {
        "role": "assistant",
        "content": "结论如下",
        "thought": "内部推理不应被索引",
        "toolCalls": [{"name": "shell_exec", "input": {"command": "rm -rf"}}],
    }
    assert visible_text(message) == "结论如下"


def test_is_visible_requires_user_or_assistant_with_text() -> None:
    assert is_visible({"role": "user", "content": "hi"})
    assert is_visible({"role": "assistant", "content": "ok"})
    assert not is_visible({"role": "plan", "content": "plan text"})
    assert not is_visible({"role": "assistant", "content": "   "})
    assert not is_visible({"role": "user"})


def test_secrets_are_redacted_before_indexing() -> None:
    message = {"role": "user", "content": "我的 key 是 sk-abcdefghijklmnopqrstuvwxyz012345 请记下"}
    assert "sk-" not in visible_text(message)
    assert ci._REDACTED in visible_text(message)

    private_key = {
        "role": "assistant",
        "content": "-----BEGIN RSA PRIVATE KEY-----\nMII...\n-----END RSA PRIVATE KEY-----",
    }
    assert "PRIVATE KEY" not in visible_text(private_key)


# ── 分块（对话轮次窗口） ──────────────────────────────────────────────────


def test_chunk_conversation_windows_and_overlaps() -> None:
    record = ConversationRecord(
        conversation_id="c1",
        title="t",
        project_id="p1",
        archived=False,
        messages=[
            {"role": "user", "content": f"m{i}", "messageId": f"id{i}", "createdAt": 1000 + i}
            for i in range(10)
        ],
    )
    turns = chunk_conversation(record)
    # 10 条消息按 6 条窗口 + 重叠 1 条 → 至少 2 块，且首块 6 条
    assert len(turns) >= 2
    assert turns[0].text.count("user:") == 6
    assert turns[0].start_message_id == "id0"
    assert turns[0].end_message_id == "id5"
    # 第二块应从第 6 条（重叠回退 1）开始
    assert turns[1].start_message_id == "id5"


def test_chunk_conversation_indexes_short_conversation_too() -> None:
    record = ConversationRecord(
        conversation_id="c1",
        title="t",
        project_id="",
        archived=False,
        messages=[
            {"role": "assistant", "content": "hello", "messageId": "a1"},
        ],
    )
    # 短会话（不足一个窗口）也要索引，否则单轮对话会完全不可检索
    turns = chunk_conversation(record)
    assert len(turns) == 1
    assert turns[0].start_message_id == "a1"
    assert turns[0].text == "assistant: hello"


def test_chunk_conversation_ignores_non_visible_only() -> None:
    record = ConversationRecord(
        conversation_id="c1",
        title="t",
        project_id="",
        archived=False,
        messages=[
            {"role": "plan", "content": "计划文本", "messageId": "p1"},
            {"role": "assistant", "content": "", "messageId": "a1"},
        ],
    )
    assert chunk_conversation(record) == []


def test_chunk_conversation_marks_speaker() -> None:
    record = ConversationRecord(
        conversation_id="c1",
        title="t",
        project_id="",
        archived=False,
        messages=[
            {"role": "user", "content": "u1", "messageId": "u1"},
            {"role": "assistant", "content": "a1", "messageId": "a1"},
        ],
    )
    turns = chunk_conversation(record)
    assert len(turns) == 1
    assert turns[0].speaker == "mixed"


# ── 读取与迁移 ───────────────────────────────────────────────────────────


def test_load_records_reads_binding_and_legacy_ids(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path,
        "c1",
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello", "messageId": "a1"},
        ],
        title="第一段",
        project="p1",
    )
    records = load_conversation_records(tmp_path)
    assert len(records) == 1
    record = records[0]
    assert record.project_id == "p1"
    assert record.title == "第一段"
    # 无 messageId 的消息获得确定性迁移 ID
    assert record.messages[0]["messageId"].startswith("legacy-c1-0-")
    assert record.messages[1]["messageId"] == "a1"


def test_load_records_marks_archived(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path, "c1", [{"role": "user", "content": "hi"}], title="t", project="p1", archived=True
    )
    assert load_conversation_records(tmp_path)[0].archived is True


# ── 同步 / 增量 / 重建 ───────────────────────────────────────────────────


def test_sync_indexes_only_changed_conversations(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path,
        "c1",
        [
            {"role": "user", "content": "问题 A", "messageId": "m1"},
            {"role": "assistant", "content": "回答 A", "messageId": "m2"},
        ],
        title="会话一",
        project="p1",
    )
    index = _bare_index(tmp_path)
    first = index.sync()
    assert first["indexed"] == 1
    assert index._table.count_rows() == 1

    # 内容未变 → 跳过
    second = index.sync()
    assert second["indexed"] == 0
    assert second["skipped"] == 1

    # 追加消息 → 该会话重新索引，且不产生重复行
    _write_conversation(
        tmp_path,
        "c1",
        [
            {"role": "user", "content": "问题 A", "messageId": "m1"},
            {"role": "assistant", "content": "回答 A", "messageId": "m2"},
            {"role": "user", "content": "追问 B", "messageId": "m3"},
            {"role": "assistant", "content": "回答 B", "messageId": "m4"},
        ],
        title="会话一",
        project="p1",
    )
    third = index.sync()
    assert third["indexed"] == 1
    conv_rows = [r for r in index._table.rows if r["conversation_id"] == "c1"]
    assert len(conv_rows) == len({r["chunk_id"] for r in conv_rows})


def test_sync_removes_deleted_conversation(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path,
        "c1",
        [{"role": "user", "content": "hi", "messageId": "m1"}, {"role": "assistant", "content": "ok", "messageId": "m2"}],
        title="t",
        project="p1",
    )
    index = _bare_index(tmp_path)
    index.sync()
    assert index._table.count_rows() == 1

    (tmp_path / "conversations" / "c1.json").unlink()
    result = index.sync()
    assert result["deleted"] == 1
    assert index._table.count_rows() == 0


def test_rebuild_drops_and_reindexes(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path,
        "c1",
        [{"role": "user", "content": "hi", "messageId": "m1"}, {"role": "assistant", "content": "ok", "messageId": "m2"}],
        title="t",
        project="p1",
    )
    calls = {"dropped": 0}

    class _Db:
        def drop_table(self, name, ignore_missing=False):
            calls["dropped"] += 1

        def create_table(self, name, schema=None):
            return _FakeTable()

    index = _bare_index(tmp_path)
    index._db = _Db()
    index.sync()
    result = index.rebuild()
    assert calls["dropped"] == 1
    assert result["indexed"] == 1
    assert index._table.count_rows() == 1


# ── 检索过滤 ─────────────────────────────────────────────────────────────


def test_search_filters_project_and_excludes_current(tmp_path: Path) -> None:
    _write_conversation(
        tmp_path,
        "c1",
        [{"role": "user", "content": "alpha", "messageId": "m1"}, {"role": "assistant", "content": "beta", "messageId": "m2"}],
        title="t1",
        project="p1",
    )
    _write_conversation(
        tmp_path,
        "c2",
        [{"role": "user", "content": "gamma", "messageId": "n1"}, {"role": "assistant", "content": "delta", "messageId": "n2"}],
        title="t2",
        project="p2",
    )
    index = _bare_index(tmp_path)
    index.sync()

    class _Query:
        def __init__(self, rows):
            self._rows = rows

        def limit(self, n):
            self._rows = self._rows[:n]
            return self

        def to_list(self):
            return self._rows

    class _SearchTable(_FakeTable):
        def search(self, vector):
            rows = [
                {**row, "_distance": 0.1 * i}
                for i, row in enumerate(self.rows)
            ]
            return _Query(rows)

    index._table = _SearchTable()
    index.sync()

    only_p1 = index.search("alpha", project_scope="p1")
    assert all(r["project_id"] == "p1" for r in only_p1)

    excluded = index.search("alpha", exclude_conversation_id="c1")
    assert all(r["conversation_id"] != "c1" for r in excluded)
