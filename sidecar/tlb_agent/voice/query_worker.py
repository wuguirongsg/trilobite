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
import subprocess
import sys
from contextlib import contextmanager, redirect_stdout

SKIP = {".git", "node_modules", "target", ".venv", "venv", "dist", "build", "__pycache__"}
SECRET = {".git", ".aws", ".ssh", ".codex", ".trilobite", ".trilobite-dev", "keychains"}
PUBLIC_ERRORS = {"path_outside_scope", "protected_path", "not_a_directory", "not_a_regular_single_link_file",
                 "file_too_large", "directory_too_large_narrow_scope", "unknown_file_query",
                 "unsupported_readonly_command", "unsupported_readonly_command_or_flags",
                 "git_layout_unsupported_use_file_tools", "workspace_unavailable", "invalid_root",
                 "file_queries_unsupported_on_this_platform", "readonly_shell_unsupported_on_this_platform",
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


@contextmanager
def open_scoped(root: Path, parts: tuple[str, ...], *, directory: bool = False):
    # Walk descriptors with NOFOLLOW instead of checking resolve() then opening
    # a path which could have been replaced by a link in between.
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
    except (OSError, ValueError) as error:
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


def shell_argv(argv: list[str], root: Path) -> list[str]:
    # Only fixed system executables. Unknown flags, revisions, scripts and path
    # operands cannot reach the executable. Dedicated tools handle file reads.
    if argv == ["pwd"] and Path("/bin/pwd").is_file():
        return ["/bin/pwd"]
    if not argv or argv[0] != "git" or len(argv) < 2 or not Path("/usr/bin/git").is_file():
        raise ValueError("unsupported_readonly_command")
    gitdir = root / ".git"
    if not gitdir.is_dir() or gitdir.is_symlink() or (gitdir / "commondir").exists() or (gitdir / "objects/info/alternates").exists():
        raise ValueError("git_layout_unsupported_use_file_tools")
    # Do not follow internal Git links to another project/credential location.
    for part in (gitdir / "config", gitdir / "objects", gitdir / "refs", gitdir / "HEAD"):
        if part.is_symlink():
            raise ValueError("git_layout_unsupported_use_file_tools")
    command, flags = argv[1], argv[2:]
    prefix = ["/usr/bin/git", "--no-pager", "--no-optional-locks", "--no-replace-objects",
              f"--git-dir={gitdir}", f"--work-tree={root}",
              "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.attributesFile=/dev/null"]
    if command == "status" and all(f in {"--short", "--branch"} for f in flags):
        return prefix + ["status", "--short", "--untracked-files=normal", "--ignore-submodules=all", *flags]
    if command == "diff" and all(f in {"--stat", "--name-only", "--cached"} for f in flags):
        return prefix + ["diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", *(flags or ["--stat"])]
    if command == "log" and (not flags or len(flags) == 2 and flags[0] == "-n" and flags[1].isdigit() and 1 <= int(flags[1]) <= 10):
        return prefix + ["log", "--no-show-signature", "--format=%h %s", "-n", flags[1] if flags else "5"]
    raise ValueError("unsupported_readonly_command_or_flags")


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
    if name == "readonly_shell":
        if os.name != "posix":
            raise ValueError("readonly_shell_unsupported_on_this_platform")
        with subprocess.Popen(shell_argv(args["argv"], root), cwd=root, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            output, total = bytearray(), 0
            while chunk := proc.stdout.read(8192):
                total += len(chunk)
                output.extend(chunk[:max(0, 12000 - len(output))])
            proc.wait()
            return {"exit_code": proc.returncode, "output": output.decode("utf-8", errors="replace"),
                    "truncated": total > len(output)}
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
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and str(error) in PUBLIC_ERRORS | ERRORS else "query_failed"
        print(json.dumps({"ok": False, "error": code[:100]}))


if __name__ == "__main__":
    main()
