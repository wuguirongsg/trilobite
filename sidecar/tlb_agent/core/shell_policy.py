"""shell_exec_global 的免授权判定（启发式，非沙箱）。

策略（REQ-25，用户选择方案 B）：
- 只读命令：任意目录免授权；
- 脚本类命令（pnpm test / npm run / make 等）：仅在 cwd 落在生效可信根内免授权；
- 含写意图的命令、高危 blocklist：一律照旧拦截或授权；
- 其余仍逐次授权。

⚠️ 本判定基于命令字符串前缀与关键词，**不是沙箱**。命令替换 ``$(...)``、
``--output=`` 变形、脚本内部副作用等都可能绕过。UI 与文档文案不得声称
「已沙箱化 / 已隔离」。
"""

from __future__ import annotations

import os
import re

# 只读命令前缀（首个 token 精确匹配）。
READONLY_COMMANDS = frozenset({
    "ls", "cat", "head", "tail", "less", "more", "wc", "file", "stat",
    "pwd", "tree", "grep", "rg", "ag", "find", "fd", "jq", "yq",
    "which", "whereis", "whoami", "date", "uname", "env", "printenv",
    "git", "diff", "du", "df", "ps", "top", "md5sum", "shasum",
    "sha256sum", "basename", "dirname", "realpath", "readlink", "echo",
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
    r"(?:\d*&?>>?|&>>?)\s*(?:&\s*\d+|&\s*-|/dev/null)"
)
# 残留的「输出重定向到文件」标记。
_OUTPUT_REDIRECT_RE = re.compile(r">>?")

_WRITE_COMMAND_PREFIXES = frozenset({
    "rm", "mv", "cp", "touch", "mkdir", "rmdir", "chmod", "chown",
    "truncate", "dd", "ln", "tee", "install", "sed", "awk", "perl",
    "sudo", "kill", "pkill", "systemctl", "launchctl", "curl", "wget",
})


def _first_token(command: str) -> str:
    stripped = command.strip()
    if not stripped:
        return ""
    # 跳过前置环境变量赋值 FOO=bar cmd ...
    for token in re.split(r"\s+", stripped):
        if "=" in token and not token.startswith("-"):
            continue
        return os.path.basename(token)
    return ""


def _has_write_intent(command: str) -> bool:
    lowered = command.lower()
    for marker in _WRITE_MARKERS:
        if marker in lowered:
            return True
    # 先剔除无害的 fd 复制/丢弃（2>&1、&>/dev/null 等），
    # 再看是否残留「输出重定向到文件」（> file / >> file / >&file）。
    stripped = _FD_REDIRECT_RE.sub(" ", lowered)
    return _OUTPUT_REDIRECT_RE.search(stripped) is not None


def _is_readonly_git(command: str) -> bool:
    tokens = command.strip().split()
    # git [-C dir] [-c k=v] <subcommand>
    sub = ""
    for token in tokens[1:]:
        if token.startswith("-"):
            continue
        sub = token
        break
    return sub in _GIT_READONLY_SUBCOMMANDS


def is_readonly_command(command: str) -> bool:
    """判定是否为全局免授权的只读命令。"""
    if not command or not command.strip():
        return False
    if _has_write_intent(command):
        return False
    first = _first_token(command)
    if not first:
        return False
    if first in _WRITE_COMMAND_PREFIXES:
        return False
    if first == "git":
        return _is_readonly_git(command)
    return first in READONLY_COMMANDS


def is_script_command(command: str) -> bool:
    """判定是否为脚本类命令（仅可信根内免授权）。"""
    if not command or not command.strip():
        return False
    if _has_write_intent(command):
        return False
    return _first_token(command) in SCRIPT_COMMANDS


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
