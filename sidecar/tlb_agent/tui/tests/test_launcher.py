"""``tlb_agent.tui.launcher`` 的单测：不真起进程，全部 monkeypatch。

覆盖四条：端口文件解析、env 剥离清单、复用判定、缺配置的报错文案。
另加 Host 中介工具降级提示（``render.host_only_hint``）的映射用例。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tlb_agent.tui import launcher
from tlb_agent.tui.instance import Instance
from tlb_agent.tui.render import host_only_hint


class FakeProc:
    """够用的 ``Popen`` 替身：``poll`` 返回预设退出码，``terminate`` 视为已退出。"""

    def __init__(self, pid: int = 4321, exit_code: int | None = None) -> None:
        self.pid = pid
        self.exit_code = exit_code
        self.returncode = exit_code
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True
        self.exit_code = 0
        self.returncode = 0

    def kill(self) -> None:
        self.killed = True
        self.exit_code = -9
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        if self.exit_code is None:
            raise subprocess.TimeoutExpired(cmd="sidecar", timeout=timeout or 0)
        return self.exit_code


# ── 端口文件解析 ────────────────────────────────────────────────────────────


def test_read_port_accepts_valid_number(tmp_path: Path) -> None:
    path = tmp_path / launcher.TUI_PORT_FILE_NAME
    path.write_text("63768\n", encoding="utf-8")
    assert launcher.read_port(path) == 63768


@pytest.mark.parametrize(
    "payload",
    ["", "   ", "abc", "-1", "0", "70000", "123abc"],
)
def test_read_port_rejects_garbage(tmp_path: Path, payload: str) -> None:
    path = tmp_path / launcher.TUI_PORT_FILE_NAME
    path.write_text(payload, encoding="utf-8")
    assert launcher.read_port(path) is None


def test_read_port_missing_file_is_none(tmp_path: Path) -> None:
    assert launcher.read_port(tmp_path / "nope.port") is None


def test_port_file_name_is_not_host_port_file() -> None:
    """独立实例的端口文件必须和 Host 的 ``sidecar.port`` 分开，否则会踩到 GUI 实例。"""
    assert launcher.TUI_PORT_FILE_NAME != "sidecar.port"
    assert launcher.TUI_PORT_FILE_NAME.endswith(".port")


# ── env 剥离清单 ────────────────────────────────────────────────────────────


def _base_env() -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "TLB_HOST_PORT": "63768",
        "TLB_HOST_TOKEN": "host-token-should-be-stripped",
        "TLB_PARENT_PID": "42484",
        "TLB_PORT_FILE": "/Users/x/.trilobite-dev/run/sidecar.port",
        "TLB_VOICE_SESSION_TOKEN": "voice-token-should-be-stripped",
        "TLB_LLM_PROVIDER": "opencode",
        "TLB_LLM_MODEL": "some-model",
        "TLB_LLM_BASE_URL": "https://example.invalid/v1",
        "TLB_API_KEY": "key-should-survive",
    }


def test_build_sidecar_env_strips_host_variables(tmp_path: Path) -> None:
    port_file = tmp_path / "run" / launcher.TUI_PORT_FILE_NAME
    env = launcher.build_sidecar_env(_base_env(), tmp_path, port_file)

    for name in launcher.STRIP_ENV:
        if name == "TLB_PORT_FILE":
            continue  # 它是「被替换」而不是「消失」，单独断言
        assert name not in env, f"{name} 必须被剥掉"
    # 逐个点名，避免将来 STRIP_ENV 被误改而测试仍然通过
    assert "TLB_HOST_PORT" not in env
    assert "TLB_HOST_TOKEN" not in env
    assert "TLB_PARENT_PID" not in env
    assert "TLB_VOICE_SESSION_TOKEN" not in env
    # 继承来的 TLB_PORT_FILE 指向 Host 的 sidecar.port，必须被换成我们自己的
    assert env["TLB_PORT_FILE"] == str(port_file)
    assert env["TLB_PORT_FILE"] != _base_env()["TLB_PORT_FILE"]
    assert "sidecar.port" not in env["TLB_PORT_FILE"].replace(
        launcher.TUI_PORT_FILE_NAME, ""
    )


def test_build_sidecar_env_keeps_llm_configuration(tmp_path: Path) -> None:
    port_file = tmp_path / "run" / launcher.TUI_PORT_FILE_NAME
    env = launcher.build_sidecar_env(_base_env(), tmp_path, port_file)

    assert env["TLB_LLM_PROVIDER"] == "opencode"
    assert env["TLB_LLM_MODEL"] == "some-model"
    assert env["TLB_LLM_BASE_URL"] == "https://example.invalid/v1"
    assert env["TLB_API_KEY"] == "key-should-survive"
    assert env["PATH"] == "/usr/bin:/bin"


def test_build_sidecar_env_pins_data_root(tmp_path: Path) -> None:
    port_file = tmp_path / "run" / launcher.TUI_PORT_FILE_NAME
    env = launcher.build_sidecar_env({"TRILOBITE_DATA_DIR": "/elsewhere"}, tmp_path, port_file)
    assert env["TRILOBITE_DATA_DIR"] == str(tmp_path)


def test_build_sidecar_env_does_not_mutate_input(tmp_path: Path) -> None:
    base = _base_env()
    snapshot = dict(base)
    launcher.build_sidecar_env(base, tmp_path, tmp_path / "p.port")
    assert base == snapshot


# ── 缺配置 ──────────────────────────────────────────────────────────────────


def test_config_problem_when_nothing_configured() -> None:
    message = launcher.config_problem({})
    assert message is not None
    # 提示必须点名要设哪些变量，并给出示例
    assert "TLB_API_KEY" in message
    assert "TLB_LLM_PROVIDER" in message
    assert "TLB_LLM_MODEL" in message
    assert "TLB_LLM_BASE_URL" in message
    assert "export" in message
    assert "不启动 TUI" in message


def test_config_problem_blank_key_counts_as_missing() -> None:
    env = {"TLB_API_KEY": "   "}
    assert launcher.config_problem(env) is not None


def test_config_problem_ok_with_api_key() -> None:
    assert launcher.config_problem({"TLB_API_KEY": "k"}) is None


def test_config_problem_ok_with_local_llm_triplet() -> None:
    env = {
        "TLB_LLM_PROVIDER": "ollama",
        "TLB_LLM_MODEL": "qwen",
        "TLB_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
    }
    assert launcher.config_problem(env) is None


def test_config_problem_partial_triplet_without_key() -> None:
    env = {"TLB_LLM_PROVIDER": "ollama", "TLB_LLM_MODEL": "qwen"}
    assert launcher.config_problem(env) is not None


# ── 复用判定 ────────────────────────────────────────────────────────────────


def _instance(port: int = 63768) -> Instance:
    return Instance(
        base_url=f"http://127.0.0.1:{port}",
        port=port,
        source="instance-receipt",
        data_root=Path("/tmp/tlb-data"),
        host_pid=42484,
        sidecar_pid=44117,
    )


def test_main_reuses_live_instance(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    calls: list[int] = []

    monkeypatch.setattr(launcher, "discover", lambda **_: _instance())
    monkeypatch.setattr(
        launcher, "run_tui", lambda port, **_: calls.append(port) or 0
    )

    def _no_start(**_kwargs):  # pragma: no cover - 走到就说明复用判定错了
        raise AssertionError("复用现有实例时不得自起 sidecar")

    monkeypatch.setattr(launcher, "start_sidecar", _no_start)

    assert launcher.main([]) == 0
    assert calls == [63768]
    out = capsys.readouterr().out
    assert "复用现有实例" in out
    assert "63768" in out
    assert "instance-receipt" in out


def test_main_no_reuse_skips_discovery(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    started: list[dict] = []
    proc = FakeProc()
    handle = open(tmp_path / "log.txt", "w", encoding="utf-8")

    def _discover(**_kwargs):  # pragma: no cover - 走到就说明 --no-reuse 没生效
        raise AssertionError("--no-reuse 不得去发现已有实例")

    def _start(**kwargs):
        started.append(kwargs)
        return proc, handle

    monkeypatch.setattr(launcher, "discover", _discover)
    monkeypatch.setattr(launcher, "start_sidecar", _start)
    monkeypatch.setattr(launcher, "wait_for_sidecar", lambda *a, **k: 55555)
    monkeypatch.setattr(launcher, "run_tui", lambda port, **_: 0)
    monkeypatch.setattr(launcher, "stop_sidecar", lambda p, **k: "已退出")
    monkeypatch.setattr(launcher, "pid_alive", lambda pid: False)
    monkeypatch.setattr(launcher, "stray_sidecars", lambda: [])
    monkeypatch.setenv("TLB_API_KEY", "k")

    assert launcher.main(["--no-reuse", "--data-root", str(tmp_path)]) == 0
    assert len(started) == 1
    env = started[0]["env"]
    assert env["TLB_PORT_FILE"] == str(tmp_path / "run" / launcher.TUI_PORT_FILE_NAME)
    assert env["TRILOBITE_DATA_DIR"] == str(tmp_path)


def test_main_missing_config_exits_nonzero_without_tui(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    for name in ("TLB_API_KEY", "TLB_LLM_PROVIDER", "TLB_LLM_MODEL", "TLB_LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)

    def _never(**_kwargs):  # pragma: no cover - 缺配置时不得起任何进程
        raise AssertionError("缺配置时不得启动 sidecar")

    monkeypatch.setattr(launcher, "discover", lambda **_: (_ for _ in ()).throw(
        launcher.InstanceNotFound("nope")
    ))
    monkeypatch.setattr(launcher, "start_sidecar", _never)
    monkeypatch.setattr(launcher, "run_tui", _never)

    code = launcher.main(["--data-root", str(tmp_path)])
    assert code != 0
    err = capsys.readouterr().err
    assert "TLB_API_KEY" in err
    assert "不启动 TUI" in err


def test_main_reports_sidecar_failure_with_log_tail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    proc = FakeProc(exit_code=1)
    handle = open(tmp_path / "log.txt", "w", encoding="utf-8")

    monkeypatch.setattr(launcher, "discover", lambda **_: (_ for _ in ()).throw(
        launcher.InstanceNotFound("nope")
    ))
    monkeypatch.setattr(launcher, "start_sidecar", lambda **_: (proc, handle))
    monkeypatch.setattr(launcher, "stop_sidecar", lambda p, **k: "已退出")
    monkeypatch.setattr(launcher, "run_tui", lambda port, **_: pytest.fail("不该起 TUI"))
    monkeypatch.setenv("TLB_API_KEY", "k")

    code = launcher.main(["--data-root", str(tmp_path)])
    assert code != 0
    err = capsys.readouterr().err
    assert "提前退出" in err
    assert str(tmp_path / "run" / launcher.SIDECAR_LOG_NAME) in err


# ── 等端口 / 清理 ───────────────────────────────────────────────────────────


def test_wait_for_sidecar_returns_port_when_healthy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    port_file = tmp_path / launcher.TUI_PORT_FILE_NAME
    port_file.write_text("55555", encoding="utf-8")
    monkeypatch.setattr(launcher, "probe_health", lambda *a, **k: True)
    assert launcher.wait_for_sidecar(port_file, FakeProc(), tmp_path / "log") == 55555


def test_wait_for_sidecar_times_out_with_log_tail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log"
    log.write_text("line-a\nline-b\nboom: missing TLB_API_KEY\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "probe_health", lambda *a, **k: False)
    with pytest.raises(launcher.LauncherError) as excinfo:
        launcher.wait_for_sidecar(tmp_path / "absent.port", FakeProc(), log, timeout=0.3)
    assert "boom: missing TLB_API_KEY" in str(excinfo.value)


def test_stop_sidecar_sigterm_path(tmp_path: Path) -> None:
    proc = FakeProc()
    outcome = launcher.stop_sidecar(proc, grace=0.1)
    assert proc.terminated is True
    assert proc.killed is False
    assert "退出" in outcome


def test_stop_sidecar_already_dead() -> None:
    outcome = launcher.stop_sidecar(FakeProc(exit_code=0), grace=0.1)
    assert "自行退出" in outcome


def test_sidecar_marker_is_pgrep_friendly() -> None:
    """``pgrep -f`` 的 pattern 不能以 ``-`` 开头，否则会被当成选项。"""
    assert not launcher.SIDECAR_MARKER.startswith("-")
    assert " " not in launcher.SIDECAR_MARKER


def test_sidecar_dir_points_at_sidecar_package() -> None:
    directory = launcher.sidecar_dir()
    assert (directory / "main.py").is_file()


# ── Host 中介工具降级提示 ───────────────────────────────────────────────────


def test_host_only_hint_for_screenshot() -> None:
    hint = host_only_hint("capture_screen", "工具执行错误：host unavailable")
    assert hint is not None
    assert "截屏" in hint
    assert "请回 GUI" in hint


def test_host_only_hint_for_camera() -> None:
    hint = host_only_hint("inspect_camera", "ConnectError")
    assert hint is not None and "摄像头" in hint


def test_host_only_hint_unknown_tool_with_host_marker() -> None:
    hint = host_only_hint("some_db_tool", "无法连接 Host：TLB_HOST_TOKEN 未设置")
    assert hint is not None
    assert "该能力" in hint


def test_host_only_hint_plain_failure_is_none() -> None:
    """普通工具失败（参数错、命令非零退出）不该被说成「独立模式不支持」。"""
    assert host_only_hint("shell_exec", "工具执行错误：command not found") is None
    assert host_only_hint("read_file", "工具执行错误：file not found") is None


def test_host_only_hint_ignores_known_tool_success_text() -> None:
    """调用方只在失败时调用；这里确认映射本身不会把成功文本变成提示。"""
    assert host_only_hint("unknown_tool", "全部成功") is None


# ── --help 覆盖面 ───────────────────────────────────────────────────────────


def test_help_mentions_required_flags(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        launcher.build_parser().parse_args(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for flag in (
        "--no-reuse",
        "--port",
        "--data-root",
        "--resume",
        "--list-sessions",
        "--keep",
    ):
        assert flag in out, f"--help 必须覆盖 {flag}"
