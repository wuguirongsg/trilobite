"""``tlb_agent.tui.launcher`` 的单测：不真起进程，全部 monkeypatch。

覆盖：端口文件解析、env 剥离清单、复用判定、缺配置的数据根提示、
config.json 读取（provider/model/base_url + llm_profiles 兜底）、工作区注入。
另加 Host 中介工具降级提示（``render.host_only_hint``）的映射用例。
"""

from __future__ import annotations

import json
import signal
import subprocess
from pathlib import Path

import pytest

from tlb_agent.tui import launcher
from tlb_agent.tui.instance import Instance
from tlb_agent.tui.render import host_only_hint
from tlb_agent.tui.workspace import WorkspaceBinding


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


# ── 缺配置 / 读数据根 config.json ───────────────────────────────────────────


def _write_config(data_root: Path, payload: dict) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / launcher.CONFIG_NAME).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_config_problem_starts_with_data_root_hint(tmp_path: Path) -> None:
    """真缺配置时，第一条提示必须是「数据根可能指错了」+ 实际用的数据根与查找路径。"""
    message = launcher.config_problem({}, tmp_path)
    assert message is not None
    first_line = message.splitlines()[0]
    assert launcher.DATA_ROOT_HINT_HEAD in first_line
    assert str(tmp_path) in message
    assert str(tmp_path / launcher.CONFIG_NAME) in message
    # 兜底说明仍在（但不是第一条）
    assert "TLB_API_KEY" in message
    assert "--data-root" in message


def test_config_problem_reads_provider_model_from_config_json(tmp_path: Path) -> None:
    """环境里没有 TLB_LLM_*，但 config.json 有 llm 块 → 够起 sidecar。"""
    _write_config(
        tmp_path,
        {"llm": {"provider": "opencode", "model": "m-1", "base_url": "https://x.invalid/v1"}},
    )
    assert launcher.config_problem({}, tmp_path) is None
    llm = launcher.resolve_llm({}, tmp_path)
    assert (llm.provider, llm.model, llm.base_url) == ("opencode", "m-1", "https://x.invalid/v1")
    assert llm.source.startswith("config:")


def test_config_problem_falls_back_to_llm_profiles(tmp_path: Path) -> None:
    """``llm`` 块缺字段时用 ``llm_profiles`` 的默认条目补齐（provider 优先）。"""
    _write_config(
        tmp_path,
        {
            "llm": {"provider": "kimi"},
            "llm_profiles": {
                "deepseek": {"deepseek-flash": {"model": "deepseek-flash", "base_url": "https://d/v1"}},
                "kimi": {"kimi-k2": {"model": "kimi-k2", "base_url": "https://k/v1"}},
            },
        },
    )
    llm = launcher.resolve_llm({}, tmp_path)
    assert llm.provider == "kimi"
    assert llm.model == "kimi-k2"
    assert llm.base_url == "https://k/v1"
    assert launcher.config_problem({}, tmp_path) is None


def test_config_json_never_supplies_a_key(tmp_path: Path) -> None:
    """密钥只从环境取：config.json 里的 ``api_key_env`` 只当成变量名，不读值。"""
    _write_config(
        tmp_path,
        {
            "llm": {
                "provider": "p",
                "model": "m",
                "base_url": "https://x/v1",
                "api_key_env": "MY_CUSTOM_KEY",
            }
        },
    )
    llm = launcher.resolve_llm({}, tmp_path)
    assert "MY_CUSTOM_KEY" in llm.key_env_names
    # 变量没设置时提示里点的是变量名，不是值
    hint = launcher.key_env_hint({}, llm)
    assert "MY_CUSTOM_KEY" in hint
    assert "未发现" in hint
    assert launcher.key_env_hint({"MY_CUSTOM_KEY": "secret-value"}, llm).count("secret-value") == 0


def test_env_wins_over_config_json(tmp_path: Path) -> None:
    _write_config(tmp_path, {"llm": {"provider": "from-config", "model": "cfg-model"}})
    env = {"TLB_LLM_PROVIDER": "from-env", "TLB_LLM_MODEL": "env-model"}
    llm = launcher.resolve_llm(env, tmp_path)
    assert (llm.provider, llm.model) == ("from-env", "env-model")
    assert llm.source == "mixed"


