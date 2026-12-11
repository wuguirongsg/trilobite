"""Vault 文件列举 / 读取 / 搜索 / 写入（写入走 Rust host）。"""

from __future__ import annotations

import codecs
import hashlib
import os
import re
from pathlib import Path

from langchain_core.tools import tool

from tlb_agent.core import host_client
from tlb_agent.core.path_boundary import path_within, resolve_in_root
from tlb_agent.tools import file_diff_channel
from tlb_agent.tools.file_diff import build_cover_summary, build_diff
from tlb_agent.tools.text_encoding import decode_text
from tlb_agent.tools.notes import (
    DEFAULT_READ_LIMIT,
    MAX_READ_LIMIT,
    build_outline,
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
    "lock", "csv", "log", "r", "lua", "zig", "dart", "ps1", "bat", "cmd", "psm1", "psd1",
}

# read_image 支持的格式；此集合与 vision.SUPPORTED_IMAGE_EXTS 必须一致，
# 否则 read_file 给出的 read_image 指引会与实际能力矛盾。
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def _vault() -> Path:
    """当前 run 的工作区根（REQ-61）。

    绑定对话 → 绑定项目的工作区；未绑定对话 → 应用级草稿根；无 run → 进程 vault。
    """
    from tlb_agent.core import workspace_context

    return workspace_context.workspace_root()


def _safe(rel: str) -> Path:
    vault = _vault()
    if rel.strip() in {"", "."}:
        return vault
    return resolve_in_root(rel, vault)


def _safe_any(path: str) -> Path:
    """读取路径解析：相对路径相对当前 run 的工作区根；绝对路径允许落在可信工作根内。

    与 ``_safe`` 的区别：作用域从「单一工作区根前缀」扩展为「工作区根 ∪ 生效可信根」。
    相对路径语义保持不变；可信根外的路径仍被拒（REQ-26）。
    """
    from tlb_agent.core import trusted_roots

    vault = _vault()
    raw = (path or "").strip()
    if raw in {"", "."}:
        return vault
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        target = candidate.resolve()
        if path_within(target, vault):
            return target
        if trusted_roots.path_in_roots(str(target)):
            return target
        raise ValueError("path outside vault and trusted roots")
    return _safe(raw)


def _within(path: Path, root: Path) -> bool:
    """判断 path 是否等于 root 或位于 root 之下（均为已解析的绝对路径）。"""
    return path_within(path, root)


def _write_scoped(*, path: str, content: str, target: Path) -> dict:
    """写入路由（REQ-61 / REQ-62 / REQ-27）。

    1. 目标在**本次 run 的绑定项目工作区**内 → 走 /workspace/write 并带 project_id：
       Host 按该项目根写入，并把派生索引写进**该项目的桶**（REQ-62，不再是外部写）；
    2. 目标在**宿主进程 vault** 内 → 走 /workspace/write（原命令路径，会索引）；
    3. 否则（未绑定对话的应用级草稿根、可信根）→ /workspace/write-scoped，并把该根作为
       显式可写根交给 Host（外部写入不索引）；
    4. 其余情况沿用可信根判定（REQ-26/27）：仅可写信根内允许，否则拒绝。
    """
    from tlb_agent.core import trusted_roots, workspace_context

    from tlb_agent.core.companion_goal_phases import current_execution
    from tlb_agent.core.companion_goal_policy import current_action_id
    if current_execution() is not None:
        action_id = current_action_id()
        if not action_id:
            raise ValueError("goal_action_broker_required")
        return host_client.write_companion_goal_file(action_id, content)

    resolved = target.resolve()
    run = workspace_context.current()
    process_vault = workspace_context.process_vault_root()
    if run is not None and run.bound and _within(resolved, run.root):
        relative = resolved.relative_to(run.root).as_posix()
        return host_client.write_workspace_file(
            path=relative, content=content, project_id=run.project_id
        )
    if process_vault is not None and _within(resolved, process_vault):
        return host_client.write_workspace_file(path=path, content=content)

    roots = [
        {"path": r.path, "scope": r.scope}
        for r in trusted_roots.active_roots()
        if r.scope == "rw"
    ]
    run_root = workspace_context.workspace_root_or_none()
    if run_root is not None and _within(resolved, run_root):
        roots.append({"path": str(run_root), "scope": "rw"})
    elif not trusted_roots.path_writable(str(resolved)):
        raise ValueError("target trusted root is read-only or not trusted")

    saved = host_client.write_workspace_file_scoped(
        path=str(resolved), content=content, trusted_roots=roots
    )
    saved.setdefault("path", str(resolved))
    return saved


