"""高权限工具 + filesystem 工具（仅 vault 目录内操作）。

工具列表：
  shell_exec       — 在本次运行的工作区内执行 shell 命令（无需授权）
  python_repl      — 执行 Python 代码（高权限；不是隔离沙箱）
  filesystem_read  — 读取 vault 内文件（默认 OFF）
  filesystem_write — 写入 vault 内文件（默认 OFF）
  filesystem_list  — 列出 vault 内目录（默认 OFF）

所有 filesystem 工具均做路径沙箱：不允许穿越到 vault 之外。
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from threading import Thread
from typing import Annotated

from langchain_core.tools import tool
from pydantic import Field
from tlb_agent.core.path_boundary import resolve_in_root
from tlb_agent.tools.text_encoding import decode_text
from tlb_agent.tools.download_runtime import executable, run_download, split_args

from tlb_agent.tools.shell_runtime import DEFAULT_SHELL_TIMEOUT, MAX_SHELL_TIMEOUT, run_shell

from tlb_agent.tools.sandbox_common import (
    build_python_builtins,
    exec_sandboxed,
    maybe_setup_matplotlib,
)


def _vault_path() -> Path:
    """当前 run 的工作区根（REQ-61）。

    绑定对话 → 绑定项目的工作区；未绑定对话 → 应用级草稿根（不指向任何项目仓）；
    无 run 上下文 → 进程 vault。
    """
    from tlb_agent.core import workspace_context

    return workspace_context.workspace_root()


def _safe_path(rel: str) -> Path:
    """将相对路径解析到 vault 内，路径穿越时抛出 ValueError。"""
    vault = _vault_path()
    return resolve_in_root(rel, vault, allow_absolute=True)


# ── shell_exec ──────────────────────────────────────────────────────────────

_SHELL_BLOCKLIST = [
    "sudo",
    "rm -rf",
    "mkfs",
    "dd if=",
    ":(){ :|:& };:",
    "> /dev/",
    "format c",
    "shutdown",
    "reboot",
]

MAX_SHELL_OUTPUT = 200_000


@tool
async def shell_exec(
    command: str,
    purpose: str = "",
    timeout_seconds: Annotated[int, Field(ge=1, le=MAX_SHELL_TIMEOUT)] = DEFAULT_SHELL_TIMEOUT,
) -> str:
    """在本次运行的工作区根（vault）内执行 shell 命令，**无需授权**。

    需要访问工作区之外的目录时改用 shell_exec_global：它的只读命令同样免授权，
    只有写意图命令与可信根之外的脚本命令才请求授权。

    边界说明：**未沙箱化**。仅做 cwd 限定（vault 根）、高危模式拦截、可配置超时后终止
    整个进程树；命令仍可能读取父目录、写工作区外路径或联网，未做 OS 级隔离。

    Windows 默认 cmd.exe，macOS/Linux 默认 /bin/sh。PowerShell 语法请显式调用
    powershell.exe 或 pwsh。结果包含实际 shell、exit_code 与输出编码，取消也会清理后代。

    command: 要执行的 shell 命令（工作目录自动设为 vault 根目录）
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    timeout_seconds: 默认 120 秒，范围 1–600；cargo check、构建、测试等长任务按需传 600。
    在大目录（如 $HOME）找文件/文件夹用 mdfind（macOS Spotlight，秒级）或把 -maxdepth 收紧，
    不要写 find "$HOME" -maxdepth 6：本机实测 6 层约 106 秒，必然超时且缓冲后可能看不到输出。
    必须直接执行并等待命令完成，不要使用 start /B、nohup、后台 &、Start-Process 等
    绕过等待；工具结束/超时/取消都会清理后代，不能由本工具启动持久后台服务。
    禁止用 taskkill / Stop-Process / kill 等自行终止进程，取消交给运行时。
    在 Trilobite 自身源码内运行时，Cargo 输出已自动隔离；不要覆盖其构建目录或杀进程清锁。
    """
    cmd_lower = command.lower()
    for blocked in _SHELL_BLOCKLIST:
        if blocked in cmd_lower:
            return f"命令被安全策略拦截：包含禁用模式 '{blocked}'"
    try:
        vault = _vault_path()
    except ValueError as e:
        return str(e)
    try:
        return await run_shell(command, str(vault), timeout_seconds, MAX_SHELL_OUTPUT)
    except Exception as e:
        return f"执行错误: {e}"


# ── python_repl ─────────────────────────────────────────────────────────────

@tool
def python_repl(code: str, purpose: str = "") -> str:
    """执行 Python 代码（10s 超时，print() 输出会被捕获返回）。

    能力边界：**不是隔离沙箱**。内置函数做了收窄，但代码仍可 import 本机模块、读写任意
    路径、启动进程并访问网络，权限与 sidecar 进程相同。禁止用它绕过程序目录授权，也不要
    用它代替 shell_exec / shell_exec_global 执行命令行。

    【重要：Matplotlib 绘图规范】
    若要在 Python 代码中绘制图表，严禁直接使用 plt.savefig("xxx.png") 保存至本地（这会导致图片生成在项目根目录且无法在笔记中预览）。
    正确的做法是：
    1. 将图表保存到内存中，并通过 host_client 注册为 vault 资产：
       import io
       from tlb_agent.core import host_client
       buf = io.BytesIO()
       plt.savefig(buf, format="png", bbox_inches="tight")
       res = host_client.save_asset(buf.getvalue(), "image/png", original_name="chart_name.png")
       print(res["markdown_path"])  # 打印出 markdown_path 以便在后续生成的笔记中使用。
    2. 或者如果已经用 plt.savefig("temp.png") 保存到本地，必须立即调用 save_local_image_to_vault("temp.png") 导入并获取 markdown_path。

    长耗时任务请改用 start_python_job + check_job / kill_job。

    code: 要执行的 Python 代码
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    """
    safe_builtins = build_python_builtins()
    result: dict = {"output": "", "error": None}

    def _run() -> None:
        # 字体配置留给子进程 worker：主线程同步扫描系统字体会显著超过 10s 预算
        output, error = exec_sandboxed(code, safe_builtins)
        result["output"] = output
        result["error"] = error

    thread = Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=10)

    if thread.is_alive():
        return "执行超时（10s）"
    if result["error"]:
        return f"执行错误: {result['error']}"
    return result["output"].strip() or "(无输出)"


# ── filesystem tools ─────────────────────────────────────────────────────────

@tool
def filesystem_read(path: str, encoding: str = "auto") -> str:
    """读取 vault 目录内的文件内容（不允许路径穿越到 vault 之外）。

    path: 相对于 vault 根目录的路径
    encoding: auto 支持 UTF-8 与 UTF-16 BOM；GBK/无 BOM UTF-16 必须显式指定。
    """
    try:
        target = _safe_path(path)
        if not target.exists():
            return f"文件不存在: {path}"
        if not target.is_file():
            return f"不是文件: {path}"
        if target.stat().st_size > 2 * 1024 * 1024:
            return "too large：请缩小文件范围"
        content = decode_text(target.read_bytes(), encoding)[0]
        if len(content) > 50_000:
            content = content[:50_000] + "\n...[内容已截断，超过 50000 字符]"
        return content
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"读取错误: {e}"


@tool
def filesystem_write(path: str, content: str) -> str:
    """在 vault 目录内写入文件（不允许路径穿越到 vault 之外）。

    path: 相对于 vault 根目录的路径
    content: 要写入的文本内容

    注意：此工具已弃用；写入应优先使用 always-on 的 write_file / edit_file
    （走 Rust 单写入者与索引），本工具仅用于 agent-scratch 等临时文件。
    """
    try:
        rel = path.replace("\\", "/").lstrip("/")
        if rel.endswith(".md") or rel.endswith(".markdown"):
            return "禁止用本工具写入 .md 文件，请使用 write_file 或 edit_file"
        if rel.startswith((".trilobite/", ".inknote/")):
            return "禁止写入 .trilobite/ 或 .inknote/ 逻辑目录，请用 host 资产接口写入数据根"
        target = _safe_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"已写入: {path}（{len(content)} 字节）"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"写入错误: {e}"


@tool
def filesystem_list(directory: str = "") -> str:
    """列出 vault 目录内的文件和子目录（不允许路径穿越到 vault 之外）。

    directory: 相对于 vault 根目录的子目录路径（默认为 vault 根目录）
    """
    try:
        vault = _vault_path()
        target = _safe_path(directory) if directory else vault
        if not target.exists():
            return f"目录不存在: {directory or '.'}"
        if not target.is_dir():
            return f"不是目录: {directory}"
        entries = []
        for item in sorted(target.iterdir()):
            rel = item.relative_to(vault)
            kind = "dir" if item.is_dir() else "file"
            entries.append(f"[{kind}] {rel}")
        return "\n".join(entries) if entries else "（空目录）"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"列举错误: {e}"


# ── shell_exec_global ────────────────────────────────────────────────────────

@tool
async def shell_exec_global(
    command: str,
    cwd: str = "",
    purpose: str = "",
    timeout_seconds: Annotated[int, Field(ge=1, le=MAX_SHELL_TIMEOUT)] = DEFAULT_SHELL_TIMEOUT,
) -> str:
    """在任意目录执行 shell 命令（只读命令免授权；其余按可信根策略请求授权）。

    command: 要执行的 shell 命令
    cwd:     工作目录（绝对路径；为空则使用系统临时目录）
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
    timeout_seconds: 默认 120 秒，范围 1–600；编译/测试等长任务按需传 600。
    在大目录（如 $HOME）找文件/文件夹用 mdfind（macOS Spotlight，秒级）或把 -maxdepth 收紧，
    不要写 find "$HOME" -maxdepth 6：本机实测 6 层约 106 秒，必然超时且缓冲后可能看不到输出。

    与 shell_exec 的区别：工作目录不限于 vault，可访问系统任意位置。
    授权规则：只读命令（dir/type/where/Get-ChildItem 等）在任意目录免授权；脚本类命令
    （pnpm/npm/cargo/python 等）仅在可信根内免授权；其余命令调用前会弹出用户授权对话框。
    不要因为"可能需要授权"就改用 python_repl 绕过，那条路不受可信根策略约束。
    Windows 默认 cmd.exe，macOS/Linux 默认 /bin/sh；PowerShell 语法请显式调用
    powershell.exe 或 pwsh。超时/取消后清理整个命令树；返回 exit_code 与有界输出。
    必须直接执行，不要用 start /B、nohup、后台 &、Start-Process 绕过等待；
    工具结束也会清理后代，不能启动持久后台服务。超时保留已输出日志并返回失败。
    禁止用 taskkill / Stop-Process / kill 等自行终止进程，取消交给运行时。
    cwd 在 Trilobite 自身源码内时 Cargo 输出自动隔离；不要覆盖其构建目录或杀进程清锁。
    """
    import tempfile
    cmd_lower = command.lower()
    for blocked in _SHELL_BLOCKLIST:
        if blocked in cmd_lower:
            return f"命令被安全策略拦截：包含禁用模式 '{blocked}'"
    work_dir = cwd if cwd else tempfile.gettempdir()
    try:
        return await run_shell(command, work_dir, timeout_seconds, MAX_SHELL_OUTPUT)
    except Exception as e:
        return f"执行错误: {e}"


# ── curl_fetch ───────────────────────────────────────────────────────────────

@tool
def curl_fetch(url: str, extra_args: str = "", purpose: str = "") -> str:
    """使用 curl 获取 URL 内容（需用户授权）。

    url:        目标 URL
    extra_args: 额外的 curl 参数（如 "-H 'Authorization: Bearer xxx'" 或 "-X POST -d '{...}'"）
      单/双引号用于包裹参数；Windows 路径反斜杠原样保留，JSON 建议用单引号包裹。
    purpose:    一句话说明本次请求的目的（仅用于前端卡片展示，不影响执行）

    适合需要自定义请求头、POST 数据、下载文件等场景。调用前需用户授权。
    """
    import tempfile
    try:
        cmd_parts = [executable("curl"), "-sL", "--max-time", "30", *split_args(extra_args), "--url", url]
        code, output, encoding = run_download(cmd_parts, tempfile.gettempdir(), 35)
        prefix = "执行错误: " if code else ""
        return f"{prefix}curl exit_code={code} encoding={encoding}\n{output}"
    except subprocess.TimeoutExpired:
        return "执行错误: curl 超时（35s 进程预算，默认网络预算 30s）"
    except Exception as e:
        return f"执行错误: curl {e}"


# ── wget_download ────────────────────────────────────────────────────────────

@tool
def wget_download(url: str, dest: str = "", extra_args: str = "", purpose: str = "") -> str:
    """使用 wget 下载文件到 vault 目录（需用户授权）。

    url:        下载 URL
    dest:       目标文件名（相对于 vault 根目录；为空则 wget 自动命名）
    extra_args: 额外 wget 参数（如 "--no-check-certificate"）
      单/双引号用于包裹参数，Windows 路径反斜杠原样保留；缺少 wget 明确 unavailable。
    purpose:    一句话说明本次下载的目的（仅用于前端卡片展示，不影响执行）

    下载完成后文件保存在 vault 内，可用 read_text/read_pdf 等工具读取。调用前需用户授权。
    """
    try:
        vault = _vault_path()
        cmd_parts = [executable("wget"), "-q", "--timeout=30", *split_args(extra_args)]
        if dest:
            target = resolve_in_root(dest, vault)
            target.parent.mkdir(parents=True, exist_ok=True)
            cmd_parts.extend(["-O", str(target)])
        cmd_parts.extend(["--", url])
        code, output, encoding = run_download(cmd_parts, str(vault), 60)
        if code == 0:
            saved = f" → {dest}" if dest else ""
            return f"下载成功{saved} exit_code=0 encoding={encoding}"
        return f"执行错误: wget exit_code={code} encoding={encoding}\n{output}"
    except subprocess.TimeoutExpired:
        return "执行错误: wget 超时（60s）"
    except ValueError as e:
        return f"执行错误: wget {e}"
    except Exception as e:
        return f"执行错误: wget {e}"