def test_config_problem_blank_key_counts_as_missing() -> None:
    """空白密钥不再算「配好了」：判定只看 provider/model，密钥缺失只报警不拦。"""
    assert launcher.config_problem({"TLB_API_KEY": "   "}) is not None


def test_config_problem_ok_with_local_llm_triplet(tmp_path: Path) -> None:
    env = {
        "TLB_LLM_PROVIDER": "ollama",
        "TLB_LLM_MODEL": "qwen",
        "TLB_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
    }
    assert launcher.config_problem(env, tmp_path) is None


def test_config_problem_partial_triplet_without_key(tmp_path: Path) -> None:
    env = {"TLB_LLM_PROVIDER": "ollama", "TLB_LLM_MODEL": "qwen"}
    # 三件套缺 base_url 不算致命（本地模型有默认地址）；密钥缺失也只报警。
    assert launcher.config_problem(env, tmp_path) is None
    env_missing_model = {"TLB_LLM_PROVIDER": "ollama"}
    assert launcher.config_problem(env_missing_model, tmp_path) is not None


def test_build_sidecar_env_fills_llm_from_config_and_workspace(tmp_path: Path) -> None:
    """独立实例：config.json 补 LLM 三件套；工作区/项目按启动目录注入，未登记不伪造 id。"""
    port_file = tmp_path / "run" / launcher.TUI_PORT_FILE_NAME
    llm = launcher.LLMSettings(provider="p", model="m", base_url="https://x/v1", source="config:x")
    workspace = tmp_path / "proj"
    workspace.mkdir()
    env = launcher.build_sidecar_env(
        {"TLB_LLM_MODEL": "from-env"},
        tmp_path,
        port_file,
        llm=llm,
        workspace=workspace,
        project_id="",
    )
    assert env["TLB_LLM_PROVIDER"] == "p"
    assert env["TLB_LLM_MODEL"] == "from-env"  # 环境优先
    assert env["TLB_VAULT_PATH"] == str(workspace)
    assert "TLB_PROJECT_ID" not in env


def test_build_sidecar_env_strips_inherited_workspace_and_project(tmp_path: Path) -> None:
    """父进程（GUI）的活跃工作区/项目必须剥掉，否则终端会读写别的项目。"""
    port_file = tmp_path / "run" / launcher.TUI_PORT_FILE_NAME
    env = launcher.build_sidecar_env(
        {"TLB_VAULT_PATH": "/gui/project", "TLB_PROJECT_ID": "gui-project"},
        tmp_path,
        port_file,
    )
    assert "TLB_VAULT_PATH" not in env
    assert "TLB_PROJECT_ID" not in env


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
    # 第一条提示必须是「数据根可能指错了」，并带上实际数据根与查找过的文件。
    assert launcher.DATA_ROOT_HINT_HEAD in err.splitlines()[0]
    assert str(tmp_path) in err
    assert str(tmp_path / launcher.CONFIG_NAME) in err
    assert "TLB_API_KEY" in err


def test_main_starts_when_only_config_json_has_llm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """只删环境里的 TLB_LLM_*、留着 config.json → 必须能起来（用户 1668a4b2 的报错）。"""
    _write_config(
        tmp_path,
        {"llm": {"provider": "opencode", "model": "m-1", "base_url": "https://x.invalid/v1"}},
    )
    for name in ("TLB_LLM_PROVIDER", "TLB_LLM_MODEL", "TLB_LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TLB_API_KEY", "k")
    monkeypatch.setattr(launcher, "discover", lambda **_: (_ for _ in ()).throw(
        launcher.InstanceNotFound("nope")
    ))
    started: list[dict] = []
    proc = FakeProc()
    handle = open(tmp_path / "log.txt", "w", encoding="utf-8")

    def _start(**kwargs):
        started.append(kwargs)
        return proc, handle

    monkeypatch.setattr(launcher, "start_sidecar", _start)
    monkeypatch.setattr(launcher, "wait_for_sidecar", lambda *a, **k: 55555)
    monkeypatch.setattr(launcher, "activate_sidecar_workspace", lambda *a, **k: "激活（测试）")
    monkeypatch.setattr(launcher, "run_tui", lambda port, **_: 0)
    monkeypatch.setattr(launcher, "stop_sidecar", lambda p, **k: "已退出")
    monkeypatch.setattr(launcher, "pid_alive", lambda pid: False)
    monkeypatch.setattr(launcher, "stray_sidecars", lambda: [])

    assert launcher.main(["--no-reuse", "--data-root", str(tmp_path)]) == 0
    env = started[0]["env"]
    assert env["TLB_LLM_PROVIDER"] == "opencode"
    assert env["TLB_LLM_MODEL"] == "m-1"
    out = capsys.readouterr().out
    assert "来源 config:" in out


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


