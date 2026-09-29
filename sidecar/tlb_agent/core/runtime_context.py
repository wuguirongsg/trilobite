"""Small factual execution context, independent of the model's assumed platform."""

import importlib.util
import os
import platform
import shutil
import sys


def runtime_context_block() -> str:
    windows = sys.platform == "win32"
    shell = (os.environ.get("COMSPEC") or "cmd.exe") if windows else "/bin/sh"
    found = []
    for name in ("git", "curl", "wget", "ffmpeg", "node", "powershell", "pwsh"):
        path = shutil.which(name + ".exe" if windows else name)
        found.append(f"{name}={'found' if path else 'unavailable'}")
    modules = []
    for name in ("PIL", "cv2", "playwright", "pathspec"):
        try:
            installed = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            installed = False
        modules.append(f"{name}={'installed' if installed else 'unavailable'}")
    syntax = (
        "Windows 默认 cmd.exe 语法；PowerShell 请显式调用 powershell.exe/pwsh，不能默认使用 Bash/Unix 命令。"
        if windows else "默认 /bin/sh 语法；不要假定 Bash 专属语法。"
    )
    return "\n".join([
        "## 实际执行环境（本机探测）",
        f"- OS: {platform.system()} ({sys.platform}); architecture: {platform.machine()}",
        f"- 默认 shell: {shell}",
        f"- Python: {platform.python_version()}; executable: {sys.executable}",
        "- PATH 可执行文件: " + "; ".join(found),
        "- Python 模块: " + "; ".join(modules),
        syntax,
        "shell_exec/shell_exec_global 默认 120 秒，可设 timeout_seconds=1–600；长构建直接执行并按需设 600，不使用后台命令绕过受管生命周期。",
        "found/installed 仅表示文件/模块已发现，不代表浏览器二进制、设备、权限或联网可用；实际工具结果为准。",
    ])
