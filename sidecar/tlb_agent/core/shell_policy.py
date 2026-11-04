"""shell_exec_global 的免授权判定（启发式，非沙箱）。

策略（REQ-25，用户选择方案 B）：
- 只读命令：任意目录免授权；
- 脚本类命令（pnpm test / npm run / make 等）：仅在 cwd 落在生效可信根内免授权；
- 含写意图的命令、高危 blocklist：一律照旧拦截或授权；
- 其余仍逐次授权。

本判定只放行可识别的简单命令/复合段，复杂 Shell 语法继续授权，**不是沙箱**。
可执行文件本身与项目脚本的内部副作用仍不由字符串判定隔离。UI 与文档不得声称
「已沙箱化 / 已隔离」。
"""

from __future__ import annotations

import ntpath
import re
import sys

# 只读命令前缀（首个 token 精确匹配）。
READONLY_COMMANDS = frozenset({
    "ls", "cat", "head", "tail", "less", "more", "wc", "file", "stat",
    "pwd", "tree", "grep", "rg", "ag", "find", "fd", "jq", "yq",
    "which", "whereis", "whoami", "date", "uname", "env", "printenv",
    "git", "diff", "du", "df", "ps", "top", "md5sum", "shasum",
    "sha256sum", "basename", "dirname", "realpath", "readlink", "echo",
    "dir", "type", "where", "ver", "vol", "hostname", "tasklist", "time",
    "get-childitem", "get-content", "get-location", "get-item", "get-filehash",
    "select-string", "test-path",
})

# 脚本类命令（可能执行项目脚本、产生副作用）：仅限可信根内免授权。
SCRIPT_COMMANDS = frozenset({
    "pnpm", "npm", "yarn", "node", "npx", "make", "cargo", "pytest",
    "python", "python3", "uv", "pip", "go", "mvn", "gradle", "dotnet",
    "deno", "bun", "tsc", "vitest", "jest",
})

# 只读 git 子命令白名单（git 本身在 READONLY_COMMANDS，但要排除写子命令）。
_GIT_READONLY_SUBCOMMANDS = frozenset({
    "status", "log", "diff", "show", "branch", "remote", "describe",
    "rev-parse", "ls-files", "ls-remote", "blame", "shortlog", "tag",
    "config", "reflog", "cat-file", "for-each-ref", "stash",
})

# 写意图标记：命中即不享受只读免授权。
# 注意：裸 ">" 会误伤 fd 重定向（2>&1 / &> / 2>/dev/null），故不放入标记，
# 改为由 _has_write_intent 先剔除「纯 fd 复制/丢弃」再检测重定向到文件。
_WRITE_MARKERS = (
    "tee ", " -o ", "--output", " -i ", "sed -i",
    "rm ", "mv ", "cp ", "touch ", "mkdir ", "rmdir ", "chmod ",
    "chown ", "truncate ", "dd ", "ln ", "sudo", "install ",
)

# 无害的 fd 重定向：从命令中剔除后再看是否残留输出重定向。
# 覆盖：2>&1、1>&2、N>&-、2>/dev/null、&>/dev/null、2>>/dev/null 等。
_FD_REDIRECT_RE = re.compile(
    r"(?<!\S)(?:\d*&?>>?|&>>?)\s*(?:&\s*\d+|&\s*-|/dev/null)(?=$|[\s|;&])"
)
# 残留的「输出重定向到文件」标记。
_OUTPUT_REDIRECT_RE = re.compile(r">>?")

_WRITE_COMMAND_PREFIXES = frozenset({
    "rm", "mv", "cp", "touch", "mkdir", "rmdir", "chmod", "chown",
    "truncate", "dd", "ln", "tee", "install", "sed", "awk", "perl",
    "sudo", "kill", "pkill", "systemctl", "launchctl", "curl", "wget",
})


def _command_name(token: str) -> str:
    name = ntpath.basename(token).lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return name