# ── 终端 Host shim 接入 ─────────────────────────────────────────────────────


def test_build_sidecar_env_injects_shim_endpoint(tmp_path: Path) -> None:
    """剥掉继承来的 Host 变量后，注入的是**本进程起的** shim 端点。"""
    host = launcher.HostEndpoint(port=61234, token="tok-abc")
    env = launcher.build_sidecar_env(
        {"TLB_HOST_PORT": "64706", "TLB_HOST_TOKEN": "inherited", "PATH": "/bin"},
        tmp_path,
        tmp_path / launcher.TUI_PORT_FILE_NAME,
        workspace=tmp_path,
        host=host,
    )
    assert env["TLB_HOST_PORT"] == "61234"
    assert env["TLB_HOST_TOKEN"] == "tok-abc"
    assert env["PATH"] == "/bin"


def test_build_sidecar_env_without_shim_has_no_host_vars(tmp_path: Path) -> None:
    env = launcher.build_sidecar_env(
        {"TLB_HOST_PORT": "64706", "TLB_HOST_TOKEN": "inherited"},
        tmp_path,
        tmp_path / launcher.TUI_PORT_FILE_NAME,
    )
    assert "TLB_HOST_PORT" not in env
    assert "TLB_HOST_TOKEN" not in env


def test_host_endpoint_describe_hides_token() -> None:
    described = launcher.HostEndpoint(port=61234, token="secret-token").describe()
    assert "61234" in described
    assert "secret-token" not in described


def test_start_host_shim_reports_explicit_fallback(tmp_path: Path) -> None:
    """shim 起不来时必须一句话说清 fallback，而不是静默降级。"""
    missing = tmp_path / "not-a-directory"
    binding = WorkspaceBinding(root=missing, data_root=tmp_path)
    shim, message = launcher.start_host_shim(binding, tmp_path)
    assert shim is None
    assert "falls back to standalone" in message
    assert "未登记目录仍受限" in message


def test_start_host_shim_makes_terminal_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "plain"
    workspace.mkdir()
    binding = WorkspaceBinding(root=workspace, data_root=tmp_path)
    shim, message = launcher.start_host_shim(binding, tmp_path)
    assert shim is not None
    try:
        assert "终端 Host shim 已就绪" in message
        assert shim.token not in message
        assert shim.project.root == workspace
    finally:
        shim.stop()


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



# ── 回收上一轮被强杀留下的独立 sidecar（只认自己写的 owner 记录） ────────────


def _record(tmp_path: Path, *, pid: int = 4321, port: int = 55551, **kwargs) -> launcher.OwnerRecord:
    launcher.write_owner_record(tmp_path, pid=pid, port=port, **kwargs)
    record = launcher.read_owner_record(tmp_path)
    assert record is not None
    return record


def test_owner_record_roundtrip(tmp_path: Path) -> None:
    launcher.write_owner_record(tmp_path, pid=4321, port=55551, started_at=1234.5)
    path = launcher.owner_record_path(tmp_path)
    assert path.name == launcher.TUI_OWNER_FILE_NAME
    assert path.parent.name == "run"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["tag"] == launcher.TUI_OWNER_TAG
    assert payload["pid"] == 4321 and payload["port"] == 55551
    record = launcher.read_owner_record(tmp_path)
    assert record is not None
    assert (record.pid, record.port, record.tag) == (4321, 55551, launcher.TUI_OWNER_TAG)
    launcher.clear_owner_record(tmp_path)
    assert launcher.read_owner_record(tmp_path) is None


@pytest.mark.parametrize("payload", ["{not json", "[]", '{"pid": 1}', '{"pid": 0, "port": 55}'])
def test_owner_record_rejects_broken_payload(tmp_path: Path, payload: str) -> None:
    path = launcher.owner_record_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")
    assert launcher.read_owner_record(tmp_path) is None


