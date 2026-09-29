"""Explicit CLI discovery and argument parsing without a PowerShell alias."""

import shlex
import shutil
import subprocess
import sys

from tlb_agent.tools.shell_runtime import _decode_output


def executable(name: str) -> str:
    found = shutil.which(name + ".exe" if sys.platform == "win32" else name)
    if not found:
        raise ValueError(f"unavailable：未安装 {name} 可执行文件；可使用已安装的 curl 或先配置工具依赖。")
    return found


def split_args(value: str) -> list[str]:
    if sys.platform != "win32":
        return shlex.split(value)
    lexer = shlex.shlex(value, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    # This tool argument is not a shell command: quotes group tokens, and
    # Windows path separators must not act as POSIX escape characters.
    lexer.escape = ""
    return list(lexer)


def run_download(argv: list[str], cwd: str, timeout: int) -> tuple[int, str, str]:
    result = subprocess.run(
        argv, capture_output=True, timeout=timeout, cwd=cwd,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    stdout, encoding = _decode_output(result.stdout)
    stderr, _ = _decode_output(result.stderr)
    output = stdout + ("\n[stderr]\n" + stderr if stderr else "")
    if len(output) > 50_000:
        output = output[:50_000] + "\n...[已截断]"
    return result.returncode, output.strip() or "(无输出)", encoding