def _verify_write(saved: dict, *, content: str, target: Path) -> str | None:
    """写入后核对落盘结果。

    Host 写通道可能把内容解析到另一个工作区根却仍返回成功；工具若只管拼
    ``updated=true``，就会声称写入而实际没落盘。这里读回目标文件逐字节比对
    ——只比长度不够，等长替换会漏过去。
    """
    expected = content.encode("utf-8")
    try:
        actual = target.read_bytes() if target.exists() else None
    except OSError:
        actual = None
    if actual == expected:
        return None
    if actual is None:
        detail = "目标文件不存在"
    elif len(actual) == len(expected):
        detail = f"{len(actual)} 字节但内容与预期不一致"
    else:
        detail = f"{len(actual)} 字节，应为 {len(expected)} 字节"
    reported = saved.get("path") or "(Host 未返回路径)"
    return (
        f"写入校验失败：{target} {detail}；Host 报告写入 {reported}。"
        "内容未落到目标文件，请勿假定已生效。"
    )


def _is_text_name(name: str) -> bool:
    low = name.lower()
    if low.startswith(".") and "." not in low[1:]:
        return low[1:] in TEXT_EXTS
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    return ext in TEXT_EXTS


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _normalize_hash(value: str) -> str:
    return (value or "").strip().removeprefix("sha256:").lower()