def test_reclaim_branch_health_up_skips_without_killing(tmp_path: Path, capsys) -> None:
    """分支 1：/health 通 → 不回收（实例仍在服务，也不该再起第二个）。"""
    _record(tmp_path, pid=4321, port=55551)
    signals: list[tuple[int, int]] = []

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: True,
        health=lambda port: True,
        signal_pid=lambda pid, sig: signals.append((pid, sig)) or "",
    )

    assert result.status == "healthy"
    assert signals == [], " /health 通着就绝不能发任何信号"
    assert result.pid == 4321 and result.port == 55551
    assert "/health 正常" in result.message
    assert "不回收" in result.message
    # 记录保留：下一轮仍然靠它判断，不能因为跳过就删掉。
    assert launcher.read_owner_record(tmp_path) is not None


def test_reclaim_branch_kills_stale_sidecar(tmp_path: Path) -> None:
    """分支 2：/health 不通且 pid 活着 → SIGTERM 回收，并打印 pid/端口/结果。"""
    _record(tmp_path, pid=25956, port=63768)
    signals: list[tuple[int, int]] = []
    alive = {"value": True}

    def _alive(pid: int) -> bool:
        assert pid == 25956
        return alive["value"]

    def _signal(pid: int, sig: int) -> str:
        signals.append((pid, sig))
        alive["value"] = False
        return ""

    result = launcher.reclaim_stale_sidecar(
        tmp_path, alive=_alive, health=lambda port: False, signal_pid=_signal
    )

    assert result.status == "reclaimed"
    assert signals == [(25956, signal.SIGTERM)], "先 SIGTERM，活着才升级 SIGKILL"
    assert result.pid == 25956 and result.port == 63768
    assert "回收残留独立 sidecar" in result.message
    assert "25956" in result.message and "63768" in result.message
    assert launcher.read_owner_record(tmp_path) is None, "回收成功后清掉记录"


def test_reclaim_escalates_to_sigkill(tmp_path: Path) -> None:
    """SIGTERM 后仍活着 → 升级强制终止（只针对记录里的那个 pid）。

    Windows 上没有信号等级之别：``os.kill`` 一律落到 ``TerminateProcess``，
    因此升级只能表现为「再发一次」。这里按调用次数模拟「首次未退出」，
    避免用信号值区分平台（那会在 Windows 上把两次调用当成只有一次）。
    """
    _record(tmp_path, pid=43219, port=63769)
    signals: list[tuple[int, int]] = []
    alive = {"value": True}

    def _signal(pid: int, sig: int) -> str:
        signals.append((pid, sig))
        if len(signals) >= 2:  # 首次 graceful 未退出，升级后才真正终止
            alive["value"] = False
        return ""

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: alive["value"],
        health=lambda port: False,
        signal_pid=_signal,
        sleep=lambda _seconds: None,
        grace=0.01,
        kill_wait=0.05,
    )

    assert result.status == "reclaimed"
    assert [sig for _pid, sig in signals] == [signal.SIGTERM, launcher.FORCE_KILL_SIGNAL]
    assert {pid for pid, _sig in signals} == {43219}
    assert launcher.FORCE_KILL_LABEL in result.message


def test_reclaim_branch_missing_record_is_skipped(tmp_path: Path) -> None:
    """分支 3a：记录缺失 → 跳过，既不探测端口也不发信号。"""
    signals: list[tuple[int, int]] = []
    probed: list[int] = []

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: True,
        health=lambda port: probed.append(port) or False,
        signal_pid=lambda pid, sig: signals.append((pid, sig)) or "",
    )

    assert result.status == "no-record"
    assert result.message == "", "没有记录时默认不打印，避免每次启动刷一行"
    assert signals == [] and probed == []


def test_reclaim_branch_dead_pid_is_skipped(tmp_path: Path) -> None:
    """分支 3b：pid 已死 → 跳过回收，只清掉陈旧记录。"""
    _record(tmp_path, pid=4321, port=55551)
    signals: list[tuple[int, int]] = []
    probed: list[int] = []

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: False,
        health=lambda port: probed.append(port) or False,
        signal_pid=lambda pid, sig: signals.append((pid, sig)) or "",
    )

    assert result.status == "dead"
    assert signals == [] and probed == [], "pid 已死就不必探测端口，更不能发信号"
    assert "进程已不在" in result.message
    assert launcher.read_owner_record(tmp_path) is None


