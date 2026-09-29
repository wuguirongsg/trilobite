import threading
import time
from pathlib import Path

from tlb_agent.rag import store as store_module
from tlb_agent.rag.store import (
    _chunk_text,
    _extract_document_text,
    _is_indexable_relative_path,
    _workspace_files,
    WorkspaceSemanticIndex,
)
from tlb_agent.tools.documents import extract_pptx_text, extract_word_markdown


class _FakeTable:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.delete_calls = 0
        self.add_calls = 0

    def delete(self, predicate: str) -> None:
        self.delete_calls += 1
        targets = {
            part.split("'", 2)[1].replace("''", "'")
            for part in predicate.split(" OR ")
        }
        self.rows = [row for row in self.rows if row["path"] not in targets]

    def add(self, rows: list[dict]) -> None:
        self.add_calls += 1
        self.rows.extend(rows)

    def count_rows(self) -> int:
        return len(self.rows)


def test_workspace_files_are_document_first_and_skip_code_or_generated_content(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('lexical only')", encoding="utf-8")
    (tmp_path / "README.md").write_text("indexed", encoding="utf-8")
    (tmp_path / "guide.rst").write_text("indexed", encoding="utf-8")
    (tmp_path / "slides.pptx").write_bytes(b"placeholder")
    (tmp_path / ".env").write_text("SECRET=hidden", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "package.js").write_text("hidden", encoding="utf-8")

    paths = {path.relative_to(tmp_path).as_posix() for path in _workspace_files(tmp_path)}

    assert paths == {"README.md", "guide.rst", "slides.pptx"}


def test_semantic_relative_path_policy_rejects_escape_and_secrets() -> None:
    assert _is_indexable_relative_path("docs/guide.md")
    assert _is_indexable_relative_path("research/paper.pdf")
    assert not _is_indexable_relative_path("src/main.rs")
    assert not _is_indexable_relative_path("config.json")
    assert not _is_indexable_relative_path("../outside.md")
    assert not _is_indexable_relative_path(".env")
    assert not _is_indexable_relative_path(".git/config")


def test_chunk_text_preserves_short_paragraphs() -> None:
    assert _chunk_text("alpha\n\nbeta") == ["alpha\nbeta"]


def test_encrypted_markdown_body_is_not_exposed_to_semantic_index(tmp_path: Path) -> None:
    note = tmp_path / "secret.md"
    note.write_text(
        "---\ntitle: Secret\nencrypted: true\n---\n\nPLAINTEXT_MUST_NOT_APPEAR",
        encoding="utf-8",
    )

    assert _extract_document_text(note) == ""


def test_rich_document_extractors_supply_semantic_text(tmp_path: Path) -> None:
    from docx import Document
    from pptx import Presentation

    word_path = tmp_path / "brief.docx"
    word = Document()
    word.add_heading("Semantic Brief", level=1)
    word.add_paragraph("Document-first retrieval")
    word.save(word_path)

    slides_path = tmp_path / "deck.pptx"
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[5])
    slide.shapes.title.text = "Semantic Roadmap"
    slides.save(slides_path)

    assert "Document-first retrieval" in extract_word_markdown(str(word_path))
    assert "Semantic Roadmap" in extract_pptx_text(str(slides_path))


def test_sync_workspace_updates_changed_files_and_removes_deleted_files(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "notes.md"
    source.write_text("first version", encoding="utf-8")

    index = object.__new__(WorkspaceSemanticIndex)
    index._manifest_path = tmp_path / "manifest.json"
    index._manifest = {}
    index._lock = threading.RLock()
    index._status = {
        "state": "idle",
        "total_files": 0,
        "processed_files": 0,
        "indexed_files": 0,
        "deleted_files": 0,
        "error": None,
    }
    index._table = _FakeTable()
    index._embed = lambda texts: [[0.0] * 512 for _ in texts]

    first = index.sync_workspace(workspace)
    assert first == {"indexed": 1, "deleted": 0, "total": 1}
    assert {row["path"] for row in index._table.rows} == {"notes.md"}

    source.write_bytes(b"\xff\xfe")
    unreadable = index.sync_workspace(workspace)
    assert unreadable == {"indexed": 0, "deleted": 1, "total": 1}
    assert index._table.rows == []

    source.unlink()
    second = index.sync_workspace(workspace)
    assert second == {"indexed": 0, "deleted": 0, "total": 0}
    assert index._table.rows == []


def test_real_lancedb_batches_documents_and_checkpoints_manifest(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from tlb_agent.core import paths

    monkeypatch.setattr(
        paths,
        "project_dir",
        lambda target_project_id=None: tmp_path / "project-data",
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "alpha.md").write_text("alpha concept", encoding="utf-8")
    (workspace / "beta.txt").write_text("beta concept", encoding="utf-8")

    index = WorkspaceSemanticIndex()
    index._embed = lambda texts: [[0.0] * 512 for _ in texts]

    assert index.sync_workspace(workspace) == {"indexed": 2, "deleted": 0, "total": 2}
    assert index._table.count_rows() == 2
    assert set(index._manifest) == {"alpha.md", "beta.txt"}
    assert index._manifest_path.exists()

    (workspace / "alpha.md").unlink()
    (workspace / "beta.txt").unlink()
    assert index.sync_workspace(workspace) == {"indexed": 0, "deleted": 2, "total": 0}
    assert index._table.count_rows() == 0


def test_short_documents_share_one_embedding_and_database_batch(tmp_path: Path) -> None:
    index = object.__new__(WorkspaceSemanticIndex)
    index._manifest_path = tmp_path / "manifest.json"
    index._manifest = {}
    index._lock = threading.RLock()
    index._table = _FakeTable()
    embed_calls: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        embed_calls.append(texts)
        return [[0.0] * 512 for _ in texts]

    index._embed = embed
    revisions = [
        store_module._DocumentRevision("one.md", "one", "alpha", "a", 5, 0),
        store_module._DocumentRevision("two.md", "two", "beta", "b", 4, 0),
    ]

    index._replace_documents(revisions, save_manifest=True)

    assert len(embed_calls) == 1
    assert index._table.delete_calls == 1
    assert index._table.add_calls == 1


def test_empty_index_search_does_not_wait_for_background_build() -> None:
    index = object.__new__(WorkspaceSemanticIndex)
    index._manifest = {}
    index._lock = threading.RLock()
    index._sync_thread = None
    index._table = _FakeTable()
    index._status = {
        "state": "idle",
        "total_files": 0,
        "processed_files": 0,
        "indexed_files": 0,
        "deleted_files": 0,
        "error": None,
    }
    release = threading.Event()
    index.sync_workspace = lambda _root=None: release.wait(timeout=1)

    started = time.monotonic()
    assert index.search("concept") == []
    elapsed = time.monotonic() - started
    release.set()
    index._sync_thread.join(timeout=1)

    assert elapsed < 0.2
