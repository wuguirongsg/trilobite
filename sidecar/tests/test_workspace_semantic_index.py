import threading
from pathlib import Path

from inknote_agent.rag.store import (
    _chunk_text,
    _is_indexable_relative_path,
    _workspace_files,
    WorkspaceSemanticIndex,
)


class _FakeTable:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def delete(self, predicate: str) -> None:
        target = predicate.split("'", 2)[1].replace("''", "'")
        self.rows = [row for row in self.rows if row["path"] != target]

    def add(self, rows: list[dict]) -> None:
        self.rows.extend(rows)


def test_workspace_files_cover_code_and_skip_private_or_generated_content(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('indexed')", encoding="utf-8")
    (tmp_path / "README.md").write_text("indexed", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=hidden", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "package.js").write_text("hidden", encoding="utf-8")

    paths = {path.relative_to(tmp_path).as_posix() for path in _workspace_files(tmp_path)}

    assert paths == {"README.md", "src/main.py"}


def test_semantic_relative_path_policy_rejects_escape_and_secrets() -> None:
    assert _is_indexable_relative_path("src/main.rs")
    assert _is_indexable_relative_path(".gitignore")
    assert not _is_indexable_relative_path("../outside.md")
    assert not _is_indexable_relative_path(".env")
    assert not _is_indexable_relative_path(".git/config")


def test_chunk_text_preserves_short_paragraphs() -> None:
    assert _chunk_text("alpha\n\nbeta") == ["alpha\nbeta"]


def test_sync_workspace_updates_changed_files_and_removes_deleted_files(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "main.py"
    source.write_text("first version", encoding="utf-8")

    index = object.__new__(WorkspaceSemanticIndex)
    index._manifest_path = tmp_path / "manifest.json"
    index._manifest = {}
    index._lock = threading.RLock()
    index._table = _FakeTable()
    index._embed = lambda texts: [[0.0] * 512 for _ in texts]

    first = index.sync_workspace(workspace)
    assert first == {"indexed": 1, "deleted": 0, "total": 1}
    assert {row["path"] for row in index._table.rows} == {"main.py"}

    source.write_bytes(b"\xff\xfe")
    unreadable = index.sync_workspace(workspace)
    assert unreadable == {"indexed": 0, "deleted": 1, "total": 1}
    assert index._table.rows == []

    source.unlink()
    second = index.sync_workspace(workspace)
    assert second == {"indexed": 0, "deleted": 0, "total": 0}
    assert index._table.rows == []
