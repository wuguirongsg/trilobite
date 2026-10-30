"""一条命令进 TUI：复用运行中的实例，或自起一个独立 sidecar。

``scripts/tlb-tui`` 只是薄壳（定位 venv 解释器 → ``exec python -m tlb_agent.tui.launcher``），
真正的逻辑放在这里，方便单测直接 import 而不用真起进程。

自起实例有三条硬约束，全部是为了不干扰 GUI 实例：

1. 端口文件写 ``<数据根>/run/tui-sidecar.port``，**绝不写** ``run/sidecar.port``
   （后者是 Host 的，覆盖它会让 GUI 的实例发现指向错误端口）；
2. 剥掉继承来的 ``TLB_HOST_PORT`` / ``TLB_HOST_TOKEN`` / ``TLB_PARENT_PID`` /
   ``TLB_PORT_FILE`` / ``TLB_VOICE_SESSION_TOKEN``——留着会让 sidecar 去敲 Host 并鉴权失败，
   或者去监视一个不属于自己的父进程然后在 2 秒内自杀；
3. 退出时 SIGTERM → 最多 10s → SIGKILL，并用 pid 存活检查 + ``pgrep`` 双重复核，不留孤儿。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from .instance import (
    InstanceNotFound,
    default_data_root,
    discover,
    probe_health,
    run_dir,
)

#: 独立实例的端口文件（与 Host 的 ``sidecar.port`` 严格分开）。
TUI_PORT_FILE_NAME = "tui-sidecar.port"
#: sidecar 的输出落到这里；起不来时把尾部打给用户。
SIDECAR_LOG_NAME = "tui-sidecar.log"

#: 从父进程环境里必须剥掉的变量。
STRIP_ENV: tuple[str, ...] = (
    "TLB_HOST_PORT",
    "TLB_HOST_TOKEN",
    "TLB_PARENT_PID",
    "TLB_PORT_FILE",
    "TLB_VOICE_SESSION_TOKEN",
)

#: 本地/无密钥模型只需要这三项齐全。
LLM_ENV: tuple[str, ...] = ("TLB_LLM_PROVIDER", "TLB_LLM_MODEL", "TLB_LLM_BASE_URL")

#: 放在 sidecar 命令行里的无害标记：``main.py`` 不解析 argv，所以它只用来让
#: ``pgrep -f`` 能精确找出「本次启动的」独立 sidecar，做孤儿复核。
SIDECAR_MARKER = "tlb-tui-independent-sidecar"

HEALTH_TIMEOUT_SECONDS = 30.0
SHUTDOWN_GRACE_SECONDS = 10.0
POLL_INTERVAL_SECONDS = 0.1
TAIL_LINES = 20

MISSING_CONFIG_MESSAGE = """\
[tlb-tui] 缺少 LLM 配置，独立 sidecar 起不来，因此不启动 TUI。
请先设置下列环境变量（值不要写进仓库或文档）：

  export TLB_LLM_PROVIDER=opencode
  export TLB_LLM_MODEL=<模型名>
  export TLB_LLM_BASE_URL=<OpenAI 兼容 base_url>
  export TLB_API_KEY=<密钥>

