"""Trilobite Agent sidecar entry point.

The Rust host passes ``TLB_PORT_FILE``. The sidecar binds an OS-assigned
loopback port (``127.0.0.1:0``) itself, writes the actual port to that file,
and only then starts serving — eliminating the host-side
"probe free port, release, let the child bind" race.
"""
import logging
import os
import signal
import socket
import sys
import threading
import time

logger = logging.getLogger("tlb_agent.sidecar")


def _write_port_file(path: str, port: int) -> None:
    """Atomically publish the bound port so the host never reads a partial value."""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="ascii") as handle:
        handle.write(str(port))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _serve(app, context: str) -> None:
    import uvicorn

    port_file = os.environ.get("TLB_PORT_FILE", "").strip()
    if not port_file:
        # Backward-compatible fallback for launchers that still pin a port.
        port = int(os.environ.get("TLB_PORT", 8765))
        logger.info("sidecar serving port=%s %s", port, context)
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=port,
            log_level="info",
            log_config=None,
        )
        return

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    _write_port_file(port_file, port)
    logger.info("sidecar serving port=%s %s", port, context)
    uvicorn.Server(
        uvicorn.Config(app, log_level="info", log_config=None)
    ).run(sockets=[sock])


def _watch_parents(tauri_pid: int, bootstrap_pid: int) -> None:
    """Terminate self when Tauri or the process that launched this server is gone.

    Handles the case where Tauri is killed with SIGKILL/SIGTERM during dev
    hot-reload or a crash — in those cases Rust Drop handlers don't run and
    kill_on_drop has no effect. Rust passes its PID explicitly, while watching
    the immediate parent also covers launch wrappers and sidecar restarts.
    """
    while True:
        time.sleep(2)
        if not _parents_alive((tauri_pid, bootstrap_pid)):
            print("[sidecar] supervisor process gone, shutting down", flush=True)
            # SIGTERM lets uvicorn shut down gracefully (closes connections,
            # runs lifespan teardown) which gives Playwright a chance to close
            # browsers before the process exits.
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1)
            sys.exit(0)


def _parent_alive(pid: int) -> bool:
    """Cross-platform parent liveness check.

    On Windows, ``os.kill(pid, 0)`` often raises PermissionError even when the
    process exists, which would falsely kill the sidecar. Use OpenProcess instead.
    """
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but we can't signal it.
        return True


def _resolve_tauri_pid(raw_pid: str | None, bootstrap_pid: int) -> int:
    """Use Rust's explicit PID, with a safe fallback for older dev launchers."""
    try:
        pid = int((raw_pid or "").strip())
        if pid > 0:
            return pid
    except ValueError:
        pass
    return bootstrap_pid


def _parents_alive(
    parent_pids: tuple[int, ...],
    checker=_parent_alive,
) -> bool:
    """All unique supervisor processes must remain alive."""
    return all(checker(pid) for pid in dict.fromkeys(parent_pids))


def main() -> int:
    from tlb_agent.core.observability import configure_logging

    configure_logging()
    from tlb_agent.autonomy.sensors.log_errors import install_log_error_sensor

    install_log_error_sensor()
    from tlb_agent.component_runtime import activate_component

    activate_component("science")
    from tlb_agent.server import app

    provider = os.environ.get("TLB_LLM_PROVIDER", "(unset)")
    model = os.environ.get("TLB_LLM_MODEL", "(unset)")
    has_key = bool(os.environ.get("TLB_API_KEY", "").strip())
    context = f"provider={provider} model={model} has_api_key={has_key}"

    bootstrap_pid = os.getppid()
    tauri_pid = _resolve_tauri_pid(
        os.environ.get("TLB_PARENT_PID"),
        bootstrap_pid,
    )
    threading.Thread(
        target=_watch_parents,
        args=(tauri_pid, bootstrap_pid),
        daemon=True,
    ).start()

    _serve(app, context)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