def _decode_edit_text(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("not utf-8：拒绝覆盖其他编码，请先显式转换编码后重试。") from error
    if "\x00" in text:
        raise ValueError("not utf-8 text：检测到 NUL/其他编码或二进制内容，拒绝编辑。")
    return text


def _line_ending(text: str, fallback: str = "\n") -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    if not (crlf or lf):
        return fallback
    if crlf == lf:
        first = text.index("\n")
        return "\r\n" if first > 0 and text[first - 1] == "\r" else "\n"
    return "\r\n" if crlf > lf else "\n"


def _with_line_ending(text: str, ending: str) -> str:
    return text.replace("\r\n", "\n").replace("\n", ending)


def _text_matches(body: str, needle: str, label: str, *, replace_all: bool = False):
    if not needle:
        raise ValueError(f"{label} must be non-empty")
    # Match LF parameters against either LF or CRLF without normalizing the file.
    parts = needle.replace("\r\n", "\n").split("\n")
    pattern = re.compile(r"\r?\n".join(re.escape(part) for part in parts))
    count = sum(1 for _ in pattern.finditer(body))
    if count == 0:
        raise ValueError(f"{label} not found")
    if count > 1 and not replace_all:
        remedy = "widen context or set replace_all" if label == "old_str" else "widen unique anchor"
        raise ValueError(f"{label} matched {count}>1 times; {remedy}")
    return pattern, count


_MODE_ALIASES = {
    "str_replace": "str_replace",
    "strreplace": "str_replace",
    "str-replace": "str_replace",
    "replace_str": "str_replace",
    "substitute": "str_replace",
    "替换": "str_replace",
    "局部替换": "str_replace",
    "append": "append",
    "追加": "append",
    "append_to_file": "append",
    "insert": "insert",
    "插入": "insert",
    "replace": "replace",
    "overwrite": "replace",
    "覆盖": "replace",
    "重写": "replace",
}
_MODE_LIST = "str_replace|append|insert|replace"


def _normalize_mode(mode: str) -> str:
    """把常见写法（大小写/空格/中文别名）归一为四种 mode；不认识返回空串。"""
    raw = (mode or "").strip().lower()
    return _MODE_ALIASES.get(raw) or _MODE_ALIASES.get(raw.replace(" ", "_")) or ""


_DESTRUCTIVE_MIN_CHARS = 4000
_DESTRUCTIVE_SHRINK_RATIO = 0.25
_DESTRUCTIVE_HINT = "改用 mode=str_replace 做精确局部替换，"


def _guard_destructive(old_text: str, new_text: str, *, force: bool) -> str | None:
    """拦截几乎必然是误操作的整文件覆盖：清空、或大幅缩减。放行返回 None。"""
    if force:
        return None
    old_len = len(old_text.removeprefix("\ufeff"))
    new_len = len(new_text.removeprefix("\ufeff"))
    if old_len > 0 and new_len == 0:
        return (
            f"拒绝写入：新内容为空，会清空原文件（{old_len} 字符）。"
            "若你想做局部替换，请使用 mode='str_replace' + old_str/new_str（edit_file 默认已是此模式）；"
            f"若确需清空文件，请传 force=true。"
        )
    if old_len >= _DESTRUCTIVE_MIN_CHARS and new_len < old_len * _DESTRUCTIVE_SHRINK_RATIO:
        return (
            f"拒绝写入：新内容从 {old_len} 字符骤减到 {new_len} 字符，疑似误删。"
            f"{_DESTRUCTIVE_HINT}若确需大幅删除，请传 force=true。"
        )
    return None


_PRUNE_DIRS = frozenset({
    ".git", "node_modules", "target", ".venv", "venv", "dist", "build",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".next", ".turbo",
    ".idea", ".vscode", ".gradle", ".tox",
})


def _gitignore_spec(vault: Path):
    try:
        import pathspec
    except ImportError as exc:
        raise ValueError("搜索不可用：缺少 pathspec 依赖，请按 sidecar 锁文件恢复依赖后重试；不跳过 .gitignore。") from exc
    gitignore = vault / ".gitignore"
    if not gitignore.is_file():
        return None
    try:
        lines = gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    try:
        return pathspec.PathSpec.from_lines("gitignore", lines)
    except (KeyError, ValueError):
        return pathspec.PathSpec.from_lines("gitwildmatch", lines)


def _ignored(spec, rel_dir: str, name: str) -> bool:
    if spec is None:
        return False
    rel = name if rel_dir in (".", "") else f"{rel_dir.replace(os.sep, '/')}/{name}"
    try:
        return bool(spec.match_file(rel) or spec.match_file(rel + "/"))
    except Exception:
        return False


@tool
def list_dir(path: str = "") -> str:
    """列出 Vault 一层文件和目录（不递归）。

    path: 相对 Vault 根的目录，空或 . 表示根。返回每行 [file|dir] 相对路径。
    """
    try:
        vault = _vault()
        target = _safe_any(path)
        if not target.exists():
            return "not found"
        if not target.is_dir():
            return "不是目录"
        try:
            base = target.relative_to(vault)
        except ValueError:
            base = None
        items = list(target.iterdir())
        items.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
        if not items:
            return "（空目录）"
        lines = []
        for item in items:
            kind = "dir" if item.is_dir() else "file"
            rel = item.relative_to(vault).as_posix() if base is not None else item.resolve().as_posix()
            lines.append(f"[{kind}] {rel}")
        return "\n".join(lines)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"列举失败: {e}"


@tool
def read_file(
    path: str,
    offset: int = 1,
    limit: int = DEFAULT_READ_LIMIT,
    outline_only: bool = False,
    unit: str = "line",
    char_offset: int = 0,
    encoding: str = "auto",
) -> str:
    """读取工作区或可信根文本。默认按行分页（offset=起始行(1基), limit=行数）。

    encoding: auto 只识别 UTF-8/UTF-8 BOM/UTF-16 BOM；GBK/GB18030 或无 BOM UTF-16
      须显式指定 gbk/gb18030/utf-16-le/utf-16-be。不猜测坏字节；编辑仍只支持 UTF-8。

    unit="line"（默认）：offset 为 1 基行号（0 或 1 均表示文件头），limit 为行数。
      返回 meta 含 lines="起-止/总行数"、next_line；内容超字符预算时会截断并标 truncated_by_chars。
      char_offset 仅在 truncated_by_chars 续读时使用：传 offset=next_line, char_offset=next_char_offset，
      即可从该行内断点无缝续读，不重复、不遗漏。
    unit="char"：offset/limit 为字符语义（兼容旧调用）。
    长文看 has_more / next_line（或 unit=char 时的 next_offset）。outline_only 仅对 Markdown 返回标题大纲。
    二进制文档统一改用 read_document（按扩展名分派），图片改用 read_image。
    """
    try:
        target = _safe_any(path)
        if not target.exists():
            return "not found"
        if target.is_dir():
            return "is a directory"
        if not target.is_file():
            return "not a file"
        size = target.stat().st_size
        if size > MAX_TEXT_BYTES:
            return "too large：请改用 read_document 或缩小范围"
        raw = target.read_bytes()
        digest = _sha256(raw)
        try:
            text, used_encoding = decode_text(raw, encoding)
        except ValueError:
            # 图片按后缀直接给出工具指引，避免把 "解码失败" 当成编码问题排查。
            if target.suffix.lower() in IMAGE_EXTS:
                return "not utf-8：检测到图片文件，请改用 read_image 视觉工具进行识别"
            raise
        if outline_only:
            if _is_text_name(target.name) and target.suffix.lower() in {".md", ".markdown"}:
                outline_result = format_read_result(
                    {
                        "content": "",
                        "offset": 0,
                        "next_offset": 0,
                        "total_chars": len(text),
                        "has_more": False,
                        "truncated": False,
                        "unit": "char",
                    },
                    outline=build_outline(text),
                )
                return f"{outline_result}\ncontent_hash=sha256:{digest}\ntext_encoding={used_encoding}"
            return "无大纲"
        if unit == "char" and limit > MAX_READ_LIMIT:
            return f"limit exceeds max {MAX_READ_LIMIT}"
        body = format_read_result(
            slice_text(text, offset, limit, unit=unit, char_offset=char_offset)
        )
        return f"{body}\ncontent_hash=sha256:{digest}\ntext_encoding={used_encoding}"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"读取失败: {e}"


@tool
def search_files(
    query: str,
    folder: str = "",
    case_sensitive: bool = False,
    regex: bool = False,
    glob: str = "",
    limit: int = 50,
    encoding: str = "auto",
) -> str:
    """在 Vault 文本文件中搜索（遵守 .gitignore），返回 `路径:行号: 文本`。

    query: 关键词或正则（regex=True 时）
    folder: 相对 Vault 根的起始目录
    regex: 按正则解释 query（默认按字面量）
    glob: 文件名/相对路径 glob 过滤，如 "*.py"
    limit: 最多返回条数（默认 50，上限 200）
    encoding: 默认 auto 识别 UTF-8/UTF-16 BOM，GBK 等须显式指定；无法解码会报告跳过文件。
    """
    try:
        import fnmatch
        import re as _re

        vault = _vault()
        base = _safe_any(folder) if folder else vault
        if not base.exists() or not base.is_dir():
            return "not found"
        flags = 0 if case_sensitive else _re.IGNORECASE
        try:
            pattern = _re.compile(query if regex else _re.escape(query), flags)
        except _re.error as exc:
            return f"正则无效: {exc}"

        ignore_root = vault if path_within(base, vault) else base
        spec = _gitignore_spec(ignore_root)
        limit = max(1, min(limit, 200))
        from tlb_agent.core.companion_goal_phases import current_execution
        goal_scope = current_execution()
        max_scan = 1000 if goal_scope else 20000
        remaining_bytes = 8 * 1024 * 1024 if goal_scope else None
        def permitted_scan_path(candidate):
            if goal_scope is None:
                return True
            # The broker checked the base directory and policy prefixes. Every
            # descendant still needs secret/symlink checks before reading bytes.
            try:
                parts = candidate.resolve().relative_to(vault.resolve()).parts
            except ValueError:
                return False
            blocked = {".git", ".aws", ".ssh", ".codex", ".trilobite", ".trilobite-dev", "trilobite-chat", "companion-backups", "keychains"}
            return not any(p.lower() in blocked or p.lower() == ".env" or p.lower().startswith(".env.") for p in parts)
        results: list[str] = []
        scanned = 0
        skipped: list[str] = []
        base_is_vault = base.resolve() == vault
        for dirpath, dirnames, filenames in os.walk(base):
            rel_dir = os.path.relpath(dirpath, base)
            ignore_dir = os.path.relpath(dirpath, ignore_root)
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _PRUNE_DIRS and not _ignored(spec, ignore_dir, d)
                and path_within(Path(dirpath) / d, base) and permitted_scan_path(Path(dirpath) / d)
            )
            for name in sorted(filenames):
                if _ignored(spec, ignore_dir, name) or not _is_text_name(name):
                    continue
                if base_is_vault:
                    rel_posix = (name if rel_dir == "." else f"{rel_dir.replace(os.sep, '/')}/{name}")
                else:
                    rel_posix = (Path(dirpath) / name).resolve().as_posix()
                if glob and not (fnmatch.fnmatch(name, glob) or fnmatch.fnmatch(rel_posix, glob)):
                    continue
                path = Path(dirpath) / name
                try:
                    if not permitted_scan_path(path) or not path_within(path, base) or not path.is_file() or path.stat().st_size > MAX_TEXT_BYTES:
                        continue
                    raw = path.read_bytes()
                    if remaining_bytes is not None:
                        remaining_bytes -= len(raw)
                        if remaining_bytes < 0:
                            break
                    lines = decode_text(raw, encoding)[0].splitlines()
                except ValueError as exc:
                    if len(skipped) < 5:
                        skipped.append(f"{rel_posix}: {exc}")
                    continue
                except Exception:
                    continue
                scanned += 1
                for i, line in enumerate(lines):
                    if pattern.search(line):
                        results.append(f"{rel_posix}:{i + 1}: {line.strip()[:300]}")
                        if len(results) >= limit:
                            break
                if len(results) >= limit or scanned >= max_scan:
                    break
            if len(results) >= limit or scanned >= max_scan or (remaining_bytes is not None and remaining_bytes < 0):
                break
        diagnostics = "\n编码跳过（最多列出 5 项）：\n" + "\n".join(skipped) if skipped else ""
        bounded = "\n自主轮次扫描上限已到；这不是全项目覆盖结论，请缩小目录继续。" if scanned >= max_scan or (remaining_bytes is not None and remaining_bytes < 0) else ""
        if not results:
            return f"没有找到匹配「{query}」的内容。{diagnostics}{bounded}"
        header = f"搜索「{query}」，返回 {len(results)} 条"
        if len(results) >= limit:
            header += "（已达上限，可能被截断）"
        return header + "：\n" + "\n".join(results) + diagnostics + bounded
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"搜索失败: {e}"


