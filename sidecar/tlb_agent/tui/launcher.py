"""一条命令进 TUI：复用运行中的实例，或自起一个独立 sidecar。

``scripts/tlb-tui`` 只是薄壳（定位 venv 解释器 → ``exec python -m tlb_agent.tui.launcher``），
真正的逻辑放在这里，方便单测直接 import 而不用真起进程。

自起实例有三条硬约束，全部是为了不干扰 GUI 实例：

1. 端口文件写 ``<数据根>/run/tui-sidecar.port``，**绝不写** ``run/sidecar.port``
   （后者是 Host 的，覆盖它会让 GUI 的实例发现指向错误端口）；
2. 剥掉继承来的 ``TLB_HOST_PORT`` / ``TLB_HOST_TOKEN`` / ``TLB_PARENT_PID`` /
   ``TLB_PORT_FILE`` / ``TLB_VOICE_SESSION_TOKEN``——留着会让 sidecar 去敲 Host 并鉴权失败，
   或者去监视一个不属于自己的父进程然后在 2 秒内自杀；随后把**本进程起的**
   :mod:`tlb_agent.tui.host_shim` 端点（回环端口 + 随机 token）注入回去，
   让未登记目录也能拿到工作区 binding 并正常读写文件；
3. 退出时 SIGTERM → 最多 10s → SIGKILL，并用 pid 存活检查 + ``pgrep`` 双重复核，不留孤儿。
4. 上一轮被强杀（终端没了、tmux 崩了、休眠被杀）时，自起的 sidecar 会继续活着占着端口。
   启动时只按**自己写的** ``<数据根>/run/tui-sidecar.owner.json``（pid + 端口 + 标记串）判断：
   只有「pid 活着」且「该端口 ``/health`` 不通」同时成立才判为残留并 SIGTERM → SIGKILL；
   记录缺失 / pid 已死 / ``/health`` 正常 / 标记串不是本启动器写的，一律跳过不碰。
   ``run/sidecar.port``（Host 的）与 ``run/instance-receipt.json`` 从不读也不写，
   **绝不按进程名批量杀**。
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .instance import (
    InstanceNotFound,
    default_data_root,
    discover,
    probe_health,
    run_dir,
)
from .workspace import WorkspaceBinding, activate_payload, workspace_binding

from . import host_shim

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
    # 父进程（GUI）的活跃工作区/项目：独立实例必须以**启动目录**为准，
    # 继承下来会让终端把文件读写指向用户当时在 GUI 打开的那个项目。
    "TLB_VAULT_PATH",
    "TLB_PROJECT_ID",
)

#: 本地/无密钥模型只需要这三项齐全。
LLM_ENV: tuple[str, ...] = ("TLB_LLM_PROVIDER", "TLB_LLM_MODEL", "TLB_LLM_BASE_URL")

#: 数据根里的配置文件（Host 与 sidecar 共用）。LLM 三件套优先从这里读。
CONFIG_NAME = "config.json"

#: 缺配置时的第一句：绝大多数「明明配过却没生效」都是数据根指错了。
DATA_ROOT_HINT_HEAD = "数据根可能指错了。"

#: 放在 sidecar 命令行里的无害标记：``main.py`` 不解析 argv，所以它只用来让
#: ``pgrep -f`` 能精确找出「本次启动的」独立 sidecar，做孤儿复核。
SIDECAR_MARKER = "tlb-tui-independent-sidecar"

HEALTH_TIMEOUT_SECONDS = 30.0
SHUTDOWN_GRACE_SECONDS = 10.0
POLL_INTERVAL_SECONDS = 0.1
TAIL_LINES = 20

#: 只属于 TUI 启动器的 owner 记录（**不是** ``main.py`` 写的 ``tui-sidecar.port``，
#: 也不碰 Host 的 ``sidecar.port``）：记 pid、端口、标记串、启动时间。
TUI_OWNER_FILE_NAME = "tui-sidecar.owner.json"
#: 记录里的标记串。只有带这个标记的记录才可能被回收：pid 被系统复用、或文件是别处
#: 写的，都因为标记对不上而一律不动。
TUI_OWNER_TAG = "tlb-tui-launcher/independent-sidecar"
#: 关掉回收的开关（CLI ``--no-reclaim`` 或环境变量 ``TLB_TUI_NO_RECLAIM=1``）。
NO_RECLAIM_ENV = "TLB_TUI_NO_RECLAIM"
#: 回收时 SIGTERM 的等待窗口，以及强制终止之后的复核窗口。
RECLAIM_GRACE_SECONDS = 5.0
RECLAIM_KILL_WAIT_SECONDS = 5.0
RECLAIM_POLL_SECONDS = 0.05

#: 强制终止的载体：POSIX 用 ``SIGKILL``；Windows 没有信号等级，``os.kill`` 直接
#: 落到 ``TerminateProcess``，只能复用 ``SIGTERM`` 当载体——``signal.SIGKILL``
#: 在 Windows 上根本不存在，直接访问会 ``AttributeError``。
FORCE_KILL_SIGNAL = getattr(signal, "SIGKILL", None) or signal.SIGTERM
#: 对外措辞：Windows 上不该谎称「发了 SIGKILL」。
FORCE_KILL_LABEL = "SIGKILL" if hasattr(signal, "SIGKILL") else "TerminateProcess"


class LauncherError(RuntimeError):
    """自起独立实例失败（sidecar 提前退出 / 端口迟迟不出现）。"""


@dataclass(frozen=True)
class HostEndpoint:
    """注入给 sidecar 的终端 Host shim 端点（端口 + 一次性随机 token）。

    token **只**经这里进子进程环境：不写文件、不打印。``describe`` 里刻意只有端口，
    这样启动横幅可以打印端点而不泄露凭据。
    """

    port: int
    token: str

    def describe(self) -> str:
        return f"127.0.0.1:{self.port}（token 只注入子进程环境，不落盘、不打印）"


# ── 纯函数：环境与端口文件 ──────────────────────────────────────────────────


def build_sidecar_env(
    base: dict[str, str],
    data_root: Path,
    port_file: Path,
    *,
    llm: "LLMSettings | None" = None,
    workspace: Path | None = None,
    project_id: str = "",
    host: "HostEndpoint | None" = None,
) -> dict[str, str]:
    """由父进程环境派生 sidecar 环境：剥掉 Host 相关项，钉住数据根与端口文件。

    - ``TLB_LLM_*`` / ``TLB_API_KEY`` 不在剥除清单里，因此原样继承；
    - ``llm`` 里从 ``config.json`` 读到的三件套只**补**环境里缺的那几项
      （环境变量优先，命令行临时覆盖不被配置文件盖掉）；
    - ``workspace`` 写进 ``TLB_VAULT_PATH``：独立实例的工作区根就是启动目录；
    - ``project_id`` 只在命中已登记项目时写入，未命中就**不写**（不伪造作用域）；
    - ``host`` 非空时把**本进程起的终端 shim** 端点写回 ``TLB_HOST_PORT`` /
      ``TLB_HOST_TOKEN``：继承来的值已经被剥掉，这里注入的永远是自己起的那个。
    """
    env = {key: value for key, value in base.items() if key not in STRIP_ENV}
    env["TLB_PORT_FILE"] = str(port_file)
    env["TRILOBITE_DATA_DIR"] = str(data_root)
    if workspace is not None:
        env["TLB_VAULT_PATH"] = str(workspace)
    if project_id:
        env["TLB_PROJECT_ID"] = project_id
    if host is not None:
        env["TLB_HOST_PORT"] = str(host.port)
        env["TLB_HOST_TOKEN"] = host.token
    if llm is not None:
        for name, value in (
            ("TLB_LLM_PROVIDER", llm.provider),
            ("TLB_LLM_MODEL", llm.model),
            ("TLB_LLM_BASE_URL", llm.base_url),
        ):
            if value and not (env.get(name) or "").strip():
                env[name] = value
    return env


@dataclass(frozen=True)
class LLMSettings:
    """起独立 sidecar 需要的 LLM 三件套（**不含密钥**）。"""

    provider: str = ""
    model: str = ""
    base_url: str = ""
    #: ``env`` / ``config:`` / ``mixed`` / ``none``，用于给用户解释来源。
    source: str = "none"
    #: 配置里声明的密钥环境变量名（只记名字，绝不读值、不打印值）。
    key_env_names: tuple[str, ...] = ()

    def missing(self) -> list[str]:
        names = []
        if not self.provider:
            names.append("provider")
        if not self.model:
            names.append("model")
        return names


def config_path(data_root: Path) -> Path:
    return Path(data_root) / CONFIG_NAME


def read_config_llm(data_root: Path) -> LLMSettings:
    """从 ``<数据根>/config.json`` 取 provider / model / base_url。

    顺序：``llm`` 块（Host 设置页写的那份，视为默认项）→ 缺字段时用
    ``llm_profiles`` 里的条目补齐（先找与 ``llm.model`` 同名的条目，再不行取
    排序后的第一条，保证结果确定）。**配置文件里没有密钥**：``api_key_env``
    只记变量名，值始终由进程环境提供，这里不读也不打印。
    """
    path = config_path(data_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return LLMSettings()
    if not isinstance(payload, dict):
        return LLMSettings()
    block = payload.get("llm")
    block = block if isinstance(block, dict) else {}
    provider = str(block.get("provider") or "").strip()
    model = str(block.get("model") or "").strip()
    base_url = str(block.get("base_url") or "").strip()
    key_names = [str(block.get("api_key_env") or "").strip()]

    profiles = payload.get("llm_profiles")
    profile_base_url = ""
    if isinstance(profiles, dict) and (not model or not provider or not base_url):
        picked = _pick_profile(profiles, provider=provider, model=model)
        if picked is not None:
            profile_provider, profile_model, profile_base_url = picked
            provider = provider or profile_provider
            model = model or profile_model
            base_url = base_url or profile_base_url
    if not (provider or model or base_url):
        return LLMSettings()
    return LLMSettings(
        provider=provider,
        model=model,
        base_url=base_url,
        source=f"config:{path}",
        key_env_names=tuple(name for name in key_names if name),
    )


def _pick_profile(
    profiles: dict, *, provider: str, model: str
) -> tuple[str, str, str] | None:
    """在 ``llm_profiles`` 里挑一个默认条目：同名模型优先，否则排序取第一条。"""
    candidates: list[tuple[str, str, str]] = []
    for name in sorted(profiles, key=lambda item: str(item)):
        models = profiles[name]
        if not isinstance(models, dict):
            continue
        for key in sorted(models, key=lambda item: str(item)):
            entry = models[key] if isinstance(models[key], dict) else {}
            entry_model = str(entry.get("model") or key or "").strip()
            if not entry_model:
                continue
            candidates.append(
                (str(name).strip(), entry_model, str(entry.get("base_url") or "").strip())
            )
    if not candidates:
        return None
    for candidate in candidates:
        if model and candidate[1] == model:
            return candidate
    for candidate in candidates:
        if provider and candidate[0] == provider:
            return candidate
    return candidates[0]


def resolve_llm(env: dict[str, str], data_root: Path) -> LLMSettings:
    """合并环境变量与 ``config.json``：环境里显式给出的字段优先。"""
    from_env = LLMSettings(
        provider=(env.get("TLB_LLM_PROVIDER") or "").strip(),
        model=(env.get("TLB_LLM_MODEL") or "").strip(),
        base_url=(env.get("TLB_LLM_BASE_URL") or "").strip(),
        source="env",
    )
    from_config = read_config_llm(data_root)
    merged = LLMSettings(
        provider=from_env.provider or from_config.provider,
        model=from_env.model or from_config.model,
        base_url=from_env.base_url or from_config.base_url,
        key_env_names=from_config.key_env_names,
    )
    env_hit = bool(from_env.provider or from_env.model or from_env.base_url)
    config_hit = bool(from_config.provider or from_config.model or from_config.base_url)
    if env_hit and config_hit:
        source = "mixed"
    elif config_hit:
        source = f"config:{config_path(data_root)}"
    elif env_hit:
        source = "env"
    else:
        source = "none"
    return LLMSettings(
        provider=merged.provider,
        model=merged.model,
        base_url=merged.base_url,
        source=source,
        key_env_names=merged.key_env_names,
    )


def key_env_hint(env: dict[str, str], llm: LLMSettings) -> str:
    """密钥从哪来（只报**变量名**与是否有值，绝不打印值）。"""
    names: list[str] = ["TLB_API_KEY"]
    names.extend(name for name in llm.key_env_names if name and name not in names)
    if "TLB_LLM_KEYS" not in names:
        names.append("TLB_LLM_KEYS")
    present = [name for name in names if (env.get(name) or "").strip()]
    if not present:
        return (
            "未发现密钥环境变量（"
            + " / ".join(names)
            + "），本地模型可忽略这一项；云端模型请 export TLB_API_KEY=<密钥>。"
        )
    return "密钥来源：" + " / ".join(f"{name}（已设置）" for name in present)


def missing_config_message(env: dict[str, str], data_root: Path) -> str:
    """缺配置时的提示：**第一句必须是「数据根可能指错了」**，并给出实际查找路径。"""
    llm = resolve_llm(env, data_root)
    path = config_path(data_root)
    found = "配置文件存在" if path.is_file() else "配置文件不存在"
    missing = "、".join(llm.missing()) or "无"
    lines = [
        f"[tlb-tui] {DATA_ROOT_HINT_HEAD}",
        f"实际使用的数据根：{data_root}",
        f"已查找：{path}（{found}）",
        f"config.json 里缺：{missing}；环境变量里也没给。",
        "",
        "先确认数据根对不对（这一步最常见）：",
        f"  ./scripts/tlb-tui --data-root <真正的数据根>    # 常见是 ~/.trilobite 或 ~/.trilobite-dev",
        "  或 export TRILOBITE_DATA_DIR=<真正的数据根>",
        "",
        "数据根确认无误后，二选一补齐配置：",
        f"  1) 在 {path} 里写 llm.provider / llm.model / llm.base_url"
        "（GUI 的设置页会写这份文件）；",
        "  2) 或临时用环境变量：TLB_LLM_PROVIDER / TLB_LLM_MODEL / TLB_LLM_BASE_URL。",
        "密钥只从环境变量读取，不写进 config.json 也不进仓库：export TLB_API_KEY=<密钥>。",
    ]
    return "\n".join(lines)


def config_problem(env: dict[str, str], data_root: Path | None = None) -> str | None:
    """配置是否够起一个独立 sidecar；不够时返回给用户看的提示，够了返回 ``None``。

    与旧版的区别：不再要求「必须先 export 三个变量」，而是**先读数据根里的
    ``config.json``**（GUI 本来就写这份文件），只把真正缺的东西报出来。
    """
    root = Path(data_root) if data_root is not None else default_data_root()
    llm = resolve_llm(env, root)
    if llm.missing():
        return missing_config_message(env, root)
    return None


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


# ── 只认自己的 owner 记录：回收上一轮被强杀留下的独立 sidecar ────────────────
#
# 判据（三条同时成立才算残留，缺一条就跳过）：
#   1. 记录里的标记串 == TUI_OWNER_TAG（证明这份记录是本启动器上一轮亲手写的）；
#   2. 记录里的 pid 还活着；
#   3. 记录里的端口的 ``/health`` **不通**（通着说明实例仍在正常服务）。
# 绝不按进程名/pgrep 批量杀，也绝不碰 Host 的 ``run/sidecar.port`` 或 Host 进程。


def owner_record_path(data_root: Path) -> Path:
    """TUI 自己的 owner 记录位置：``<数据根>/run/tui-sidecar.owner.json``。"""
    return run_dir(data_root) / TUI_OWNER_FILE_NAME


@dataclass(frozen=True)
class OwnerRecord:
    """上一轮启动器写下的 owner 记录（pid / 端口 / 标记串 / 启动时间）。"""

    pid: int
    port: int
    tag: str
    started_at: float
    path: Path

    def describe(self) -> str:
        return f"pid {self.pid} 端口 {self.port}"


@dataclass(frozen=True)
class ReclaimResult:
    """回收判定结果；``status`` 取值见 :func:`reclaim_stale_sidecar`。

    ``message`` 是**一行**给用户看的说明（pid、端口、结论都在里面），为空表示不必打印。
    """

    status: str
    message: str = ""
    pid: int | None = None
    port: int | None = None


def _positive_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def write_owner_record(
    data_root: Path,
    *,
    pid: int,
    port: int,
    tag: str = TUI_OWNER_TAG,
    started_at: float | None = None,
) -> Path:
    """写下本轮的 owner 记录；写不进去也不打断启动（返回路径供打印）。"""
    path = owner_record_path(data_root)
    payload = {
        "tag": tag,
        "pid": int(pid),
        "port": int(port),
        "started_at": float(started_at if started_at is not None else time.time()),
        "written_by": "tlb-tui-launcher",
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass
    return path


def clear_owner_record(data_root: Path) -> None:
    """删掉 owner 记录（sidecar 已回收 / 已正常退出时调用）。"""
    try:
        owner_record_path(data_root).unlink()
    except OSError:
        pass


def read_owner_record(data_root: Path) -> OwnerRecord | None:
    """读 owner 记录；缺失、损坏、缺 pid/端口一律 ``None``（不抛错）。"""
    path = owner_record_path(data_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    pid = _positive_int(payload.get("pid"))
    port = _positive_int(payload.get("port"))
    if pid is None or port is None or port > 65535:
        return None
    started_at = payload.get("started_at")
    try:
        started = float(started_at)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        started = 0.0
    return OwnerRecord(
        pid=pid,
        port=port,
        tag=str(payload.get("tag") or ""),
        started_at=started,
        path=path,
    )


def _signal_pid(pid: int, sig: int) -> str:
    """给**单个** pid 发信号；返回空串表示已发出，否则是跳过原因。"""
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return "进程已不在"
    except PermissionError:
        return "没有权限给该 pid 发信号"
    except OSError as exc:
        return f"发信号失败：{exc}"
    return ""


def _wait_gone(
    pid: int,
    *,
    alive: Callable[[int], bool],
    sleep: Callable[[float], None],
    timeout: float,
    poll: float,
) -> bool:
    """在 ``timeout`` 内轮询 pid 是否消失；消失返回 ``True``。"""
    deadline = time.monotonic() + timeout
    while True:
        if not alive(pid):
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(poll)


def reclaim_stale_sidecar(
    data_root: Path,
    *,
    enabled: bool = True,
    alive: Callable[[int], bool] | None = None,
    health: Callable[[int], bool] | None = None,
    signal_pid: Callable[[int, int], str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    grace: float = RECLAIM_GRACE_SECONDS,
    kill_wait: float = RECLAIM_KILL_WAIT_SECONDS,
    poll: float = RECLAIM_POLL_SECONDS,
) -> ReclaimResult:
    """按 owner 记录回收上一轮留下的独立 sidecar；返回一条可核对的结论。

    ``status`` 取值：

    - ``disabled``：关掉了回收（``--no-reclaim`` / ``TLB_TUI_NO_RECLAIM=1``），什么都不做；
    - ``no-record``：没有可用的 owner 记录 → 跳过（默认不打印，避免每次启动都刷一行）；
    - ``foreign``：记录里的标记串不是本启动器的 → **绝不动它**，只打印跳过原因；
    - ``dead``：pid 已死 → 跳过，顺手清掉陈旧记录；
    - ``healthy``：``/health`` 通 → 不回收（实例仍在正常服务），也不该再起第二个；
    - ``reclaimed``：判为残留并已回收（SIGTERM → 必要时 SIGKILL）；
    - ``failed``：已尝试回收但进程仍在（例如无权限），记录保留待人工处理。

    所有判定只依赖这一份记录：不 pgrep、不看进程名、不碰 Host 的端口文件。
    """
    if not enabled:
        return ReclaimResult(
            status="disabled",
            message=(
                f"[tlb-tui] 回收：已关闭（{NO_RECLAIM_ENV}=1 或 --no-reclaim），"
                "不检查也不碰上一轮的独立 sidecar"
            ),
        )

    record = read_owner_record(data_root)
    if record is None:
        return ReclaimResult(status="no-record")

    if record.tag != TUI_OWNER_TAG:
        return ReclaimResult(
            status="foreign",
            message=(
                f"[tlb-tui] 回收：跳过 pid {record.pid} 端口 {record.port}："
                f"记录标记 {record.tag!r} 不是本启动器写的（{record.path}），不动它"
            ),
            pid=record.pid,
            port=record.port,
        )

    alive = alive or pid_alive
    health = health or (lambda port: probe_health(f"http://127.0.0.1:{port}", timeout=2.0))
    signal_pid = signal_pid or _signal_pid

    if not alive(record.pid):
        clear_owner_record(data_root)
        return ReclaimResult(
            status="dead",
            message=(
                f"[tlb-tui] 回收：跳过 pid {record.pid} 端口 {record.port}"
                "（进程已不在，清理陈旧的 owner 记录）"
            ),
            pid=record.pid,
            port=record.port,
        )

    if health(record.port):
        return ReclaimResult(
            status="healthy",
            message=(
                f"[tlb-tui] 回收：跳过 pid {record.pid} 端口 {record.port}"
                "（/health 正常：实例仍在服务，不回收也不重复起）"
            ),
            pid=record.pid,
            port=record.port,
        )

    # 走到这里：记录是本启动器写的 + pid 活着 + 该端口 /health 不通 → 判为残留。
    prefix = (
        f"[tlb-tui] 回收残留独立 sidecar：pid {record.pid} 端口 {record.port}"
        "（pid 活着但 /health 不通）"
    )
    problem = signal_pid(record.pid, signal.SIGTERM)
    if problem:
        return ReclaimResult(
            status="failed",
            message=f"{prefix} → SIGTERM 未能发出（{problem}），保留记录待人工处理",
            pid=record.pid,
            port=record.port,
        )
    if _wait_gone(record.pid, alive=alive, sleep=sleep, timeout=grace, poll=poll):
        clear_owner_record(data_root)
        return ReclaimResult(
            status="reclaimed",
            message=f"{prefix} → SIGTERM 后已退出（记录已清理）",
            pid=record.pid,
            port=record.port,
        )

    problem = signal_pid(record.pid, FORCE_KILL_SIGNAL)
    if problem:
        return ReclaimResult(
            status="failed",
            message=(
                f"{prefix} → SIGTERM {grace:.0f}s 未退出，"
                f"{FORCE_KILL_LABEL} 未发出（{problem}）"
            ),
            pid=record.pid,
            port=record.port,
        )
    if _wait_gone(record.pid, alive=alive, sleep=sleep, timeout=kill_wait, poll=poll):
        clear_owner_record(data_root)
        return ReclaimResult(
            status="reclaimed",
            message=(
                f"{prefix} → SIGTERM {grace:.0f}s 内未退出，"
                f"{FORCE_KILL_LABEL} 后已退出（记录已清理）"
            ),
            pid=record.pid,
            port=record.port,
        )
    return ReclaimResult(
        status="failed",
        message=(
            f"{prefix} → SIGTERM {grace:.0f}s + {FORCE_KILL_LABEL} {kill_wait:.0f}s 后进程仍在，"
            "需人工检查"
        ),
        pid=record.pid,
        port=record.port,
    )


def reclaim_enabled(cli_flag: bool, env: dict[str, str]) -> bool:
    """``--no-reclaim`` 或 ``TLB_TUI_NO_RECLAIM=1`` 任一成立即关闭回收。"""
    if cli_flag:
        return False
    return (env.get(NO_RECLAIM_ENV) or "").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }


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
            return f"{FORCE_KILL_LABEL} 后仍未回收，需手工检查"
        return f"SIGTERM 超过 {grace:.0f}s，已 {FORCE_KILL_LABEL}（exit={proc.returncode}）"


def stray_probe_available() -> bool:
    """本平台能否做「按标记串找残留进程」的复核。

    ``pgrep`` 只在 POSIX 存在；Windows 没有等价物。返回 ``False`` 让调用方
    明确打出「复核不可用」，而不是用一个空列表暗示「确认没有残留」。
    """
    return sys.platform != "win32"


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


def start_host_shim(
    binding: WorkspaceBinding, data_root: Path
) -> tuple["host_shim.HostShim | None", str]:
    """起终端 Host shim；返回 ``(shim 或 None, 给用户看的一句说明)``。

    起不来（工作区不可读、回环端口不可用）时**不静默降级**：返回的说明里明写
    ``falls back to standalone``，并点明未登记目录仍受限，用户能据此判断要不要排查。
    """
    try:
        shim = host_shim.HostShim.start(workspace=binding.root, data_root=data_root)
    except host_shim.ShimUnavailable as exc:
        return None, (
            f"Host shim 未能启动（{exc}）：falls back to standalone"
            "（未登记目录仍受限：读 ./x.py 会走项目选择门控、write_file 写不了）。请检查工作区目录是否可读。"
        )
    return shim, f"终端 Host shim 已就绪 {shim.describe()}"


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


def activate_sidecar_workspace(base_url: str, binding: WorkspaceBinding) -> str:
    """把独立 sidecar 的进程级工作区指到启动目录；返回一句可核对的结果。

    ``POST /workspace/activate``（字段 ``vault_path`` / ``project_id``）只改环境指针与
    进程内缓存，不重启、不写数据根。未登记项目时不调用——端点要求真实的 project_id，
    拿假 id 去激活等于骗服务端「这是某个真项目」。
    """
    payload = activate_payload(binding)
    if payload is None:
        return "未登记项目：跳过 /workspace/activate（不伪造 project_id）"
    try:
        import httpx

        response = httpx.post(f"{base_url.rstrip('/')}/workspace/activate", json=payload, timeout=10.0)
    except Exception as exc:  # noqa: BLE001 - 激活失败不该拦住终端
        return f"/workspace/activate 失败：{exc}（工作区仍按 TLB_VAULT_PATH 生效）"
    if response.status_code >= 400:
        return f"/workspace/activate → HTTP {response.status_code}：{response.text[:200]}"
    return f"/workspace/activate 已生效（project_id={payload['project_id']}）"


def run_tui(
    port: int,
    *,
    cwd: Path,
    data_root: Path,
    resume: str | None = None,
    pass_port: bool = True,
    workspace: Path | None = None,
) -> int:
    """起 TUI 子进程并等它退出；返回退出码。

    ``pass_port=False`` 时不给 ``--port``，让 TUI 自己再发现一次——这样状态行能显示真实
    来源（``instance-receipt`` / ``sidecar-port``），而不是笼统的 ``--port``。自起实例时
    必须显式传端口：那时 receipt 指向的是别的（GUI）实例。

    ``workspace`` 是本次启动目录（TUI 的工作区根）：显式传给 TUI，避免子进程的 cwd
    （``sidecar/``，为了能 ``-m tlb_agent.tui``）被误当成用户的工作区。
    """
    cmd = [sys.executable, "-m", "tlb_agent.tui"]
    if pass_port:
        cmd.extend(["--port", str(port)])
    cmd.extend(["--data-root", str(data_root)])
    if workspace is not None:
        cmd.extend(["--workspace", str(workspace)])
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
            "  cd ~/my-project && /path/to/scripts/tlb-tui      以当前目录为工作区（自起实例）\n"
            "  ./scripts/tlb-tui                 复用运行中的实例，没有就自起\n"
            "  ./scripts/tlb-tui --no-reuse      强制自起独立实例（不碰 GUI 的实例）\n"
            "  ./scripts/tlb-tui --keep          退出后保留自起的 sidecar（打印 pid/端口）\n"
            "  ./scripts/tlb-tui --no-reclaim    不回收上一轮遗留的独立 sidecar（取证/回归）\n"
            "  ./scripts/tlb-tui --resume        载入最近一个 TUI 会话\n"
            "  ./scripts/tlb-tui --data-root ~/.trilobite   指定数据根（读它的 config.json）\n"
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
        "--workspace",
        default=None,
        help="工作区根（默认取启动时的当前目录）：这个目录就是这个终端实例的项目目录",
    )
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
    parser.add_argument(
        "--no-reclaim",
        action="store_true",
        help=(
            "不检查也不回收上一轮遗留的独立 sidecar（取证/回归用，"
            f"等价于环境变量 {NO_RECLAIM_ENV}=1）"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_root = Path(args.data_root) if args.data_root else default_data_root()
    root = sidecar_dir()
    # 工作区 = 启动时所在目录（--workspace 可覆盖）。这是「启动目录即项目」的唯一来源。
    binding = workspace_binding(args.workspace, data_root)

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
            print(f"[tlb-tui] 工作区：{binding.describe()}", flush=True)
            print(
                "[tlb-tui] 复用实例时工作区由该实例的对话绑定 / 活跃工作区决定；"
                "要以当前目录为工作区，加 --no-reuse 自起独立实例。",
                flush=True,
            )
            if binding.hint():
                print(f"[tlb-tui] {binding.hint()}", flush=True)
            return run_tui(
                instance.port,
                cwd=root,
                data_root=data_root,
                resume=args.resume,
                workspace=binding.root,
            )

    # 上一轮 TUI 被强杀（终端没了 / tmux 崩了 / 休眠后被 kill）时，它自起的 sidecar
    # 会继续活着占着端口。这里**只按自己写的 owner 记录**判断一次残留：
    # pid 活着 + 该端口 /health 不通 → 才回收；其余情况一律跳过。
    reclaim = reclaim_stale_sidecar(
        data_root,
        enabled=reclaim_enabled(args.no_reclaim, dict(os.environ)),
    )
    if reclaim.message:
        print(reclaim.message, flush=True)
    if reclaim.status == "healthy" and reclaim.port is not None:
        if not args.no_reuse:
            print(
                f"[tlb-tui] 附着上一轮的独立实例 http://127.0.0.1:{reclaim.port}"
                f"（pid {reclaim.pid}）：它仍在正常服务，既不回收也不再起第二个。",
                flush=True,
            )
            print(f"[tlb-tui] 工作区：{binding.describe()}", flush=True)
            return run_tui(
                reclaim.port,
                cwd=root,
                data_root=data_root,
                resume=args.resume,
                workspace=binding.root,
            )
        print(
            "[tlb-tui] 注意：--no-reuse 下仍会自起新实例；上面那个实例不会被回收，"
            "要沿用请去掉 --no-reuse，或用 --port 附着它。",
            flush=True,
        )

    problem = config_problem(dict(os.environ), data_root)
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

    llm = resolve_llm(dict(os.environ), data_root)
    shim, shim_message = start_host_shim(binding, data_root)
    if shim is None:
        print(f"[tlb-tui] {shim_message}", file=sys.stderr)
    host = None if shim is None else HostEndpoint(port=shim.port, token=shim.token)
    env = build_sidecar_env(
        dict(os.environ),
        data_root,
        port_file,
        llm=llm,
        workspace=binding.root,
        project_id=binding.project_id,
        host=host,
    )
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
        if shim is not None:
            shim.stop()
        return 1

    print(
        f"[tlb-tui] 已启动独立 sidecar http://127.0.0.1:{port}（pid {proc.pid}）",
        flush=True,
    )
    owner_path = write_owner_record(data_root, pid=proc.pid, port=port)
    print(f"[tlb-tui] 端口文件 {port_file}", flush=True)
    print(
        f"[tlb-tui] owner 记录 {owner_path}"
        "（下次启动回收上一轮残留时只认这份记录）",
        flush=True,
    )
    print(f"[tlb-tui] sidecar 日志 {log_path}", flush=True)
    print(f"[tlb-tui] 工作区：{binding.describe()}", flush=True)
    print(f"[tlb-tui] 模型配置：{llm.provider}/{llm.model or '（未指定）'}"
          f"（来源 {llm.source}）", flush=True)
    print(f"[tlb-tui] {key_env_hint(dict(os.environ), llm)}", flush=True)
    if shim is not None:
        print(f"[tlb-tui] {shim_message}", flush=True)
    if binding.hint():
        print(f"[tlb-tui] {binding.hint()}", flush=True)
    print(
        f"[tlb-tui] {activate_sidecar_workspace(f'http://127.0.0.1:{port}', binding)}",
        flush=True,
    )
    if shim is not None:
        print(
            "[tlb-tui] 独立模式：文件读写/项目发现/工作区绑定由终端 Host shim 提供；"
            "截屏/摄像头/A2UI 原生渲染/app 控制/数据库/项目空间（需求池、看板、开发日志）等 "
            "Host 中介能力仍不可用，失败时会提示回 GUI。审批档位固定 user（逐次确认）。",
            flush=True,
        )
    else:
        print(
            "[tlb-tui] 独立模式（无 Host shim）：截屏/摄像头/A2UI 原生渲染/app 控制/数据库/"
            "项目工作区等 Host 中介能力不可用；未登记目录的文件写入也不可用。",
            flush=True,
        )

    code = 1
    try:
        code = run_tui(
            port,
            cwd=root,
            data_root=data_root,
            resume=args.resume,
            workspace=binding.root,
        )
    finally:
        log_handle.close()
        if args.keep:
            print(
                f"[tlb-tui] --keep：保留 sidecar pid {proc.pid}"
                f"（http://127.0.0.1:{port}，端口文件 {port_file}），结束时请自行终止。",
                flush=True,
            )
            if shim is not None:
                print(
                    "[tlb-tui] 注意：--keep 只保留 sidecar；终端 Host shim 随启动器退出而停止，"
                    "留下的 sidecar 之后将失去工作区 binding 与文件写入能力（退回 standalone 受限）。",
                    flush=True,
                )
        else:
            print(f"[tlb-tui] 清理 sidecar pid {proc.pid}：{stop_sidecar(proc)}", flush=True)
            alive = pid_alive(proc.pid)
            if not stray_probe_available():
                # Windows 没有 pgrep：明确打出「复核不可用」，不用空列表伪装成「确认无残留」。
                verdict = "无残留" if not alive else "仍有残留"
                print(
                    f"[tlb-tui] {verdict}：pid_alive({proc.pid})={alive}；"
                    "按标记串复核不可用（本平台没有 pgrep），未做进程名扫描",
                    flush=True,
                )
            else:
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
            clear_owner_record(data_root)
        if shim is not None:
            shim.stop()
    return code


if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())
