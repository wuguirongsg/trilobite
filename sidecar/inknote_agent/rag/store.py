"""Project-scoped semantic index for safe UTF-8 workspace files.

The LanceDB data is a rebuildable projection stored outside the user's
workspace at ``~/.trilobite/projects/{project_id}/retrieval/vector-v1``.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Optional

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_VECTOR_DIM = 512
_TABLE = "workspace_chunks_v1"
_CHUNK_SIZE = 500
_CHUNK_OVERLAP = 80
_MAX_TEXT_BYTES = 2 * 1024 * 1024
_TEXT_EXTS = {
    "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
    "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py",
    "rs", "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb",
    "php", "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte",
    "astro", "ini", "cfg", "conf", "gitignore", "dockerignore", "editorconfig",
    "lock", "csv", "log", "r", "lua", "zig", "dart",
}
_IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".idea", ".vscode", ".trash", "node_modules",
    "target", "build", "dist", "coverage", "__pycache__", ".venv", "venv",
}


class WorkspaceSemanticIndex:
    """LanceDB vector projection plus a small file-fingerprint manifest."""

    _instance: Optional["WorkspaceSemanticIndex"] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        import lancedb
        import pyarrow as pa
        from fastembed import TextEmbedding

        from inknote_agent.core.paths import project_dir

        db_dir = project_dir() / "retrieval" / "vector-v1"
        db_dir.mkdir(parents=True, exist_ok=True)
        self._manifest_path = db_dir / "manifest.json"
        self._manifest = self._load_manifest()
        self._lock = threading.RLock()
        self._embedder = TextEmbedding(model_name=_MODEL_NAME)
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
        if _TABLE in self._db.table_names():
            self._table = self._db.open_table(_TABLE)
        else:
            self._table = self._db.create_table(_TABLE, schema=schema)

    @classmethod
    def get(cls) -> "WorkspaceSemanticIndex":
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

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
        return [vector.tolist() for vector in self._embedder.embed(texts)]

    def index_document(
        self,
        path: str,
        title: str,
        content: str,
        *,
        content_hash: str | None = None,
        save_manifest: bool = True,
    ) -> int:
        """Replace every vector chunk for one workspace-relative path."""
        normalized = path.replace("\\", "/").lstrip("/")
        if not _is_indexable_relative_path(normalized):
            self.delete_document(normalized)
            return 0
        digest = content_hash or hashlib.sha256(content.encode("utf-8")).hexdigest()
        with self._lock:
            self.delete_document(normalized, save_manifest=False)
            chunks = _chunk_text(content)
            if chunks:
                vectors = self._embed([f"{normalized}\n{title}\n{chunk}" for chunk in chunks])
                self._table.add(
                    [
                        {
                            "chunk_id": f"{normalized}::{index}",
                            "path": normalized,
                            "title": title,
                            "text": chunk,
                            "content_hash": digest,
                            "vector": vector,
                        }
                        for index, (chunk, vector) in enumerate(zip(chunks, vectors))
                    ]
                )
                self._manifest[normalized] = {"sha256": digest}
            if save_manifest:
                self._save_manifest()
            return len(chunks)

    def index_note(self, note_id: str, title: str, content: str) -> int:
        """Compatibility entry point for the legacy ``/index/note`` route."""
        return self.index_document(note_id, title, content)

    def delete_document(self, path: str, *, save_manifest: bool = True) -> None:
        normalized = path.replace("\\", "/").lstrip("/")
        escaped = normalized.replace("'", "''")
        with self._lock:
            self._table.delete(f"path = '{escaped}'")
            self._manifest.pop(normalized, None)
            if save_manifest:
                self._save_manifest()

    def delete_note(self, note_id: str) -> None:
        self.delete_document(note_id)

    def sync_workspace(self, root: Path | None = None) -> dict[str, int]:
        """Incrementally reconcile external edits, additions, and deletions."""
        if root is None:
            from inknote_agent.core.settings import AgentSettings

            root = Path(AgentSettings().inknote_vault_path).resolve()
        seen: set[str] = set()
        indexed = 0
        deleted = 0
        with self._lock:
            for file_path in _workspace_files(root):
                relative = file_path.relative_to(root).as_posix()
                seen.add(relative)
                stat = file_path.stat()
                previous = self._manifest.get(relative)
                if previous and previous.get("size") == stat.st_size and previous.get("mtime_ns") == stat.st_mtime_ns:
                    continue
                try:
                    content = file_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    if previous:
                        self.delete_document(relative, save_manifest=False)
                        deleted += 1
                    continue
                digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
                if not previous or previous.get("sha256") != digest:
                    self.index_document(
                        relative,
                        file_path.name,
                        content,
                        content_hash=digest,
                        save_manifest=False,
                    )
                    indexed += 1
                self._manifest[relative] = {
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "sha256": digest,
                }
            for stale in set(self._manifest) - seen:
                self.delete_document(stale, save_manifest=False)
                deleted += 1
            self._save_manifest()
        return {"indexed": indexed, "deleted": deleted, "total": len(seen)}

    def search(self, query: str, k: int = 5, *, sync: bool = True) -> list[dict]:
        if sync:
            self.sync_workspace()
        with self._lock:
            if self._table.count_rows() == 0:
                return []
            query_vector = self._embed([query])[0]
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


# Temporary import compatibility for older callers/tests.
NoteIndex = WorkspaceSemanticIndex


def _is_text_file(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_TEXT_BYTES:
            return False
    except OSError:
        return False
    lower = path.name.lower()
    if lower == ".env" or lower.startswith(".env."):
        return False
    if lower.startswith(".") and "." not in lower[1:]:
        extension = lower[1:]
    else:
        extension = lower.rsplit(".", 1)[-1] if "." in lower else ""
    return extension in _TEXT_EXTS


def _is_indexable_relative_path(value: str) -> bool:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        return False
    if any(part in _IGNORED_DIRS or part.startswith(".") for part in path.parts[:-1]):
        return False
    lower = path.name.lower()
    if lower == ".env" or lower.startswith(".env."):
        return False
    if lower.startswith(".") and "." not in lower[1:]:
        extension = lower[1:]
    else:
        extension = lower.rsplit(".", 1)[-1] if "." in lower else ""
    return extension in _TEXT_EXTS


def _workspace_files(root: Path):
    for path in sorted(root.rglob("*")):
        try:
            relative_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if any(part in _IGNORED_DIRS or part.startswith(".") for part in relative_parts[:-1]):
            continue
        if _is_text_file(path):
            yield path


def _chunk_text(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    paragraphs = [paragraph.strip() for paragraph in text.split("\n\n") if paragraph.strip()]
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