@tool
def write_file(path: str, content: str, expected_hash: str = "", force: bool = False) -> str:
    """新建或整文件覆盖 Vault 文本文件。缺失父目录会一并创建。

    path: 相对 Vault 根。content: UTF-8 文本。不做 git / 索引。
    expected_hash: 覆盖已有文件时可选传入 read_file 返回的 content_hash；不一致则拒绝（stale_revision）。
    force: 仅当确需清空或大幅缩减已有文件时才传 true，否则这类覆盖会被拒绝。
    覆盖时保留已有 UTF-8 BOM；其他编码拒绝静默覆盖，须先显式转换。
    """
    try:
        target = _safe_any(path)
        old = ""
        bom = ""
        if target.exists() and target.is_file():
            raw = target.read_bytes()
            current = _sha256(raw)
            if expected_hash and _normalize_hash(expected_hash) != current:
                return (
                    f"stale_revision: 文件已被修改（当前 content_hash=sha256:{current}）。"
                    "请重新 read_file 后重试。"
                )
            old = _decode_edit_text(raw)
            bom = "\ufeff" if raw.startswith(codecs.BOM_UTF8) else ""
        refusal = _guard_destructive(old, content, force=force)
        if refusal:
            return refusal
        saved_content = bom + content.removeprefix("\ufeff") if bom else content
        saved = _write_scoped(path=path, content=saved_content, target=target)
        refusal = _verify_write(saved, content=saved_content, target=target)
        if refusal:
            return refusal
        created = bool(saved.get("created"))
        # 展示用 diff：只走 SSE display 通道，不进返回值、不进 LLM 上下文。
        if created or not old:
            display = build_cover_summary(content, created=created)
        else:
            display = build_diff(old, content)
        file_diff_channel.emit(path=saved.get("path", path), display=display)
        return (
            f"已写入：{saved.get('path', path)} created={str(created).lower()} "
            f"chars={len(content)} bytes_before={len(old)} delta={len(content) - len(old)}"
        )
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"写入失败: {e}"


