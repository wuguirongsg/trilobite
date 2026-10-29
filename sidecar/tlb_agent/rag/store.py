"""Project-scoped, document-first semantic retrieval.

The vector database is a rebuildable projection stored outside the workspace
at ``~/.trilobite/projects/{project_id}/retrieval/vector-v2``. Source code and
structured data remain in the lexical index; this index is intentionally for
natural-language documents.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_VECTOR_DIM = 512
_TABLE = "document_chunks_v2"
_CHUNK_SIZE = 700
_CHUNK_OVERLAP = 100
_MAX_CHUNKS_PER_DOCUMENT = 256
_EMBED_BATCH_SIZE = 32
_SYNC_BATCH_FILES = 8
_SYNC_BATCH_CHUNKS = 128
_MAX_PLAIN_TEXT_BYTES = 4 * 1024 * 1024
_MAX_RICH_DOCUMENT_BYTES = 50 * 1024 * 1024

_PLAIN_DOCUMENT_EXTS = {
    "md", "markdown", "txt", "rst", "adoc", "asciidoc", "org", "tex",
}
_RICH_DOCUMENT_EXTS = {"pdf", "docx", "pptx"}
_SEMANTIC_EXTS = _PLAIN_DOCUMENT_EXTS | _RICH_DOCUMENT_EXTS
_IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".idea", ".vscode", ".trash", "node_modules",
    "target", "build", "dist", "coverage", "__pycache__", ".venv", "venv",
    "vendor", "generated",
}


@dataclass(frozen=True)
class _DocumentRevision:
    path: str
    title: str
    content: str
    digest: str
    size: int
    mtime_ns: int
    absolute_path: Path | None = None


class WorkspaceSemanticIndex:
    """LanceDB projection with background, checkpointed workspace sync."""

    _instance: Optional["WorkspaceSemanticIndex"] = None
    _instances: dict[str, "WorkspaceSemanticIndex"] = {}
    _instance_lock = threading.Lock()

    def __init__(self, target_project_id: str | None = None) -> None:
        import lancedb
        import pyarrow as pa

        from tlb_agent.core.paths import project_dir

        # REQ-62：显式项目优先（索引按目标项目落桶）；未指定时沿用进程/run 解析结果。
        db_dir = project_dir(target_project_id) / "retrieval" / "vector-v2"
        db_dir.mkdir(parents=True, exist_ok=True)
        self._manifest_path = db_dir / "manifest.json"
        self._manifest = self._load_manifest()
        self._lock = threading.RLock()
        self._embed_lock = threading.Lock()
        self._embedder = None
        self._sync_thread: threading.Thread | None = None
        self._status: dict[str, object] = {
            "state": "idle",
            "total_files": 0,
            "processed_files": 0,
            "indexed_files": 0,
            "deleted_files": 0,
            "error": None,
        }
        self._db = lancedb.connect(str(db_dir / "lancedb"))
        schema = pa.schema(
            [
                pa.field("chunk_id", pa.string()),
                pa.field("path", pa.string()),
                pa.field("title", pa.string()),
                pa.field("text", pa.string()),
                pa.field("content_hash", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), _VECTOR_DIM)),
            ]
        )
        if _TABLE in self._db.list_tables().tables:
            self._table = self._db.open_table(_TABLE)
        else:
            self._table = self._db.create_table(_TABLE, schema=schema)

    @classmethod
    def for_project(cls, target_project_id: str | None = None) -> "WorkspaceSemanticIndex":
        """按项目取索引实例（REQ-62）。

        索引写入哪个项目，由调用方显式指定（Host 传来的 ``project_id``），不再只看进程
        指针；空 id 时退回单一默认实例（兼容既有调用点）。
        """
        key = (target_project_id or "").strip()
        with cls._instance_lock:
            if key:
                instance = cls._instances.get(key)
                if instance is None:
                    instance = cls(target_project_id=key)
                    cls._instances[key] = instance
                return instance
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def get(cls) -> "WorkspaceSemanticIndex":
        return cls.for_project(None)

    @classmethod
    def reset(cls) -> None:
        """Drop cached connections so the next get() uses the active project."""
        with cls._instance_lock:
            cls._instance = None
            cls._instances.clear()

    def _load_manifest(self) -> dict[str, dict]:
        try:
            raw = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _save_manifest(self) -> None:
        temporary = self._manifest_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self._manifest, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self._manifest_path)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._embed_lock:
            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(model_name=_MODEL_NAME)
            return [
                vector.tolist()
                for vector in self._embedder.embed(
                    texts,
                    batch_size=min(_EMBED_BATCH_SIZE, len(texts)),
                )
            ]

    def _embed_chunks(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH_SIZE):
            vectors.extend(self._embed(texts[start : start + _EMBED_BATCH_SIZE]))
        return vectors

    def status(self) -> dict[str, object]:
        with self._lock:
            status = dict(self._status)
            status["available_chunks"] = self._table.count_rows()
            return status

    def ensure_background_sync(self, root: Path | None = None) -> dict[str, object]:
        """Start one daemon sync and return immediately."""
        with self._lock:
            if self._sync_thread is not None and self._sync_thread.is_alive():
                return self.status()
            self._status.update(
                state="running",
                total_files=0,
                processed_files=0,
                indexed_files=0,
                deleted_files=0,
                error=None,
            )
            self._sync_thread = threading.Thread(
                target=self._run_background_sync,
                args=(root,),
                name="workspace-semantic-sync",
                daemon=True,
            )
            self._sync_thread.start()
            return self.status()

    def _run_background_sync(self, root: Path | None) -> None:
        try:
            self.sync_workspace(root)
        except Exception as exc:
            with self._lock:
                self._status.update(
                    state="failed",
                    error=f"{type(exc).__name__}: {exc}",
                )

    def index_document(
        self,
        path: str,
        title: str,
        content: str,
        *,
        content_hash: str | None = None,
        save_manifest: bool = True,
    ) -> int:
        """Replace one supported natural-language document."""
        normalized = path.replace("\\", "/").lstrip("/")
        if not _is_indexable_relative_path(normalized):
            self.delete_document(normalized)
            return 0
        digest = content_hash or hashlib.sha256(content.encode("utf-8")).hexdigest()
        revision = _DocumentRevision(
            path=normalized,
            title=title,
            content=content,
            digest=digest,
            size=len(content.encode("utf-8")),
            mtime_ns=0,
        )
        indexed = self._replace_documents([revision], save_manifest=save_manifest)
        return indexed.get(normalized, 0)

    def index_note(self, note_id: str, title: str, content: str) -> int:
        """Compatibility entry point for the legacy ``/index/note`` route."""
        return self.index_document(note_id, title, content)

    def _delete_paths(self, paths: list[str], *, save_manifest: bool) -> None:
        if not paths:
            return
        predicate = " OR ".join(
            f"path = '{path.replace(chr(39), chr(39) * 2)}'"
            for path in sorted(set(paths))
        )
        self._table.delete(predicate)
        for path in paths:
            self._manifest.pop(path, None)
        if save_manifest:
            self._save_manifest()

    def delete_document(self, path: str, *, save_manifest: bool = True) -> None:
        normalized = path.replace("\\", "/").lstrip("/")
        with self._lock:
            self._delete_paths([normalized], save_manifest=save_manifest)

    def delete_note(self, note_id: str) -> None:
        self.delete_document(note_id)

    def _replace_documents(
        self,
        revisions: list[_DocumentRevision],
        *,
        save_manifest: bool,
    ) -> dict[str, int]:
        chunk_sets: list[tuple[_DocumentRevision, list[str]]] = []
        inputs: list[str] = []
        for revision in revisions:
            chunks = _chunk_text(revision.content)[:_MAX_CHUNKS_PER_DOCUMENT]
            chunk_sets.append((revision, chunks))
            inputs.extend(
                f"{revision.path}\n{revision.title}\n{chunk}"
                for chunk in chunks
            )
        all_vectors = self._embed_chunks(inputs)
        prepared: list[tuple[_DocumentRevision, list[str], list[list[float]]]] = []
        offset = 0
        for revision, chunks in chunk_sets:
            end = offset + len(chunks)
            prepared.append((revision, chunks, all_vectors[offset:end]))
            offset = end

        with self._lock:
            valid: list[tuple[_DocumentRevision, list[str], list[list[float]]]] = []
            for item in prepared:
                revision = item[0]
                if revision.absolute_path is not None:
                    try:
                        stat = revision.absolute_path.stat()
                    except OSError:
                        continue
                    if stat.st_size != revision.size or stat.st_mtime_ns != revision.mtime_ns:
                        continue
                valid.append(item)

            paths = [item[0].path for item in valid]
            self._delete_paths(paths, save_manifest=False)
            rows: list[dict] = []
            result: dict[str, int] = {}
            for revision, chunks, vectors in valid:
                result[revision.path] = len(chunks)
                rows.extend(
                    {
                        "chunk_id": f"{revision.path}::{index}",
                        "path": revision.path,
                        "title": revision.title,
                        "text": chunk,
                        "content_hash": revision.digest,
                        "vector": vector,
                    }
                    for index, (chunk, vector) in enumerate(zip(chunks, vectors))
                )
                self._manifest[revision.path] = {
                    "size": revision.size,
                    "mtime_ns": revision.mtime_ns,
                    "sha256": revision.digest,
                }
            if rows:
                self._table.add(rows)
            if save_manifest:
                self._save_manifest()
            return result

    def sync_workspace(self, root: Path | None = None) -> dict[str, int]:
        """Reconcile documents in small batches and checkpoint every batch."""
        if root is None:
            from tlb_agent.core.settings import AgentSettings

            root = Path(AgentSettings().tlb_vault_path).resolve()
        files = list(_workspace_files(root))
        seen: set[str] = set()
        pending: list[_DocumentRevision] = []
        pending_chunks = 0
        indexed = 0
        deleted = 0

        with self._lock:
            self._status.update(state="running", total_files=len(files), error=None)

        def flush() -> None:
            nonlocal pending, pending_chunks, indexed
            if not pending:
                return
            indexed += len(self._replace_documents(pending, save_manifest=True))
            pending = []
            pending_chunks = 0
            with self._lock:
                self._status["indexed_files"] = indexed

        for position, file_path in enumerate(files, 1):
            relative = file_path.relative_to(root).as_posix()
            seen.add(relative)
            stat = file_path.stat()
            with self._lock:
                previous = self._manifest.get(relative)
            if (
                previous
                and previous.get("size") == stat.st_size
                and previous.get("mtime_ns") == stat.st_mtime_ns
            ):
                with self._lock:
                    self._status["processed_files"] = position
                continue
            try:
                content = _extract_document_text(file_path)
            except UnicodeDecodeError:
                if previous:
                    with self._lock:
                        self._delete_paths([relative], save_manifest=True)
                    deleted += 1
                with self._lock:
                    self._status["processed_files"] = position
                continue
            except Exception:
                # A corrupt/temporarily unavailable rich document should not
                # abort the entire background build or erase a good old row.
                with self._lock:
                    self._status["processed_files"] = position
                continue
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            if previous and previous.get("sha256") == digest:
                with self._lock:
                    self._manifest[relative] = {
                        "size": stat.st_size,
                        "mtime_ns": stat.st_mtime_ns,
                        "sha256": digest,
                    }
                    self._save_manifest()
            else:
                chunk_count = min(
                    len(_chunk_text(content)),
                    _MAX_CHUNKS_PER_DOCUMENT,
                )
                pending.append(
                    _DocumentRevision(
                        path=relative,
                        title=file_path.name,
                        content=content,
                        digest=digest,
                        size=stat.st_size,
                        mtime_ns=stat.st_mtime_ns,
                        absolute_path=file_path,
                    )
                )
                pending_chunks += chunk_count
            if (
                len(pending) >= _SYNC_BATCH_FILES
                or pending_chunks >= _SYNC_BATCH_CHUNKS
            ):
                flush()
            with self._lock:
                self._status["processed_files"] = position

        flush()
        with self._lock:
            stale = sorted(set(self._manifest) - seen)
            if stale:
                self._delete_paths(stale, save_manifest=True)
                deleted += len(stale)
            else:
                self._save_manifest()
            self._status.update(
                state="ready",
                processed_files=len(files),
                indexed_files=indexed,
                deleted_files=deleted,
                error=None,
            )
        return {"indexed": indexed, "deleted": deleted, "total": len(seen)}

    def search(self, query: str, k: int = 5, *, sync: bool = False, background_sync: bool = True) -> list[dict]:
        """Search the available projection; workspace sync runs in background."""
        if sync:
            self.sync_workspace()
        elif background_sync:
            self.ensure_background_sync()
        with self._lock:
            if self._table.count_rows() == 0:
                return []
        query_vector = self._embed([query])[0]
        with self._lock:
            rows = self._table.search(query_vector).limit(k).to_list()
        return [
            {
                "path": row["path"],
                "note_id": row["path"],
                "title": row["title"],
                "text": row["text"],
                "distance": row.get("_distance"),
            }
            for row in rows
        ]


NoteIndex = WorkspaceSemanticIndex


def _extension(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def _is_semantic_document(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        extension = _extension(path)
        limit = (
            _MAX_RICH_DOCUMENT_BYTES
            if extension in _RICH_DOCUMENT_EXTS
            else _MAX_PLAIN_TEXT_BYTES
        )
        return extension in _SEMANTIC_EXTS and path.stat().st_size <= limit
    except OSError:
        return False


_is_text_file = _is_semantic_document


def _is_indexable_relative_path(value: str) -> bool:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        return False
    if any(
        part in _IGNORED_DIRS or part.startswith(".")
        for part in path.parts[:-1]
    ):
        return False
    return _extension(path) in _SEMANTIC_EXTS


def _workspace_files(root: Path):
    for path in sorted(root.rglob("*")):
        try:
            relative_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if any(
            part in _IGNORED_DIRS or part.startswith(".")
            for part in relative_parts[:-1]
        ):
            continue
        if _is_semantic_document(path):
            yield path


def _extract_document_text(path: Path) -> str:
    extension = _extension(path)
    if extension in _PLAIN_DOCUMENT_EXTS:
        content = path.read_text(encoding="utf-8")
        if extension in {"md", "markdown"} and _is_encrypted_markdown(content):
            return ""
        return content
    if extension == "pdf":
        from tlb_agent.tools.documents import extract_pdf_text

        return extract_pdf_text(str(path), with_page_markers=True)
    if extension == "docx":
        from tlb_agent.tools.documents import extract_word_markdown

        return extract_word_markdown(str(path))
    if extension == "pptx":
        from tlb_agent.tools.documents import extract_pptx_text

        return extract_pptx_text(str(path))
    raise ValueError(f"unsupported semantic document: {extension}")


def _is_encrypted_markdown(content: str) -> bool:
    if not content.startswith("---"):
        return False
    parts = content.split("---", 2)
    if len(parts) < 3:
        return False
    return any(
        line.strip().lower() == "encrypted: true"
        for line in parts[1].splitlines()
    )


def _chunk_text(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    paragraphs = [
        paragraph.strip()
        for paragraph in text.split("\n\n")
        if paragraph.strip()
    ]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(buffer) + len(paragraph) + 1 <= _CHUNK_SIZE:
            buffer = f"{buffer}\n{paragraph}" if buffer else paragraph
            continue
        if buffer:
            chunks.append(buffer)
            buffer = ""
        if len(paragraph) <= _CHUNK_SIZE:
            buffer = paragraph
        else:
            step = _CHUNK_SIZE - _CHUNK_OVERLAP
            for index in range(0, len(paragraph), step):
                chunks.append(paragraph[index : index + _CHUNK_SIZE])
    if buffer:
        chunks.append(buffer)
    return chunks
