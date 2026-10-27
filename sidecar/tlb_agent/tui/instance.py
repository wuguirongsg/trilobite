"""实例发现：把 TUI 附着到「已经在运行」的 Trilobite 实例。

TUI 只跟 sidecar 的 loopback 端口通信，因此这里只解决「连哪个端口」：

1. ``--port `` 显式指定；
2. ``<数据根>/run/instance-receipt.json``（Host 写入，含 sidecar.port）；
3. ``<数据根>/run/sidecar.port``（较老/简化布局的纯数字文件）；
4. 都不可用 → 抛 :class:`InstanceNotFound`，消息里带上检查过的路径。

**不需要 Host token**：agent 的工具执行发生在 sidecar 内，sidecar 用自己环境变量里的
``TLB_HOST_PORT``/``TLB_HOST_TOKEN`` 回调 Host（``src-tauri/src/sidecar.rs``），
TUI 拿不到也不需要那个 token。本模块不写数据根。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

RECEIPT_NAME = "instance-receipt.json"
PORT_FILE_NAME = "sidecar.port"
HEALTH_TIMEOUT_SECONDS = 4.0


class InstanceNotFound(RuntimeError):
    """没有可连接的运行实例；消息里带检查过的路径与自救提示。"""


@dataclass(frozen=True)
class Instance:
    """一个可连接的 sidecar 端点。"""

    base_url: str
    port: int
    source: str
    data_root: Path
    instance_id: str = ""
    generation: str = ""
    host_pid: int | None = None
    sidecar_pid: int | None = None
    receipt: Path | None = None

    @property
    def health_url(self) -> str:
        return f"{self.base_url}/health"

    def describe(self) -> str:
        parts = [f"{self.base_url}（来源 {self.source}）"]
        if self.instance_id:
            parts.append(f"实例 {self.instance_id}")
        if self.sidecar_pid:
            parts.append(f"sidecar pid {self.sidecar_pid}")
        if self.host_pid:
            parts.append(f"host pid {self.host_pid}")
        return " · ".join(parts)


def default_data_root() -> Path:
    """数据根：与 sidecar 共用同一解析（``TRILOBITE_DATA_DIR`` → config → ~/.trilobite）。"""
    try:
        from tlb_agent.core.paths import data_root as _data_root

        return _data_root()
    except Exception:  # noqa: BLE001 - TUI 不应因配置导入失败而无法启动
        override = os.environ.get("TRILOBITE_DATA_DIR", "").strip()
        return Path(override) if override else Path.home() / ".trilobite"


def run_dir(data_root: Path | None = None) -> Path:
    return (Path(data_root) if data_root is not None else default_data_root()) / "run"


def _as_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def read_receipt(data_root: Path) -> dict:
    """读取 instance receipt；缺失或损坏时返回空 dict（不抛错）。"""
    path = run_dir(data_root) / RECEIPT_NAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def read_port_file(data_root: Path) -> int | None:
    path = run_dir(data_root) / PORT_FILE_NAME
    try:
        return _as_int(path.read_text(encoding="utf-8").strip())
    except OSError:
        return None


def probe_health(base_url: str, *, timeout: float = HEALTH_TIMEOUT_SECONDS) -> bool:
    """``GET /health`` 是否 200。网络错误一律视为不可用（不抛错）。"""
    try:
        import httpx

        response = httpx.get(f"{base_url}/health", timeout=timeout)
    except Exception:  # noqa: BLE001 - 探测失败即不可用
        return False
    return response.status_code == 200


def _instance_from_receipt(root: Path, receipt: dict, port: int) -> Instance:
    sidecar = receipt.get("sidecar") or {}
    if not isinstance(sidecar, dict):
        sidecar = {}
    data_root = str(receipt.get("data_root") or "").strip() or str(root)
    return Instance(
        base_url=f"http://127.0.0.1:{port}",
        port=port,
        source="instance-receipt",
        data_root=Path(data_root),
        instance_id=str(receipt.get("instance_id") or ""),
        generation=str(receipt.get("generation") or ""),
        host_pid=_as_int(receipt.get("host_pid")),
        sidecar_pid=_as_int(sidecar.get("pid")),
        receipt=run_dir(root) / RECEIPT_NAME,
    )


def discover(
    *, port: int | None = None, data_root: Path | None = None, probe: bool = True
) -> Instance:
    """按 ``--port`` → receipt → port 文件 的顺序找到一个可用实例。

    ``probe=True`` 时对每个候选做一次 ``/health``；不可用则继续往下找。
    ``probe=False`` 由测试使用，跳过网络探测。
    """
    root = Path(data_root) if data_root is not None else default_data_root()
    checked: list[str] = []

    explicit = _as_int(port)
    if explicit is not None:
        base = f"http://127.0.0.1:{explicit}"
        if not probe or probe_health(base):
            return Instance(
                base_url=base,
                port=explicit,
                source="--port",
                data_root=root,
            )
        checked.append(f"--port {explicit}：/health 无响应")

    receipt = read_receipt(root)
    receipt_path = run_dir(root) / RECEIPT_NAME
    receipt_port = _as_int((receipt.get("sidecar") or {}).get("port")) if receipt else None
    if receipt_port is not None:
        base = f"http://127.0.0.1:{receipt_port}"
        if not probe or probe_health(base):
            return _instance_from_receipt(root, receipt, receipt_port)
        checked.append(f"{receipt_path}：端口 {receipt_port} 的 /health 无响应")
    else:
        checked.append(f"{receipt_path}：不存在或没有 sidecar.port")

    port_path = run_dir(root) / PORT_FILE_NAME
    file_port = read_port_file(root)
    if file_port is not None:
        base = f"http://127.0.0.1:{file_port}"
        if not probe or probe_health(base):
            return Instance(
                base_url=base,
                port=file_port,
                source="sidecar-port",
                data_root=root,
            )
        checked.append(f"{port_path}：端口 {file_port} 的 /health 无响应")
    else:
        checked.append(f"{port_path}：不存在或不是端口号")

    detail = "\n".join(f"  - {item}" for item in checked) or "  - 没有任何候选"
    raise InstanceNotFound(
        "找不到运行中的 Trilobite 实例。\n"
        f"数据根：{root}\n"
        f"已检查：\n{detail}\n"
        "请先启动 Trilobite（GUI，或用 TRILOBITE_WINDOWLESS=1 的无窗口模式），"
        "或用 --port 指定 sidecar 端口。"
    )