def _has_write_intent(command: str) -> bool:
    lowered = command.lower()
    for marker in _WRITE_MARKERS:
        if marker in lowered:
            return True
    # 先剔除无害的 fd 复制/丢弃（2>&1、&>/dev/null 等），
    # 再看是否残留「输出重定向到文件」（> file / >> file / >&file）。
    stripped = _FD_REDIRECT_RE.sub(" ", lowered)
    if sys.platform == "win32":
        stripped = re.sub(r"(?<!\S)\d*>>?\s*nul(?=$|[\s|;&])", " ", stripped)
    return _OUTPUT_REDIRECT_RE.search(stripped) is not None


def _simple_commands(command: str) -> list[list[str]] | None:
    """Conservative lexer, preserving Windows backslashes instead of shlex POSIX rules."""
    if not command.strip() or any(c in command for c in "\r\n\x00$`"):
        return None
    windows = sys.platform == "win32"
    if windows and any(c in command for c in "%^!"):
        return None  # variable/delayed expansion and caret syntax
    if _has_write_intent(command):
        return None
    text = _FD_REDIRECT_RE.sub(" ", command)
    # NUL is a device only on Windows.
    if windows:
        text = re.sub(r"(?<!\S)\d*>>?\s*nul(?=$|[\s|;&])", " ", text, flags=re.I)
    segments = []
    tokens = []
    token = ""
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            elif char == "\\" and not windows:
                return None
            else:
                token += char
        elif char == '"' or (char == "'" and not windows):
            quote = char
        elif char in "(){}<>" or (char == "\\" and not windows):
            return None
        elif char in "|&;":
            if token:
                tokens.append(token)
                token = ""
            if tokens:
                segments.append(tokens)
                tokens = []
        elif char.isspace():
            if token:
                tokens.append(token)
                token = ""
        else:
            token += char
    if quote:
        return None
    if token:
        tokens.append(token)
    if tokens:
        segments.append(tokens)
    return segments or None


def _is_readonly_git(tokens: list[str]) -> bool:
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        flag = tokens[index]
        if flag in {"-C", "--git-dir", "--work-tree"}:
            index += 2
        elif flag in {"--no-pager", "-P", "--no-optional-locks"}:
            index += 1
        else:
            return False  # especially -c: config can execute helpers
    if index >= len(tokens):
        return False
    sub, args = tokens[index], tokens[index + 1:]
    if sub not in _GIT_READONLY_SUBCOMMANDS:
        return False
    if sub == "branch":
        return all(a in {"--list", "-a", "-r", "-v", "-vv", "--show-current"} for a in args)
    if sub == "tag":
        return all(a in {"--list", "-l"} for a in args)
    if sub == "remote":
        return not args or args in (["-v"], ["--verbose"]) or args[0] == "show"
    if sub == "config":
        writes = {"--add", "--unset", "--unset-all", "--replace-all", "--edit", "-e", "--remove-section", "--rename-section"}
        return (
            bool(args) and args[0] in {"--get", "--get-all", "--get-regexp", "--list", "-l"}
            and not any(a.split("=", 1)[0] in writes for a in args)
        )
    if sub == "stash":
        return bool(args) and args[0] in {"list", "show"}
    if sub == "reflog":
        return not args or args[0] == "show"
    return not any(a in {"--ext-diff", "--textconv"} for a in args)