def test_reclaim_branch_foreign_tag_is_never_touched(tmp_path: Path) -> None:
    """分支 4：记录里的标记串不是本启动器写的（pid 复用/别的来源）→ 绝不动它。"""
    _record(tmp_path, pid=4321, port=55551, tag="someone-else/whatever")
    signals: list[tuple[int, int]] = []

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: True,
        health=lambda port: False,
        signal_pid=lambda pid, sig: signals.append((pid, sig)) or "",
    )

    assert result.status == "foreign"
    assert signals == [], "标记对不上一个信号都不能发"
    assert result.pid == 4321 and result.port == 55551
    assert "不是本启动器" in result.message
    assert launcher.read_owner_record(tmp_path) is not None, "别人的记录也不替它删"


def test_reclaim_does_not_use_pgrep(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """回收路径不得走 pgrep / 进程名批量杀。"""
    _record(tmp_path, pid=4321, port=55551)

    def _boom(*_args, **_kwargs):  # pragma: no cover - 走到就说明用了 pgrep
        raise AssertionError("回收不得按进程名批量查找")

    monkeypatch.setattr(launcher, "stray_sidecars", _boom)
    monkeypatch.setattr(launcher.subprocess, "run", _boom)

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        alive=lambda pid: True,
        health=lambda port: False,
        signal_pid=lambda pid, sig: "",
        sleep=lambda _seconds: None,
        grace=0.01,
        kill_wait=0.01,
    )

    assert result.status == "failed"
    assert "仍需人工" in result.message or "需人工检查" in result.message


def test_reclaim_disabled_ignores_stale_record(tmp_path: Path) -> None:
    """--no-reclaim / TLB_TUI_NO_RECLAIM=1：即使记录是残留也什么都不做。"""
    _record(tmp_path, pid=4321, port=55551)
    signals: list[tuple[int, int]] = []

    result = launcher.reclaim_stale_sidecar(
        tmp_path,
        enabled=False,
        alive=lambda pid: True,
        health=lambda port: False,
        signal_pid=lambda pid, sig: signals.append((pid, sig)) or "",
    )

    assert result.status == "disabled"
    assert signals == []
    assert "--no-reclaim" in result.message
    assert launcher.read_owner_record(tmp_path) is not None


@pytest.mark.parametrize(
    ("flag", "env", "expected"),
    [
        (False, {}, True),
        (True, {}, False),
        (False, {"TLB_TUI_NO_RECLAIM": "1"}, False),
        (False, {"TLB_TUI_NO_RECLAIM": "true"}, False),
        (False, {"TLB_TUI_NO_RECLAIM": "0"}, True),
        (False, {"TLB_TUI_NO_RECLAIM": ""}, True),
    ],
)
def test_reclaim_enabled_reads_flag_and_env(
    flag: bool, env: dict[str, str], expected: bool
) -> None:
    assert launcher.reclaim_enabled(flag, env) is expected