使用本地模型、不需要密钥时，TLB_LLM_PROVIDER / TLB_LLM_MODEL / TLB_LLM_BASE_URL
三项齐全即可。
"""


class LauncherError(RuntimeError):
    """自起独立实例失败（sidecar 提前退出 / 端口迟迟不出现）。"""


# ── 纯函数：环境与端口文件 ──────────────────────────────────────────────────


def build_sidecar_env(
    base: dict[str, str], data_root: Path, port_file: Path
) -> dict[str, str]:
    """由父进程环境派生 sidecar 环境：剥掉 Host 相关项，钉住数据根与端口文件。

    ``TLB_LLM_*`` / ``TLB_API_KEY`` 不在剥除清单里，因此原样继承。
    """
    env = {key: value for key, value in base.items() if key not in STRIP_ENV}
    env["TLB_PORT_FILE"] = str(port_file)
    env["TRILOBITE_DATA_DIR"] = str(data_root)
    return env


def config_problem(env: dict[str, str]) -> str | None:
    """配置是否够起一个独立 sidecar；不够时返回给用户看的提示，够了返回 ``None``。"""
    if (env.get("TLB_API_KEY") or "").strip():
        return None
    if all((env.get(name) or "").strip() for name in LLM_ENV):
        return None
    return MISSING_CONFIG_MESSAGE


def read_port(path: Path) -> int | None:
    """读端口文件；缺失、非数字、越界一律 ``None``（不抛错）。"""
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        port = int(raw)
    except ValueError:
        return None
    return port if 0 < port < 65536 else None


def sidecar_dir() -> Path:
    """``<仓库根>/sidecar``：``main.py`` 所在目录（cwd 必须是它）。"""
    return Path(__file__).resolve().parents[2]


# ── 进程 ────────────────────────────────────────────────────────────────────


def _tail(path: Path, lines: int = TAIL_LINES) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "（没有日志）"
    rows = [row for row in text.splitlines() if row.strip()]
    return "\n".join(rows[-lines:]) if rows else "（日志为空）"


def pid_alive(pid: int) -> bool:
    """跨平台存活检查（Windows 上 ``os.kill`` 语义不同，改用 OpenProcess）。"""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_sidecar(
    port_file: Path,
    proc: subprocess.Popen,
    log_path: Path,
    *,
    timeout: float = HEALTH_TIMEOUT_SECONDS,
) -> int:
    """等端口文件出现且 ``/health`` 返回 200；sidecar 提前退出或超时都抛错并带上日志尾部。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            raise LauncherError(
                f"独立 sidecar 提前退出（exit={code}）。日志尾部（{log_path}）：\n{_tail(log_path)}"
            )
        port = read_port(port_file)
        if port is not None and probe_health(f"http://127.0.0.1:{port}", timeout=1.0):
            return port
        time.sleep(POLL_INTERVAL_SECONDS)
    raise LauncherError(
        f"等了 {timeout:.0f}s 仍没有可用的 sidecar（端口文件 {port_file}）。"
        f"日志尾部：\n{_tail(log_path)}"
    )


def stop_sidecar(proc: subprocess.Popen, *, grace: float = SHUTDOWN_GRACE_SECONDS) -> str:
    """SIGTERM → 最多 ``grace`` 秒 → SIGKILL；返回一句可核对的结果描述。"""
    if proc.poll() is not None:
        return f"sidecar 已自行退出（exit={proc.returncode}）"
    proc.terminate()
    try:
        proc.wait(timeout=grace)
        return f"SIGTERM 后 {grace:.0f}s 内退出（exit={proc.returncode}）"
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return "SIGKILL 后仍未回收，需手工检查"
        return f"SIGTERM 超过 {grace:.0f}s，已 SIGKILL（exit={proc.returncode}）"