def _is_simple_readonly(tokens: list[str]) -> bool:
    # Literal environment assignments on POSIX only; expansions were rejected.
    if sys.platform != "win32":
        while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
            tokens = tokens[1:]
    if not tokens:
        return False
    if ntpath.basename(tokens[0]).lower().endswith((".cmd", ".bat")):
        return False  # wrappers are scripts, regardless of their basename
    first = _command_name(tokens[0])
    if first not in READONLY_COMMANDS or first in _WRITE_COMMAND_PREFIXES:
        return False
    if first == "git":
        return _is_readonly_git(tokens)
    if first == "env":
        return len(tokens) == 1  # env can invoke another command
    if first in {"date", "time"}:
        if sys.platform == "win32":
            return len(tokens) == 1 or tokens[1:] == ["/t"] or tokens[1:] == ["/T"]
        if first == "time":
            return False  # POSIX time invokes its arguments as a command
        return not any(a == "-s" or a.startswith("--set") for a in tokens[1:])
    executor_flags = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-X", "-x", "--exec", "--exec-batch", "--pre"}
    if first in {"find", "fd", "rg"}:
        return not any(a in executor_flags or a.startswith(("--pre=", "--exec=")) for a in tokens[1:])
    return True


def is_readonly_command(command: str) -> bool:
    """判定是否为全局免授权的只读命令。"""
    segments = _simple_commands(command)
    return bool(segments) and all(_is_simple_readonly(tokens) for tokens in segments)


def is_script_command(command: str) -> bool:
    """判定是否为脚本类命令（仅可信根内免授权）。"""
    segments = _simple_commands(command)
    if not segments:
        return False
    script = False
    for tokens in segments:
        if _command_name(tokens[0]) in SCRIPT_COMMANDS:
            script = True
        elif not _is_simple_readonly(tokens):
            return False
    return script


# 可信根之外仍视为「项目内常规开发」的脚本命令：包管理器与测试/构建运行器。
# 解释器（python/node/npx/deno/uv/pip 等）不在其中——它们能执行任意脚本，仍要求可信根。
_ROUTINE_SCRIPT_COMMANDS = frozenset({
    "pnpm", "npm", "yarn", "make", "cargo", "pytest", "tsc", "vitest", "jest",
})

# git 的本地子命令（读写本地仓库，不改远端、不清历史）。高危写法另由关键动作表拦截。
_GIT_LOCAL_SUBCOMMANDS = frozenset({
    "add", "commit", "stash", "switch", "checkout", "merge", "rebase",
    "cherry-pick", "revert", "restore", "reset", "init", "fetch", "pull",
}) | _GIT_READONLY_SUBCOMMANDS


def is_routine_project_command(command: str) -> bool:
    """判定是否「项目内常规开发命令」：只读、包管理器/测试运行器、git 本地子命令与 cd。

    与 ``is_script_command`` 的差别：git 的 add/commit 等本地写子命令也算常规，且不要求
    cwd 在可信根内。是否真正免授权仍由 ``approval_rules`` 的关键动作表把关（安装依赖、
    改远端、提权、删文件等照样要审）。
    """
    # 不调用 _simple_commands：它的写意图子串表会把 git add -A 里的 "dd " 误判成裸设备写入。
    # 改为按复合分隔符切段逐段校验，重定向与子 shell 一律拒绝（保守）。
    if not command.strip() or any(
        char in command for char in ("\r", "\n", "\x00", "$", "`", ">", "<", "(", ")", "{", "}")
    ):
        return False
    for segment in re.split(r"&&|\|\||[;|&]", command):
        tokens = segment.strip().split()
        if not tokens:
            continue
        name = _command_name(tokens[0])
        if name == "cd" or name in _ROUTINE_SCRIPT_COMMANDS:
            continue
        if name == "git" and len(tokens) > 1 and tokens[1].lower() in _GIT_LOCAL_SUBCOMMANDS:
            continue
        if _is_simple_readonly(tokens):
            continue
        return False
    return True


def _cwd_in_trusted_root(cwd: str) -> bool:
    from tlb_agent.core import trusted_roots

    if not cwd or not cwd.strip():
        return False
    return trusted_roots.path_in_roots(cwd)


def shell_global_needs_auth(command: str, cwd: str) -> bool:
    """shell_exec_global 是否需要用户授权。

    返回 False 表示免授权（只读命令，或可信根内的脚本命令）。
    """
    if is_readonly_command(command):
        return False
    if is_script_command(command) and _cwd_in_trusted_root(cwd):
        return False
    return True
