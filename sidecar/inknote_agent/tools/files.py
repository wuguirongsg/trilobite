"""Vault 文件列举 / 读取 / 搜索 / 写入（写入走 Rust host）。"""

from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from inknote_agent.tools.notes import (
    DEFAULT_READ_LIMIT,
    MAX_READ_LIMIT,
    apply_insert,
    apply_str_replace,
    build_outline,
    compute_hint_next_offset,
    format_read_result,
    slice_text,
)

MAX_TEXT_BYTES = 2 * 1024 * 1024
TEXT_EXTS = {
    "md", "markdown", "txt", "json", "jsonc", "yaml", "yml", "toml", "xml",
    "html", "css", "scss", "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "rs",
    "go", "java", "kt", "swift", "c", "h", "cpp", "hpp", "cs", "rb", "php",
    "sh", "bash", "zsh", "fish", "sql", "graphql", "vue", "svelte", "astro",
    "ini", "cfg", "conf", "env", "gitignore", "dockerignore", "editorconfig",
    "lock", "csv", "log", "r", "lua", "zig", "dart",
}


def _vault() -> Path:
    from inknote_agent.core.settings import AgentSettings

    raw = AgentSettings().inknote_vault_path
    if not raw:
        raise ValueError("vault path 未配置")
    return Path(raw).resolve()


def _safe(rel: str) -> Path:
    vault = _vault()
    if rel.strip() in {"", "."}:
        return vault
    if Path(rel).is_absolute() or ".." in Path(rel).parts or ".." in rel.replace("\\", "/").split("/"):
        raise ValueError("invalid path")
    target = (vault / rel).resolve()
    if not str(target).startswith(str(vault)):
        raise ValueError("path escapes vault")
    return target


def _is_text_name(name: str) -> bool:
    low = name.lower()
    if low.startswith(".") and "." not in low[1:]:
        return low[1:] in TEXT_EXTS
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    return ext in TEXT_EXTS


@tool
def list_dir(path: str = "") -> str:
    """列出 Vault 一层文件和目录（不递归）。

    path: 相对 Vault 根的目录，空或 . 表示根。返回每行 [file|dir] 相对路径。
    """
    try:
        vault = _vault()
        target = _safe(path)
        if not target.exists():
            return "not found"
        if not target.is_dir():
            return "不是目录"
        items = list(target.iterdir())
        items.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
        if not items:
            return "（空目录）"
        lines = []
        for item in items:
            kind = "dir" if item.is_dir() else "file"
            rel = item.relative_to(vault).as_posix()
            lines.append(f"[{kind}] {rel}")
        return "\n".join(lines)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"列举失败: {e}"


@tool
def read_file(
    path: str,
    offset: int = 0,
    limit: int = DEFAULT_READ_LIMIT,
    outline_only: bool = False,
) -> str:
    """读取 Vault 内 UTF-8 文本。默认分段 offset/limit（默认 8000，上限 12000）。

    长文看 has_more / next_offset。outline_only 仅对 Markdown 返回标题大纲。
    超大或非 UTF-8 请改用 read_pdf / read_word / read_excel / read_pptx。
    """
    try:
        target = _safe(path)
        if not target.exists():
            return "not found"
        if target.is_dir():
            return "is a directory"
        if not target.is_file():
            return "not a file"
        size = target.stat().st_size
        if size > MAX_TEXT_BYTES:
            return "too large：请改用 read_pdf / read_word 等文档工具或缩小范围"
        raw = target.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "not utf-8：请改用 read_pdf / read_word 等文档工具"
        if outline_only:
            if _is_text_name(target.name) and target.suffix.lower() in {".md", ".markdown"}:
                return format_read_result(
                    {
                        "content": "",
                        "offset": 0,
                        "next_offset": 0,
                        "total_chars": len(text),
                        "has_more": False,
                        "truncated": False,
                    },
                    outline=build_outline(text),
                )
            return "无大纲"
        if limit > MAX_READ_LIMIT:
            return f"limit exceeds max {MAX_READ_LIMIT}"
        return format_read_result(slice_text(text, offset, limit))
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"读取失败: {e}"


@tool
def search_files(query: str, folder: str = "", case_sensitive: bool = False) -> str:
    """在 Vault 文本文件中做关键词搜索（不限 .md），返回路径、行号和前后各 1 行。"""
    try:
        import re

        vault = _vault()
        base = _safe(folder) if folder else vault
        if not base.exists() or not base.is_dir():
            return "not found"
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(re.escape(query), flags)
        results: list[str] = []
        for path in sorted(base.rglob("*")):
            if not path.is_file() or not _is_text_name(path.name):
                continue
            if path.stat().st_size > MAX_TEXT_BYTES:
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except Exception:
                continue
            for i, line in enumerate(lines):
                if pattern.search(line):
                    rel = path.relative_to(vault).as_posix()
                    ctx_start = max(0, i - 1)
                    ctx_end = min(len(lines), i + 2)
                    ctx = "\n".join(
                        f"  {'>' if j == i else ' '} L{j+1}: {lines[j]}"
                        for j in range(ctx_start, ctx_end)
                    )
                    results.append(f"[{rel}]\n{ctx}")
                    if len(results) >= 50:
                        break
            if len(results) >= 50:
                break
        if not results:
            return f"没有找到包含「{query}」的文件。"
        return f"搜索「{query}」，共找到 {len(results)} 处匹配：\n\n" + "\n\n".join(results)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"搜索失败: {e}"
