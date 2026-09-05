"""Kiwix ZIM 本地知识库（只读外部归档）。

注册表落在应用数据目录的 `zim-library.json`（全局配置，不随 vault 切换丢失）；
旧版 per-vault 路径 `{vault}/.inknote/agent-scratch/zim-library.json` 会在首次
启动时自动迁移合并。ZIM 文件本身不拷贝进 vault，仅记录绝对路径引用。
检索优先使用 ZIM 内置 Xapian 全文索引（has_fulltext_index）。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional
from urllib.parse import quote, unquote

from inknote_agent.core.settings import AgentSettings

_REGISTRY_NAME = "zim-library.json"
_MAX_REDIRECTS = 8


@dataclass
class ZimBook:
    book_id: str
    file_path: str
    title: str
    language: str
    article_count: int
    main_entry_path: str
    has_fulltext_index: bool


class _PlainTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text:
            self._parts.append(text)

    def get_text(self) -> str:
        return " ".join(self._parts)


def _coerce_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\-]+", "-", name.lower()).strip("-")
    return slug[:40] or "zim"


def _make_book_id(file_path: str) -> str:
    stem = Path(file_path).stem
    short_hash = hashlib.sha256(file_path.encode()).hexdigest()[:8]
    return f"{_slugify(stem)}-{short_hash}"


def _html_to_plain_text(html: str) -> str:
    extractor = _PlainTextExtractor()
    try:
        extractor.feed(html)
    except Exception:
        pass
    text = extractor.get_text()
    if not text:
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text).strip()
    return text


def _read_metadata(archive) -> tuple[str, str]:
    title = ""
    language = ""
    try:
        title = _coerce_text(archive.get_metadata("Title"))
    except Exception:
        pass
    try:
        language = _coerce_text(archive.get_metadata("Language"))
    except Exception:
        pass
    if not title:
        title = Path(archive.filename).stem
    return title, language


def _normalize_zim_path(path: str | bytes) -> str:
    return _coerce_text(path).strip().lstrip("/")


def _entry_path_candidates(path: str) -> list[str]:
    normalized = _normalize_zim_path(path)
    decoded = _normalize_zim_path(unquote(normalized))
    encoded = quote(decoded, safe="/:_-.()")
    bases: list[str] = []
    for value in [normalized, decoded, encoded]:
        if value and value not in bases:
            bases.append(value)

    candidates: list[str] = []
    for base in bases:
        variants = [base]
        if "/" not in base:
            variants.extend([f"C/{base}", f"A/{base}", f"-/{base}"])
        elif len(base) > 2 and base[1] == "/":
            variants.append(base[2:])
        for variant in variants:
            if variant and variant not in candidates:
                candidates.append(variant)
    return candidates


def _resolve_entry(archive, path: str):
    """按 path 定位 Entry；main_entry 与跨命名空间路径做兼容。"""
    path = _normalize_zim_path(path)
    if not path:
        raise KeyError("Cannot find entry")

    entry = None
    if archive.has_main_entry and _normalize_zim_path(archive.main_entry.path) == path:
        entry = archive.main_entry
    else:
        # 旧版 ZIM、URL 编码差异、跨命名空间 bookmark 路径兼容
        for candidate in _entry_path_candidates(path):
            if archive.has_entry_by_path(candidate):
                entry = archive.get_entry_by_path(candidate)
                break

    if entry is None:
        raise KeyError(f"Cannot find entry: {path}")

    for _ in range(_MAX_REDIRECTS):
        if not entry.is_redirect:
            return entry
        entry = entry.get_redirect_entry()
    raise ValueError(f"redirect loop for path: {path}")


def _inject_html_base(content: bytes, book_id: str, entry_path: str) -> bytes:
    """为 iframe 内相对链接注入 <base href>，指向当前条目的 sidecar URL 目录。"""
    html = content.decode("utf-8", errors="replace")
    if re.search(r"<base\s", html, re.I):
        return content

    normalized = _normalize_zim_path(entry_path)
    prefix = normalized.rsplit("/", 1)[0] if "/" in normalized else ""
    base_path = f"/zim/books/{book_id}/content/{prefix}/" if prefix else f"/zim/books/{book_id}/content/"
    base_tag = f'<base href="{base_path}">'

    if re.search(r"<head[^>]*>", html, re.I):
        html = re.sub(r"(<head[^>]*>)", rf"\1{base_tag}", html, count=1, flags=re.I)
    else:
        html = base_tag + html
    return html.encode("utf-8")


class ZimLibrary:
    """ZIM 书目注册表 + Archive 缓存（sidecar 进程内单例）。"""

    _instance: Optional["ZimLibrary"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._books: dict[str, ZimBook] = {}
        self._archives: dict[str, object] = {}
        self._registry_path = self._resolve_registry_path()
        self._load_registry()
        self._migrate_legacy_registries()

    @classmethod
    def get(cls) -> "ZimLibrary":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @staticmethod
    def _resolve_registry_path() -> Path:
        settings = AgentSettings()
        if settings.inknote_app_data_dir:
            app_data = Path(settings.inknote_app_data_dir)
            app_data.mkdir(parents=True, exist_ok=True)
            return app_data / _REGISTRY_NAME

        # 兼容旧版：未注入 app data 目录时仍落在当前 vault
        vault = Path(settings.inknote_vault_path or ".")
        scratch = vault / ".inknote" / "agent-scratch"
        scratch.mkdir(parents=True, exist_ok=True)
        return scratch / _REGISTRY_NAME

    @staticmethod
    def _legacy_registry_paths() -> list[Path]:
        settings = AgentSettings()
        paths: list[Path] = []
        seen: set[str] = set()

        def add(path: Path) -> None:
            key = str(path)
            if key not in seen:
                seen.add(key)
                paths.append(path)

        if settings.inknote_app_data_dir:
            vaults_cfg = Path(settings.inknote_app_data_dir) / "vaults.json"
            if vaults_cfg.is_file():
                try:
                    raw = json.loads(vaults_cfg.read_text(encoding="utf-8"))
                    for item in raw.get("vaults", []):
                        vault_path = item.get("path")
                        if vault_path:
                            add(
                                Path(vault_path)
                                / ".inknote"
                                / "agent-scratch"
                                / _REGISTRY_NAME
                            )
                except Exception:
                    pass

        if settings.inknote_vault_path:
            add(
                Path(settings.inknote_vault_path)
                / ".inknote"
                / "agent-scratch"
                / _REGISTRY_NAME
            )
        return paths

    def _merge_registry_file(self, path: Path) -> None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in raw.get("books", []):
            try:
                book = ZimBook(**item)
            except Exception:
                continue
            if book.book_id not in self._books:
                self._books[book.book_id] = book

    def _migrate_legacy_registries(self) -> None:
        if self._registry_path.parent.name == "agent-scratch":
            return
        if self._books:
            return
        for legacy in self._legacy_registry_paths():
            if legacy.is_file() and legacy.resolve() != self._registry_path.resolve():
                self._merge_registry_file(legacy)
        if self._books:
            self._save_registry()

    def _load_registry(self) -> None:
        if not self._registry_path.is_file():
            return
        try:
            raw = json.loads(self._registry_path.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in raw.get("books", []):
            try:
                book = ZimBook(**item)
            except Exception:
                continue
            self._books[book.book_id] = book

    @staticmethod
    def _book_payload(book: ZimBook) -> dict:
        return {
            "book_id": book.book_id,
            "file_path": book.file_path,
            "title": _coerce_text(book.title),
            "language": _coerce_text(book.language),
            "article_count": book.article_count,
            "main_entry_path": _coerce_text(book.main_entry_path),
            "has_fulltext_index": book.has_fulltext_index,
        }

    def _save_registry(self) -> None:
        payload = {"books": [self._book_payload(book) for book in self._books.values()]}
        self._registry_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._registry_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(self._registry_path)

    def list_books(self) -> list[ZimBook]:
        return list(self._books.values())

    def get_book(self, book_id: str) -> Optional[ZimBook]:
        return self._books.get(book_id)

    def add_book(self, file_path: str) -> ZimBook:
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"ZIM file not found: {path}")
        if path.suffix.lower() != ".zim":
            raise ValueError("file must have .zim extension")

        from libzim.reader import Archive

        archive = Archive(str(path))
        title, language = _read_metadata(archive)
        main_entry_path = ""
        if archive.has_main_entry:
            main_entry_path = _coerce_text(archive.main_entry.path)

        book_id = _make_book_id(str(path))
        for existing in self._books.values():
            if Path(existing.file_path).resolve() == path:
                raise ValueError(f"ZIM already registered: {existing.title}")

        book = ZimBook(
            book_id=book_id,
            file_path=str(path),
            title=title,
            language=language,
            article_count=int(archive.article_count),
            main_entry_path=main_entry_path,
            has_fulltext_index=bool(archive.has_fulltext_index),
        )
        self._books[book_id] = book
        self._archives[book_id] = archive
        self._save_registry()
        return book

    def remove_book(self, book_id: str) -> bool:
        if book_id not in self._books:
            return False
        del self._books[book_id]
        self._archives.pop(book_id, None)
        self._save_registry()
        return True

    def get_archive(self, book_id: str):
        if book_id in self._archives:
            return self._archives[book_id]

        book = self._books.get(book_id)
        if book is None:
            raise KeyError(f"unknown book_id: {book_id}")

        from libzim.reader import Archive

        archive = Archive(book.file_path)
        self._archives[book_id] = archive
        return archive

    def search(
        self,
        query: str,
        book_id: str | None = None,
        k: int = 5,
    ) -> list[dict]:
        query = (query or "").strip()
        if not query:
            return []

        books = [self._books[book_id]] if book_id else list(self._books.values())
        hits: list[dict] = []

        for book in books:
            if not book.has_fulltext_index:
                continue
            archive = self.get_archive(book.book_id)
            book_hits = self._search_archive(archive, book, query, k)
            hits.extend(book_hits)

        hits.sort(key=lambda item: item.get("score", 0), reverse=True)
        return hits[:k]

    def _search_archive(self, archive, book: ZimBook, query: str, k: int) -> list[dict]:
        from libzim.search import Query, Searcher

        searcher = Searcher(archive)
        search = searcher.search(Query().set_query(query))
        estimated = int(search.getEstimatedMatches())
        if estimated <= 0:
            return []

        fetch_count = min(max(k, 5), estimated)
        results: list[dict] = []
        for index, path in enumerate(search.getResults(0, fetch_count)):
            try:
                entry = _resolve_entry(archive, path)
            except Exception:
                continue
            results.append(
                {
                    "book_id": book.book_id,
                    "book_title": book.title,
                    "path": _coerce_text(entry.path),
                    "title": _coerce_text(entry.title),
                    "snippet": _coerce_text(entry.title),
                    "score": fetch_count - index,
                }
            )
        return results

    def get_entry_content(self, book_id: str, path: str) -> tuple[bytes, str]:
        archive = self.get_archive(book_id)
        entry = _resolve_entry(archive, path)
        item = entry.get_item()
        content = bytes(item.content)
        mimetype = item.mimetype or "application/octet-stream"
        if "html" in mimetype:
            content = _inject_html_base(content, book_id, entry.path)
        return content, mimetype

    def get_entry_text(self, book_id: str, path: str, max_chars: int = 8000) -> str:
        content, mimetype = self.get_entry_content(book_id, path)
        if mimetype.startswith("text/") or "html" in mimetype:
            text = content.decode("utf-8", errors="replace")
            if "html" in mimetype:
                text = _html_to_plain_text(text)
            return text[:max_chars]
        return f"[binary content: {mimetype}, {len(content)} bytes]"

    def get_entry_article(self, book_id: str, path: str, max_chars: int = 20000) -> dict:
        archive = self.get_archive(book_id)
        entry = _resolve_entry(archive, path)
        item = entry.get_item()
        content = bytes(item.content)
        mimetype = item.mimetype or "application/octet-stream"
        if mimetype.startswith("text/") or "html" in mimetype:
            text = content.decode("utf-8", errors="replace")
            if "html" in mimetype:
                text = _html_to_plain_text(text)
        else:
            text = f"[binary content: {mimetype}, {len(content)} bytes]"
        entry_path = _coerce_text(entry.path)
        entry_title = _coerce_text(entry.title) or entry_path
        return {
            "book_id": book_id,
            "path": entry_path,
            "title": entry_title,
            "text": text[:max_chars],
            "mimetype": _coerce_text(mimetype),
        }
