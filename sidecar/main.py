"""InkNote Agent sidecar entry point.

Reads INKNOTE_PORT from env (injected by Rust sidecar.rs) and starts uvicorn.
"""
import os
import signal
import sys
import threading
import time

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
    from inknote_agent.component_runtime import activate_component

    activate_component("science")
    import uvicorn
    from inknote_agent.server import app

    port = int(os.environ.get("INKNOTE_PORT", 8765))
    provider = os.environ.get("INKNOTE_LLM_PROVIDER", "(unset)")
    model = os.environ.get("INKNOTE_LLM_MODEL", "(unset)")
    has_key = bool(os.environ.get("INKNOTE_API_KEY", "").strip())
    print(f"[sidecar] port={port} provider={provider} model={model} has_api_key={has_key}", flush=True)

    bootstrap_pid = os.getppid()
    tauri_pid = _resolve_tauri_pid(
        os.environ.get("INKNOTE_PARENT_PID"),
        bootstrap_pid,
    )
    threading.Thread(
        target=_watch_parents,
        args=(tauri_pid, bootstrap_pid),
        daemon=True,
    ).start()

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