def stray_sidecars() -> list[str]:
    """``pgrep -f`` 找出所有带本次标记的独立 sidecar（正常应为空）。"""
    try:
        result = subprocess.run(
            ["pgrep", "-f", SIDECAR_MARKER],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return [row.strip() for row in result.stdout.splitlines() if row.strip()]


def start_sidecar(
    *,
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
) -> tuple[subprocess.Popen, object]:
    """起独立 sidecar 子进程；返回 ``(proc, 日志句柄)``。

    单独抽出来是为了单测能替换它，不必真起进程。
    """
    log_handle = log_path.open("w", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [sys.executable, "main.py", SIDECAR_MARKER],
            cwd=str(cwd),
            env=env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            # 独立会话：终端的 Ctrl-C 只送到 TUI，不会顺手打掉 sidecar。
            start_new_session=True,
        )
    except OSError:
        log_handle.close()
        raise
    return proc, log_handle


def run_tui(
    port: int,
    *,
    cwd: Path,
    data_root: Path,
    resume: str | None = None,
    pass_port: bool = True,
) -> int:
    """起 TUI 子进程并等它退出；返回退出码。

    ``pass_port=False`` 时不给 ``--port``，让 TUI 自己再发现一次——这样状态行能显示真实
    来源（``instance-receipt`` / ``sidecar-port``），而不是笼统的 ``--port``。自起实例时
    必须显式传端口：那时 receipt 指向的是别的（GUI）实例。
    """
    cmd = [sys.executable, "-m", "tlb_agent.tui"]
    if pass_port:
        cmd.extend(["--port", str(port)])
    cmd.extend(["--data-root", str(data_root)])
    if resume is not None:
        cmd.append("--resume")
        if resume:
            cmd.append(resume)
    return subprocess.call(cmd, cwd=str(cwd))


# ── 入口 ────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tlb-tui",
        description=(
            "一条命令进 Trilobite 主智能体的终端界面：优先复用运行中的实例，"
            "没有可用实例时自起一个独立 sidecar。"
        ),
        epilog=(
            "示例：\n"
            "  ./scripts/tlb-tui                 复用运行中的实例，没有就自起\n"
            "  ./scripts/tlb-tui --no-reuse      强制自起独立实例（不碰 GUI 的实例）\n"
            "  ./scripts/tlb-tui --keep          退出后保留自起的 sidecar（打印 pid/端口）\n"
            "  ./scripts/tlb-tui --resume        载入最近一个 TUI 会话\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--no-reuse",
        action="store_true",
        help="不附着已有实例，强制自起一个独立 sidecar",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="附着到指定端口的已有实例（只用于附着，不用于自起实例）",
    )
    parser.add_argument("--data-root", default=None, help="数据根（默认与 sidecar 同解析）")
    parser.add_argument(
        "--resume",
        nargs="?",
        const="",
        default=None,
        help="载入 TUI 会话：省略 id 取最近一个",
    )
    parser.add_argument(
        "--list-sessions", action="store_true", help="列出本机 TUI 会话后退出（不连实例）"
    )
    parser.add_argument(
        "--keep", action="store_true", help="TUI 退出后保留自起的 sidecar（打印 pid 与端口）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_root = Path(args.data_root) if args.data_root else default_data_root()
    root = sidecar_dir()

    if args.list_sessions:
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "tlb_agent.tui",
                "--list-sessions",
                "--data-root",
                str(data_root),
            ],
            cwd=str(root),
        )

    if not args.no_reuse:
        try:
            instance = discover(port=args.port, data_root=data_root)
        except InstanceNotFound:
            instance = None
        if instance is not None:
            print(f"[tlb-tui] 复用现有实例 {instance.describe()}", flush=True)
            return run_tui(
                instance.port, cwd=root, data_root=data_root, resume=args.resume
            )

    problem = config_problem(dict(os.environ))
    if problem is not None:
        print(problem, file=sys.stderr)
        return 3

    rd = run_dir(data_root)
    try:
        rd.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[tlb-tui] 无法创建运行目录 {rd}：{exc}", file=sys.stderr)
        return 1
    port_file = rd / TUI_PORT_FILE_NAME
    log_path = rd / SIDECAR_LOG_NAME
    try:
        port_file.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"[tlb-tui] 无法清理旧端口文件 {port_file}：{exc}", file=sys.stderr)
        return 1

    env = build_sidecar_env(dict(os.environ), data_root, port_file)
    try:
        proc, log_handle = start_sidecar(cwd=root, env=env, log_path=log_path)
    except OSError as exc:
        print(f"[tlb-tui] 启动 sidecar 失败：{exc}", file=sys.stderr)
        return 1

    try:
        port = wait_for_sidecar(port_file, proc, log_path)
    except LauncherError as exc:
        print(f"[tlb-tui] {exc}", file=sys.stderr)
        print(f"[tlb-tui] 清理：{stop_sidecar(proc)}", file=sys.stderr)
        log_handle.close()
        return 1

    print(
        f"[tlb-tui] 已启动独立 sidecar http://127.0.0.1:{port}（pid {proc.pid}）",
        flush=True,
    )
    print(f"[tlb-tui] 端口文件 {port_file}", flush=True)
    print(f"[tlb-tui] sidecar 日志 {log_path}", flush=True)
    print(
        "[tlb-tui] 独立模式：截屏/摄像头/A2UI 原生渲染/app 控制/数据库/项目工作区等 "
        "Host 中介能力不可用，失败时会提示回 GUI。",
        flush=True,
    )

    code = 1
    try:
        code = run_tui(port, cwd=root, data_root=data_root, resume=args.resume)
    finally:
        log_handle.close()
        if args.keep:
            print(
                f"[tlb-tui] --keep：保留 sidecar pid {proc.pid}"
                f"（http://127.0.0.1:{port}，端口文件 {port_file}），结束时请自行终止。",
                flush=True,
            )
        else:
            print(f"[tlb-tui] 清理 sidecar pid {proc.pid}：{stop_sidecar(proc)}", flush=True)
            alive = pid_alive(proc.pid)
            strays = stray_sidecars()
            if not alive and not strays:
                print(
                    f"[tlb-tui] 无孤儿：pid {proc.pid} 已回收，"
                    f"pgrep -f {SIDECAR_MARKER} 无输出",
                    flush=True,
                )
            else:
                print(
                    f"[tlb-tui] 仍有残留：pid_alive({proc.pid})={alive} "
                    f"pgrep={strays or '无'}",
                    flush=True,
                )
            try:
                port_file.unlink()
            except OSError:
                pass
    return code


if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())