def test_help_mentions_no_reclaim(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        launcher.build_parser().parse_args(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--no-reclaim" in out
    assert launcher.NO_RECLAIM_ENV in out


# ── main() 与回收的接线 ─────────────────────────────────────────────────────


def _stub_start_flow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict]:
    """把 main 的起进程路径全部替身化；返回 start_sidecar 收到的 kwargs 列表。"""
    started: list[dict] = []
    proc = FakeProc(pid=4321)
    handle = open(tmp_path / "log.txt", "w", encoding="utf-8")

    def _start(**kwargs):
        started.append(kwargs)
        return proc, handle

    monkeypatch.setattr(
        launcher,
        "discover",
        lambda **_: (_ for _ in ()).throw(launcher.InstanceNotFound("nope")),
    )
    monkeypatch.setattr(launcher, "start_sidecar", _start)
    monkeypatch.setattr(launcher, "wait_for_sidecar", lambda *a, **k: 55551)
    monkeypatch.setattr(launcher, "activate_sidecar_workspace", lambda *a, **k: "激活（测试）")
    monkeypatch.setattr(launcher, "run_tui", lambda port, **_: 0)
    monkeypatch.setattr(launcher, "stop_sidecar", lambda p, **k: "已退出")
    monkeypatch.setattr(launcher, "stray_sidecars", lambda: [])
    monkeypatch.setenv("TLB_API_KEY", "k")
    return started


def test_main_reclaims_stale_record_then_starts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """启动前先按 owner 记录回收残留，且回收说明是一行可核对的日志。"""
    _write_config(
        tmp_path,
        {"llm": {"provider": "opencode", "model": "m-1", "base_url": "https://x.invalid/v1"}},
    )
    started = _stub_start_flow(monkeypatch, tmp_path)
    launcher.write_owner_record(tmp_path, pid=25956, port=55550)
    alive = {"value": True}
    signals: list[tuple[int, int]] = []

    monkeypatch.setattr(launcher, "pid_alive", lambda pid: alive["value"])
    monkeypatch.setattr(launcher, "probe_health", lambda base, timeout=2.0: False)

    def _signal(pid: int, sig: int) -> str:
        signals.append((pid, sig))
        alive["value"] = False
        return ""

    monkeypatch.setattr(launcher, "_signal_pid", _signal)

    assert launcher.main(["--no-reuse", "--data-root", str(tmp_path)]) == 0

    assert signals == [(25956, signal.SIGTERM)]
    assert len(started) == 1, "回收之后要照常自起新实例"
    out = capsys.readouterr().out
    assert "回收残留独立 sidecar" in out
    assert "25956" in out and "55550" in out
    # 新一轮的 owner 记录指向新 pid/端口；正常退出后清掉。
    assert launcher.read_owner_record(tmp_path) is None
    assert not launcher.owner_record_path(tmp_path).exists()


def test_main_attaches_to_healthy_previous_sidecar(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """/health 通着 → 不回收也不重复起，直接附着那一轮的独立实例。"""
    launcher.write_owner_record(tmp_path, pid=4321, port=55552)
    signals: list[tuple[int, int]] = []
    ports: list[int] = []

    def _no_start(**_kwargs):  # pragma: no cover - 走到就说明重复起了 sidecar
        raise AssertionError("实例仍在正常服务时不得再起第二个 sidecar")

    monkeypatch.setattr(
        launcher,
        "discover",
        lambda **_: (_ for _ in ()).throw(launcher.InstanceNotFound("nope")),
    )
    monkeypatch.setattr(launcher, "start_sidecar", _no_start)
    monkeypatch.setattr(launcher, "pid_alive", lambda pid: True)
    monkeypatch.setattr(launcher, "probe_health", lambda base, timeout=2.0: True)
    monkeypatch.setattr(
        launcher, "_signal_pid", lambda pid, sig: signals.append((pid, sig)) or ""
    )
    monkeypatch.setattr(launcher, "run_tui", lambda port, **_: ports.append(port) or 0)

    assert launcher.main(["--data-root", str(tmp_path)]) == 0

    assert signals == []
    assert ports == [55552], "应当附着上一轮的实例端口"
    out = capsys.readouterr().out
    assert "/health 正常" in out
    assert "附着上一轮的独立实例" in out


def test_main_no_reclaim_keeps_old_behaviour(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    """--no-reclaim：残留记录原样留着，一个信号都不发，照旧自起。"""
    _write_config(
        tmp_path,
        {"llm": {"provider": "opencode", "model": "m-1", "base_url": "https://x.invalid/v1"}},
    )
    started = _stub_start_flow(monkeypatch, tmp_path)
    launcher.write_owner_record(tmp_path, pid=25956, port=55550)
    signals: list[tuple[int, int]] = []

    monkeypatch.setattr(launcher, "pid_alive", lambda pid: True)
    monkeypatch.setattr(launcher, "probe_health", lambda base, timeout=2.0: False)
    monkeypatch.setattr(
        launcher, "_signal_pid", lambda pid, sig: signals.append((pid, sig)) or ""
    )

    assert launcher.main(["--no-reuse", "--no-reclaim", "--data-root", str(tmp_path)]) == 0

    assert signals == []
    assert len(started) == 1
    out = capsys.readouterr().out
    assert "已关闭" in out


def test_main_keep_leaves_owner_record_for_next_reclaim(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """--keep 保留 sidecar 时也要保留 owner 记录，下一次启动才认得出它。"""
    _write_config(
        tmp_path,
        {"llm": {"provider": "opencode", "model": "m-1", "base_url": "https://x.invalid/v1"}},
    )
    _stub_start_flow(monkeypatch, tmp_path)

    assert launcher.main(["--no-reuse", "--keep", "--data-root", str(tmp_path)]) == 0

    record = launcher.read_owner_record(tmp_path)
    assert record is not None
    assert (record.pid, record.port) == (4321, 55551)
