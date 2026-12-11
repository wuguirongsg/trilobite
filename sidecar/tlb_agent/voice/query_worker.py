"""Fixed read-only query worker. Input is validated again inside the worker.

No shell parsing, user scripts, browser actions or write tools. The parent owns
the process group / Windows Job and reaps it on completion, timeout or cancel.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from contextlib import contextmanager, redirect_stdout

SKIP = {".git", "node_modules", "target", ".venv", "venv", "dist", "build", "__pycache__"}
SECRET = {".git", ".aws", ".ssh", ".codex", ".trilobite", ".trilobite-dev", "keychains"}
PUBLIC_ERRORS = {"path_outside_scope", "protected_path", "not_a_directory", "not_a_regular_single_link_file",
                 "path_not_found", "permission_denied",
                 "file_too_large", "directory_too_large_narrow_scope", "unknown_file_query",
                 "workspace_unavailable", "invalid_root",
                 "file_queries_unsupported_on_this_platform",
                 "gitignore_unreadable", "invalid_public_url", "public_url_required", "json_fetch_failed",
                 "webpage_fetch_failed", "browser_fetch_failed", "webpage_empty"}


def safe_parts(path: str, root: Path) -> tuple[str, ...]:
    candidate = Path(path or ".")
    if candidate.is_absolute():
        candidate = candidate.relative_to(root)
    parts = candidate.parts
    if candidate.anchor or ".." in parts:
        raise ValueError("path_outside_scope")
    if any(p.lower() in SECRET or p.lower() == ".env" or p.lower().startswith(".env.") for p in parts):
        raise ValueError("protected_path")
    return parts


_WIN_SHARE_ALL = 0x00000007
_WIN_GENERIC_READ = 0x80000000
_WIN_OPEN_EXISTING = 3
_WIN_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_WIN_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_WIN_ERROR_MISSING = {2, 3}  # ERROR_FILE_NOT_FOUND / ERROR_PATH_NOT_FOUND
_WIN_ERROR_DENIED = 5
_WIN_API = None


def _win_api():
    """惰性构建 Windows API（POSIX 上永远不会执行到）。"""
    global _WIN_API
    if _WIN_API is not None:
        return _WIN_API
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class ByHandleFileInformation(ctypes.Structure):
        _fields_ = [("dwFileAttributes", wintypes.DWORD),
                    ("ftCreationTime", wintypes.FILETIME),
                    ("ftLastAccessTime", wintypes.FILETIME),
                    ("ftLastWriteTime", wintypes.FILETIME),
                    ("dwVolumeSerialNumber", wintypes.DWORD),
                    ("nFileSizeHigh", wintypes.DWORD),
                    ("nFileSizeLow", wintypes.DWORD),
                    ("nNumberOfLinks", wintypes.DWORD),
                    ("nFileIndexHigh", wintypes.DWORD),
                    ("nFileIndexLow", wintypes.DWORD)]

    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.GetFileInformationByHandle.restype = wintypes.BOOL
    kernel32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(ByHandleFileInformation)]
    kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _WIN_API = (ctypes, wintypes, kernel32, ByHandleFileInformation)
    return _WIN_API


def _win_close(handle) -> None:
    _, _, kernel32, _ = _win_api()
    kernel32.CloseHandle(handle)


def _win_open(path: Path, *, read: bool = False):
    """打开路径并返回 (handle, info)，不跟随重解析点。

    ``read=False`` 时以零访问权限打开：这里只需要属性，不需要读权限，
    避免因为文件被独占而把「不安全」误报成「读不了」。
    """
    ctypes, wintypes, kernel32, info_type = _win_api()
    handle = kernel32.CreateFileW(
        str(path), _WIN_GENERIC_READ if read else 0, _WIN_SHARE_ALL, None, _WIN_OPEN_EXISTING,
        _WIN_FLAG_BACKUP_SEMANTICS | _WIN_FLAG_OPEN_REPARSE_POINT, None,
    )
    if handle in (None, -1, ctypes.c_void_p(-1).value):
        error = ctypes.get_last_error()
        if error in _WIN_ERROR_MISSING:
            raise FileNotFoundError(2, "path not found", str(path))
        if error == _WIN_ERROR_DENIED:
            raise PermissionError(13, "permission denied", str(path))
        raise OSError(error, "open failed", str(path))
    info = info_type()
    if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
        error = ctypes.get_last_error()
        _win_close(handle)
        raise OSError(error, "stat failed", str(path))
    return handle, info


def _win_final(handle) -> str:
    ctypes, _, kernel32, _ = _win_api()
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel32.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
    if not length or length >= len(buffer):
        raise OSError(ctypes.get_last_error(), "final path failed")
    return buffer.value


def _win_norm(path: str) -> str:
    """把 ``\\\\?\\C:\\...`` 归一成可比较的形式（大小写不敏感、去掉尾部分隔符）。"""
    path = path.replace("/", "\\")
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    return os.path.normcase(path.rstrip("\\"))


def _win_secure(root: Path, parts: tuple[str, ...], *, read: bool):
    """逐层核对路径上每一环都不是重解析点，再打开目标。

    Windows 没有 ``dir_fd`` 也没有 ``O_NOFOLLOW``：这里用
    ``FILE_FLAG_OPEN_REPARSE_POINT`` 逐层「先检查后打开」。这**不等于** POSIX 的
    句柄遍历——两层检查之间理论上存在极窄的替换窗口。因此除了逐层检查，还要用
    ``GetFinalPathNameByHandleW`` 复核最终路径确实落在可信根内，两道一起用。
    root 自身是调用方指定的信任锚点且已由调用方排除了符号链接，故不再拒绝。
    """
    node = root
    for part in parts[:-1]:
        node = node / part
        handle, info = _win_open(node)
        try:
            if info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("path_outside_scope")
        finally:
            _win_close(handle)
    target = root.joinpath(*parts) if parts else root
    handle, info = _win_open(target, read=read)
    try:
        if info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("path_outside_scope")
        final = _win_norm(_win_final(handle))
        root_handle, _info = _win_open(root)
        try:
            root_final = _win_norm(_win_final(root_handle))
        finally:
            _win_close(root_handle)
        if final != root_final and not final.startswith(root_final + "\\"):
            raise ValueError("path_outside_scope")
    except BaseException:
        _win_close(handle)
        raise
    return handle, info, target


@contextmanager
def _open_scoped_windows(root: Path, parts: tuple[str, ...], *, directory: bool = False):
    if directory:
        # os.scandir 在 Windows 不接受目录句柄，目录统一交给 _entries_windows。
        raise ValueError("file_queries_unsupported_on_this_platform")
    handle, info, _target = _win_secure(root, parts, read=True)
    try:
        if info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_DIRECTORY:
            raise ValueError("not_a_regular_single_link_file")
        if info.nNumberOfLinks != 1:
            raise ValueError("not_a_regular_single_link_file")
        import msvcrt
        # O_BINARY 必须给：默认文本模式会把 \r\n 折成 \n，content_hash 就不再对应真实字节。
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except BaseException:
        _win_close(handle)
        raise
    try:
        yield fd
    finally:
        os.close(fd)


def _entries_windows(root: Path, parts: tuple[str, ...]) -> list[dict]:
    handle, info, target = _win_secure(root, parts, read=False)
    try:
        if not info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_DIRECTORY:
            raise ValueError("not_a_directory")
    finally:
        _win_close(handle)
    found = []
    # Bound directory enumeration before sorting (not only the output).
    with os.scandir(target) as scan:
        for item in scan:
            if len(found) >= 5000:
                raise ValueError("directory_too_large_narrow_scope")
            try:
                safe_parts(str(Path(*parts, item.name)), root)
                item_info = item.stat(follow_symlinks=False)
            except (OSError, ValueError):
                continue
            # Windows 用重解析点表达符号链接与目录联接：枚举时既不跟随也不列出。
            if getattr(item_info, "st_file_attributes", 0) & _WIN_FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            if stat.S_ISDIR(item_info.st_mode) or stat.S_ISREG(item_info.st_mode):
                found.append({"name": item.name, "kind": "dir" if stat.S_ISDIR(item_info.st_mode) else "file"})
    return sorted(found, key=lambda item: (item["kind"] != "dir", item["name"].lower()))


@contextmanager
def open_scoped(root: Path, parts: tuple[str, ...], *, directory: bool = False):
    # Walk descriptors with NOFOLLOW instead of checking resolve() then opening
    # a path which could have been replaced by a link in between.
    if os.name != "posix" and sys.platform == "win32":
        with _open_scoped_windows(root, parts, directory=directory) as fd:
            yield fd
        return
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("file_queries_unsupported_on_this_platform")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for i, part in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if i < len(parts) - 1 or directory:
                flags |= os.O_DIRECTORY
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        info = os.fstat(fd)
        if directory and not stat.S_ISDIR(info.st_mode):
            raise ValueError("not_a_directory")
        if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("not_a_regular_single_link_file")
        yield fd
    finally:
        os.close(fd)


def read_bytes(root: Path, parts: tuple[str, ...], *, limit: int = 2 * 1024 * 1024) -> bytes:
    with open_scoped(root, parts) as fd:
        if os.fstat(fd).st_size > limit:
            raise ValueError("file_too_large")
        raw = bytearray()
        while chunk := os.read(fd, min(65536, limit + 1 - len(raw))):
            raw.extend(chunk)
            if len(raw) > limit:
                raise ValueError("file_too_large")
        return bytes(raw)


def entries(root: Path, parts: tuple[str, ...]) -> list[dict]:
    if sys.platform == "win32":
        # os.scandir 不接受目录句柄，Windows 走独立的枚举校验实现。
        return _entries_windows(root, parts)
    with open_scoped(root, parts, directory=True) as fd:
        found = []
        # Bound directory enumeration before sorting (not only the output).
        with os.scandir(fd) as scan:
            for item in scan:
                if len(found) >= 5000:
                    raise ValueError("directory_too_large_narrow_scope")
                try:
                    safe_parts(str(Path(*parts, item.name)), root)
                    info = item.stat(follow_symlinks=False)
                except (OSError, ValueError):
                    continue
                if stat.S_ISLNK(info.st_mode):
                    continue
                if stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode):
                    found.append({"name": item.name, "kind": "dir" if stat.S_ISDIR(info.st_mode) else "file"})
        return sorted(found, key=lambda item: (item["kind"] != "dir", item["name"].lower()))


def file_query(name: str, args: dict, root: Path) -> dict:
    from tlb_agent.tools.text_encoding import decode_text
    parts = safe_parts(args.get("path", args.get("folder", "")), root)
    if name == "list_dir":
        items = entries(root, parts)
        offset, limit = args["offset"], args["limit"]
        return {"path": str(root.joinpath(*parts)), "entries": items[offset:offset + limit],
                "next_offset": offset + limit if offset + limit < len(items) else None}
    if name == "read_file":
        raw = read_bytes(root, parts)
        lines = decode_text(raw, args["encoding"])[0].splitlines()
        start = args["offset"] - 1
        selected = "\n".join(lines[start:start + args["limit"]])
        char_offset = args.get("char_offset", 0)
        content = selected[char_offset:char_offset + 2500]
        more_chars = char_offset + len(content) < len(selected)
        return {"path": str(root.joinpath(*parts)), "offset": args["offset"],
                "content": content, "truncated": more_chars,
                "content_hash": hashlib.sha256(raw).hexdigest(), "total_lines": len(lines),
                "next_line": args["offset"] if more_chars else start + args["limit"] + 1 if start + args["limit"] < len(lines) else None,
                "next_char_offset": char_offset + len(content) if more_chars else 0}
    if name != "search_files":
        raise ValueError("unknown_file_query")
    import pathspec
    try:
        raw_ignore = read_bytes(root, (".gitignore",))
    except FileNotFoundError:
        raw_ignore = b""
    except ValueError as error:
        # 平台不支持要如实上报：伪装成 gitignore_unreadable 会让人去查配置文件。
        if str(error) == "file_queries_unsupported_on_this_platform":
            raise
        raise ValueError("gitignore_unreadable") from error
    except OSError as error:
        raise ValueError("gitignore_unreadable") from error
    if len(raw_ignore) > 128 * 1024:
        raise ValueError("gitignore_unreadable")
    ignore = pathspec.PathSpec.from_lines("gitignore", raw_ignore.decode("utf-8-sig").splitlines())
    stack, matches, scanned, budget, directories = [parts], [], 0, 16 * 1024 * 1024, 0
    while stack and scanned < 2500 and budget > 0 and len(matches) < args["limit"] and directories < 256:
        current = stack.pop()
        directories += 1
        for item in entries(root, current):
            if scanned >= 2500:
                break
            rel = Path(*current, item["name"]).as_posix()
            if ignore.match_file(rel) or ignore.match_file(rel + ("/" if item["kind"] == "dir" else "")):
                continue
            if item["kind"] == "dir":
                if item["name"] not in SKIP and len(current) < 20 and len(stack) < 2500:
                    stack.append((*current, item["name"]))
                continue
            scanned += 1
            if args["glob"] and not (fnmatch.fnmatch(item["name"], args["glob"]) or fnmatch.fnmatch(rel, args["glob"])):
                continue
            if args["mode"] == "name":
                if args["query"].casefold() in rel.casefold():
                    matches.append({"path": rel})
            else:
                try:
                    raw = read_bytes(root, safe_parts(rel, root))
                    budget -= len(raw)
                    if budget < 0:
                        break
                    for number, line in enumerate(decode_text(raw, "auto")[0].splitlines(), 1):
                        if args["query"].casefold() in line.casefold():
                            matches.append({"path": rel, "line": number, "text": line[:300]})
                            if len(matches) >= args["limit"]:
                                break
                except (OSError, ValueError):
                    pass
            if scanned >= 2500 or len(matches) >= args["limit"]:
                break
    return {"matches": matches, "scanned_files": scanned,
            "truncated": bool(stack) or scanned >= 2500 or budget <= 0 or len(matches) >= args["limit"]}


def perform(name: str, args: dict, root: Path | None, *, project_id: str | None = None) -> dict:
    from tlb_agent.voice.read_tools import DOCUMENT_TOOLS, LOCAL_CONTEXT_TOOLS
    if name in DOCUMENT_TOOLS | LOCAL_CONTEXT_TOOLS:
        from tlb_agent.voice.context_queries import read_context
        with redirect_stdout(sys.stderr):
            return read_context(name, args, root, project_id)
    if name == "web_search":
        from tlb_agent.tools.search import _do_web_search
        return {"results": _do_web_search(args["query"], args["max_results"])}
    if name in {"fetch_webpage", "playwright_browse", "fetch_json"}:
        from tlb_agent.voice.web_queries import read_web
        # Crawlers/third-party runtimes may print diagnostics. stdout is reserved
        # for the one JSON worker receipt, not library logs.
        with redirect_stdout(sys.stderr):
            return read_web(name, args)
    if root is None:
        raise ValueError("workspace_unavailable")
    return file_query(name, args, root)


def main():
    from tlb_agent.voice.read_tools import ARGUMENTS
    from tlb_agent.voice.context_queries import ERRORS
    try:
        payload = json.loads(sys.stdin.buffer.readline(32769))
        name = payload["name"]
        args = ARGUMENTS[name].model_validate(payload["args"]).model_dump()
        root = Path(payload["root"]) if payload.get("root") else None
        if root is not None and (not root.is_absolute() or root.is_symlink()):
            raise ValueError("invalid_root")
        # Search results/provider exceptions are never echoed as error bodies.
        result = perform(name, args, root, project_id=payload.get("project_id"))
        encoded = json.dumps(result, ensure_ascii=False)
        if len(encoded.encode()) > 14000:
            result = {"content": encoded[:3500], "truncated": True}
        print(json.dumps({"ok": True, "data": result}, ensure_ascii=False))
    except FileNotFoundError:
        print(json.dumps({"ok": False, "error": "path_not_found"}))
    except NotADirectoryError:
        print(json.dumps({"ok": False, "error": "not_a_directory"}))
    except PermissionError:
        print(json.dumps({"ok": False, "error": "permission_denied"}))
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and str(error) in PUBLIC_ERRORS | ERRORS else "query_failed"
        print(json.dumps({"ok": False, "error": code[:100]}))


if __name__ == "__main__":
    main()
