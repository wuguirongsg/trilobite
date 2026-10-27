"""TUI 会话存储：往返、排序、非法 id、原子写入。"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tlb_agent.tui.sessions import Session, SessionError, SessionStore


def test_create_save_load_roundtrip(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    session = store.create()
    session.append_user("你好，做个 TUI")
    session.append_assistant("好的，先探一下协议面。")
    store.save(session)

    loaded = store.load(session.id)
    assert loaded.id == session.id
    assert loaded.chat_messages() == [
        {"role": "user", "content": "你好，做个 TUI"},
        {"role": "assistant", "content": "好的，先探一下协议面。"},
    ]
    assert loaded.last_user_text() == "你好，做个 TUI"


def test_no_temp_file_left_behind(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    session = store.create()
    store.save(session)
    assert [p.suffix for p in (tmp_path / "sessions").iterdir()] == [".json"]


def test_list_is_sorted_by_updated_at(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    older = Session(id="older0001", title="旧", updated_at=time.time() - 600)
    newer = Session(id="newer0001", title="新", updated_at=time.time())
    store.save(older)
    store.save(newer)

    metas = store.list()
    assert [meta.id for meta in metas] == ["newer0001", "older0001"]
    assert store.latest().id == "newer0001"


def test_invalid_session_id_rejected(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    with pytest.raises(SessionError):
        store.path_for("../../etc/passwd")
    with pytest.raises(SessionError):
        store.load("../../etc/passwd")


def test_missing_session_reports_cleanly(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    with pytest.raises(SessionError) as excinfo:
        store.load("missing01")
    assert "不存在" in str(excinfo.value)


def test_corrupt_file_reports_cleanly(tmp_path: Path) -> None:
    root = tmp_path / "sessions"
    root.mkdir(parents=True)
    (root / "broken01.json").write_text("{oops", encoding="utf-8")
    store = SessionStore(root)
    with pytest.raises(SessionError) as excinfo:
        store.load("broken01")
    assert "损坏" in str(excinfo.value)


def test_chat_messages_skips_empty_content(tmp_path: Path) -> None:
    session = Session(id="abc12345")
    session.messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": "continue"},
    ]
    assert [m["content"] for m in session.chat_messages()] == ["hi", "continue"]


def test_saved_payload_is_utf8_and_readable(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions")
    session = store.create(title="中文标题")
    path = store.save(session)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["title"] == "中文标题"
    assert payload["id"] == session.id
