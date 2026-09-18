"""高权限工具 + filesystem 工具（仅 vault 目录内操作）。

工具列表：
  shell_exec       — 在 vault 目录内执行 shell 命令（高权限，默认 OFF）
  python_repl      — 执行受限 Python 代码（高权限，默认 OFF）
  filesystem_read  — 读取 vault 内文件（默认 OFF）
  filesystem_write — 写入 vault 内文件（默认 OFF）
  filesystem_list  — 列出 vault 内目录（默认 OFF）

所有 filesystem 工具均做路径沙箱：不允许穿越到 vault 之外。
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
from pathlib import Path
from threading import Thread

from langchain_core.tools import tool

from tlb_agent.tools.sandbox_common import (
    build_python_builtins,
    exec_sandboxed,
    maybe_setup_matplotlib,
)


def _vault_path() -> Path:
    from tlb_agent.core.settings import AgentSettings

    s = AgentSettings()
    if not s.tlb_vault_path:
        raise ValueError("vault path 未配置（TLB_VAULT_PATH 未设置）")
    return Path(s.tlb_vault_path).resolve()


def _safe_path(rel: str) -> Path:
    """将相对路径解析到 vault 内，路径穿越时抛出 ValueError。"""
    vault = _vault_path()
    target = (vault / rel).resolve()
    if not str(target).startswith(str(vault)):
        raise ValueError(f"路径不在 vault 范围内: {rel}")
    return target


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


def _kill_process_group(pid: int, sig: int) -> None:
    try:
        pgid = os.getpgid(pid)
    except OSError:
        pgid = pid
    with contextlib.suppress(OSError):
        os.killpg(pgid, sig)


async def _terminate_process_group(proc) -> None:
    """Terminate the whole process group so child shells do not survive."""
    _kill_process_group(proc.pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(proc.wait(), timeout=1.0)
        return
    except (asyncio.TimeoutError, ProcessLookupError):
        pass
    _kill_process_group(proc.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        await proc.wait()


def _truncate_output(text: str) -> str:
    if len(text) <= MAX_SHELL_OUTPUT:
        return text
    return text[:MAX_SHELL_OUTPUT] + f"\n…[输出已截断，共 {len(text)} 字符]"


@tool
async def shell_exec(command: str, purpose: str = "") -> str:
    """在 vault 目录内执行 shell 命令。

    边界说明：**未沙箱化**。仅做 cwd 限定（vault 根）、高危模式拦截、30s 超时后终止
    整个进程组；命令仍可能读取父目录、写工作区外路径或联网，未做 OS 级隔离。

    command: 要执行的 shell 命令（工作目录自动设为 vault 根目录）
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）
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
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=str(vault),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as e:
        return f"执行错误: {e}"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
    except asyncio.TimeoutError:
        await _terminate_process_group(proc)
        return "命令执行超时（30s，已终止整个进程组）"
    except asyncio.CancelledError:
        await _terminate_process_group(proc)
        raise
    output = (out or b"").decode("utf-8", errors="replace")
    return _truncate_output(output).strip() or "(无输出)"


# ── python_repl ─────────────────────────────────────────────────────────────

