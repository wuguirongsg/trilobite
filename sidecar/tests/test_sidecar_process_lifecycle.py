from sidecar.main import _parents_alive, _resolve_tauri_pid


def test_explicit_tauri_pid_wins_over_pyinstaller_bootstrap_pid():
    assert _resolve_tauri_pid("12345", 67890) == 12345


def test_invalid_tauri_pid_falls_back_to_bootstrap_pid():
    assert _resolve_tauri_pid("", 67890) == 67890
    assert _resolve_tauri_pid("not-a-pid", 67890) == 67890
    assert _resolve_tauri_pid("-1", 67890) == 67890


def test_all_unique_supervisor_processes_must_remain_alive():
    checked: list[int] = []

    def checker(pid: int) -> bool:
        checked.append(pid)
        return pid != 22

    assert _parents_alive((11, 11), checker=checker)
    assert checked == [11]

    checked.clear()
    assert not _parents_alive((11, 22), checker=checker)
    assert checked == [11, 22]