@tool
def edit_file(
    path: str,
    content: str = "",
    mode: str = "str_replace",
    old_str: str = "",
    new_str: str = "",
    replace_all: bool = False,
    anchor: str = "",
    position: str = "after",
    expected_hash: str = "",
    force: bool = False,
) -> str:
    """编辑已存在的 Vault 文本文件。mode=str_replace|append|insert|replace。

    局部替换（默认）：mode=str_replace + old_str/new_str，无需显式传 mode。
    整段追加到末尾：mode=append + content（自动补一个空行分隔；old_str/new_str 会被拒绝）。
    在锚点处插入：mode=insert + anchor + content（anchor 须唯一匹配；position=before|after）。
    整文件覆盖：mode=replace + content（慎用；若同时传了 old_str/new_str 会被拒绝）。
    文件不存在时不要改用本工具创建，改用 write_file。
    mode 忽略大小写与首尾空白，并接受别名（Append / APPEND / 追加 / 插入 / 覆盖 等）。
    expected_hash: read_file 返回的 content_hash；传入后与当前文件不一致则拒绝（stale_revision）。
    返回值含 content_hash（按写入后的实际字节算），可直接用于下一次编辑，不必重新 read_file。
    force: 仅当确需清空或大幅缩减已有文件时才传 true，否则这类覆盖会被拒绝。
    LF/CRLF 的多行匹配兼容；局部编辑保留原换行与 UTF-8 BOM，其他编码拒绝静默覆盖。
    """
    try:
        target = _safe_any(path)
        if not target.exists() or not target.is_file():
            return "文件不存在，请用 write_file 创建"
        raw = target.read_bytes()
        current_hash = _sha256(raw)
        if expected_hash and _normalize_hash(expected_hash) != current_hash:
            return (
                f"stale_revision: 文件已在读取后被修改（当前 content_hash=sha256:{current_hash}）。"
                "请重新 read_file 获取最新内容后再编辑。"
            )
        old = _decode_edit_text(raw)
        bom = "\ufeff" if raw.startswith(codecs.BOM_UTF8) else ""
        ending = _line_ending(old)
        # 正文只认 content；先剥掉误带的 BOM，避免它写进文件中部。
        content = content.removeprefix("\ufeff")
        normalized = _normalize_mode(mode)
        if not normalized:
            return (
                f"未知 mode: {mode!r}（支持 {_MODE_LIST}）。"
                "整段追加到末尾请用 mode='append' + content；"
                "局部替换用 mode='str_replace' + old_str/new_str；"
                "整文件覆盖用 mode='replace' + content。"
            )
        mode = normalized
        hint = None
        matched = None
        if mode == "replace":
            if old_str or new_str:
                return (
                    "参数冲突：mode='replace' 是整文件覆盖，会忽略 old_str/new_str。"
                    "若要做局部替换，请使用 mode='str_replace'；"
                    "若确实要整文件覆盖，请改用 write_file 并仅传 content。"
                )
            new_body = content
        elif mode == "append":
            if old_str or new_str:
                return (
                    "参数冲突：mode='append' 只追加 content，old_str/new_str 会被忽略。"
                    "若要做局部替换，请使用 mode='str_replace' + old_str/new_str。"
                )
            if not content:
                return "缺少参数：mode='append' 需要 content（要追加的正文），本次未写入任何内容。"
            if not old:
                separator = ""
            else:
                trailing = old[len(old.rstrip("\r\n")):]
                blank_tail = trailing.count("\n")
                separator = "" if blank_tail >= 2 else ending * (2 - blank_tail)
            new_body = old + separator + _with_line_ending(content, ending)
        elif mode == "str_replace":
            if not old_str:
                if content or new_str:
                    return (
                        "参数冲突：mode='str_replace' 需要 old_str + new_str，但 old_str 为空。"
                        "若要把整段内容追加到文件末尾，请用 mode='append' + content；"
                        "若要整文件覆盖，请用 write_file。"
                    )
                return (
                    "缺少参数：old_str 为空。局部替换用 mode='str_replace' + old_str/new_str；"
                    "整段追加到文件末尾用 mode='append' + content。"
                )
            if content:
                return (
                    "参数冲突：mode='str_replace' 用 old_str/new_str 定位替换，content（整段正文）"
                    "会被忽略。新的正文请传给 new_str；整文件覆盖请用 write_file；"
                    "整段追加请用 mode='append' + content。"
                )
            if not new_str:
                return (
                    "拒绝写入：mode='str_replace' 的 new_str 为空会把 old_str 整段删除。"
                    "若确实要删除该段，请用 write_file 重写整篇；否则请传 new_str。"
                )
            pattern, matched = _text_matches(old, old_str, "old_str", replace_all=replace_all)

            def replacement(match):
                return _with_line_ending(new_str, _line_ending(match.group(), ending))

            new_body = pattern.sub(replacement, old, count=0 if replace_all else 1)
            if matched == 1:
                match = pattern.search(old)
                hint = match.start() + len(replacement(match))
        else:
            if old_str or new_str:
                return (
                    "参数冲突：mode='insert' 用 anchor + content 定位插入，old_str/new_str 会被忽略。"
                    "若要做局部替换，请使用 mode='str_replace' + old_str/new_str。"
                )
            if not content:
                return "缺少参数：mode='insert' 需要 content（要插入的正文），本次未写入任何内容。"
            if not anchor:
                return "缺少参数：mode='insert' 需要 anchor（定位用的已有文本，须唯一匹配）。"
            pattern, _ = _text_matches(old, anchor, "anchor")
            match = pattern.search(old)
            if position not in {"before", "after"}:
                return "position must be 'before' or 'after'"
            at = match.start() if position == "before" else match.end()
            insertion = _with_line_ending(content, _line_ending(match.group(), ending))
            new_body = old[:at] + insertion + old[at:]
        refusal = _guard_destructive(old, new_body, force=force)
        if refusal:
            return refusal
        saved_content = bom + new_body.removeprefix("\ufeff") if bom else new_body
        saved = _write_scoped(path=path, content=saved_content, target=target)
        refusal = _verify_write(saved, content=saved_content, target=target)
        if refusal:
            return refusal
        new_hash = _sha256(saved_content.encode("utf-8"))
        # 展示用 diff：只走 SSE display 通道，不进返回值、不进 LLM 上下文。
        file_diff_channel.emit(
            path=saved.get("path", path), display=build_diff(old, new_body)
        )
        parts = [
            f"已更新：{saved.get('path', path)}",
            "updated=true",
            f"mode={mode}",
            f"body_chars={len(new_body)}",
            f"bytes_before={len(old)}",
            f"delta={len(new_body) - len(old)}",
            f"content_hash=sha256:{new_hash}",
        ]
        if matched is not None:
            parts.append(f"matched_count={matched}")
        if hint is not None:
            parts.append(f"hint_next_offset={hint}")
        return " ".join(parts)
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"编辑失败: {e}"