@tool
def python_repl(code: str, purpose: str = "") -> str:
    """执行 Python 代码（沙箱：受限内置函数 + 10s 超时，print() 输出会被捕获返回）。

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
        maybe_setup_matplotlib(code)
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
def filesystem_read(path: str) -> str:
    """读取 vault 目录内的文件内容（不允许路径穿越到 vault 之外）。

    path: 相对于 vault 根目录的路径
    """
    try:
        target = _safe_path(path)
        if not target.exists():
            return f"文件不存在: {path}"
        if not target.is_file():
            return f"不是文件: {path}"
        content = target.read_text(encoding="utf-8", errors="replace")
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
        if rel.startswith(".inknote/"):
            return "禁止写入工作区 .inknote/ 目录，应用数据已迁移到 ~/.trilobite"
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
def shell_exec_global(command: str, cwd: str = "", purpose: str = "") -> str:
    """在任意目录执行 shell 命令（需用户授权；高危命令仍被拦截）。

    command: 要执行的 shell 命令
    cwd:     工作目录（绝对路径；为空则使用系统临时目录）
    purpose: 一句话说明本次执行的目的（仅用于前端卡片展示，不影响执行）

    与 shell_exec 的区别：工作目录不限于 vault，可访问系统任意位置。
    调用前需通过用户授权对话框确认。
    """
    import tempfile
    cmd_lower = command.lower()
    for blocked in _SHELL_BLOCKLIST:
        if blocked in cmd_lower:
            return f"命令被安全策略拦截：包含禁用模式 '{blocked}'"
    work_dir = cwd if cwd else tempfile.gettempdir()
    try:
        result = subprocess.run(
            command,
            shell=True,  # noqa: S602
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )
        output = result.stdout or ""
        if result.stderr:
            output += f"\n[stderr]: {result.stderr}"
        return output.strip() or "(无输出)"
    except subprocess.TimeoutExpired:
        return "命令执行超时（60s）"
    except Exception as e:
        return f"执行错误: {e}"


# ── curl_fetch ───────────────────────────────────────────────────────────────

@tool
def curl_fetch(url: str, extra_args: str = "", purpose: str = "") -> str:
    """使用 curl 获取 URL 内容（需用户授权）。

    url:        目标 URL
    extra_args: 额外的 curl 参数（如 "-H 'Authorization: Bearer xxx'" 或 "-X POST -d '{...}'"）
    purpose:    一句话说明本次请求的目的（仅用于前端卡片展示，不影响执行）

    适合需要自定义请求头、POST 数据、下载文件等场景。调用前需用户授权。
    """
    import shlex
    import tempfile
    cmd_parts = ["curl", "-sL", "--max-time", "30", url]
    if extra_args:
        cmd_parts.extend(shlex.split(extra_args))
    try:
        result = subprocess.run(
            cmd_parts,
            capture_output=True,
            text=True,
            timeout=35,
            cwd=tempfile.gettempdir(),
        )
        output = result.stdout or ""
        if result.returncode != 0 and result.stderr:
            output += f"\n[curl error]: {result.stderr.strip()}"
        if len(output) > 50_000:
            output = output[:50_000] + "\n...[已截断]"
        return output or "(无输出)"
    except subprocess.TimeoutExpired:
        return "curl 超时（30s）"
    except Exception as e:
        return f"curl 执行错误: {e}"


# ── wget_download ────────────────────────────────────────────────────────────

@tool
def wget_download(url: str, dest: str = "", extra_args: str = "", purpose: str = "") -> str:
    """使用 wget 下载文件到 vault 目录（需用户授权）。

    url:        下载 URL
    dest:       目标文件名（相对于 vault 根目录；为空则 wget 自动命名）
    extra_args: 额外 wget 参数（如 "--no-check-certificate"）
    purpose:    一句话说明本次下载的目的（仅用于前端卡片展示，不影响执行）

    下载完成后文件保存在 vault 内，可用 read_text/read_pdf 等工具读取。调用前需用户授权。
    """
    import shlex
    try:
        vault = _vault_path()
        cmd_parts = ["wget", "-q", "--timeout=30", url]
        if dest:
            target = (vault / dest).resolve()
            if not str(target).startswith(str(vault)):
                return f"目标路径不在 vault 范围内: {dest}"
            target.parent.mkdir(parents=True, exist_ok=True)
            cmd_parts.extend(["-O", str(target)])
        if extra_args:
            cmd_parts.extend(shlex.split(extra_args))
        result = subprocess.run(
            cmd_parts,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(vault),
        )
        if result.returncode == 0:
            saved = f" → {dest}" if dest else ""
            return f"下载成功{saved}"
        return f"下载失败: {result.stderr.strip() or '未知错误'}"
    except subprocess.TimeoutExpired:
        return "wget 超时（60s）"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"wget 执行错误: {e}"
