"""MCP 服务配置持久化（数据根 ``mcp/servers.json``）。

约束：
- 配置里只保存环境变量的**名称**，值只能经 :mod:`tlb_agent.mcp.secrets` 写入加密文件；
- 状态机：draft（草稿）→ connecting → connected；failed；disabled；needs_reconfirm（指纹变化）；
- 任何返回给界面/日志的结构都不包含密钥明文。
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from tlb_agent.core.paths import data_root
from tlb_agent.mcp import secrets as secret_store

Transport = Literal["stdio", "http"]
ServerStatus = Literal["draft", "connecting", "connected", "failed", "disabled", "needs_reconfirm"]
Scope = Literal["global", "project"]
Tier = Literal["read", "write", "external"]

_VALID_STATUS = {"draft", "connecting", "connected", "failed", "disabled", "needs_reconfirm"}
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SERVER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
_MAX_DESCRIPTION = 200
_LOCK = threading.RLock()


class McpStoreError(ValueError):
    """配置非法或服务不存在。错误信息不含密钥明文。"""


@dataclass
class McpServer:
    id: str
    name: str
    transport: Transport
    # 用户可见的用途说明：只用于设置页展示与「送模型的来源标注」，不参与授权判定，
    # 也不与指纹快照同口径（指纹只看服务端声明的工具）。
    description: str = ""
    command: str = ""  # stdio：可执行命令（含参数的 argv 字符串）
    url: str = ""  # http：远程地址
    env_names: list[str] = field(default_factory=list)  # 只存变量名
    scope: Scope = "global"
    project_id: str = ""  # scope=project 时有效
    default_tier: Tier = "read"
    tool_tiers: dict[str, str] = field(default_factory=dict)  # 工具级覆盖：工具名 → 档位
    retry_safe_tools: list[str] = field(default_factory=list)  # 用户明确确认可重试的只读工具
    policy_version: int = 0
    status: ServerStatus = "draft"
    last_error: str = ""
    fingerprint: str = ""  # 已确认的工具指纹
    pending_fingerprint: str = ""  # 连接期检测到的新指纹（待确认）
    tool_snapshot: list[dict[str, Any]] = field(default_factory=list)  # 已确认版本的工具快照（无密钥）
    pending_snapshot: list[dict[str, Any]] = field(default_factory=list)  # 待确认版本的工具快照
    pending_diff: dict[str, list[str]] = field(default_factory=dict)  # 待确认版本相对已确认版本的差异（UC4）
    instructions_digest: str | None = None  # None 表示旧配置尚未记录，不能假装历史说明已确认
    pending_instructions: str = ""
    pending_instructions_digest: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def public_view(self) -> dict[str, Any]:
        """可对外展示的视图（不含任何密钥值）。"""
        data = asdict(self)
        # 快照体积大且只供指纹比对，不对外展示；差异摘要 pending_diff 保留。
        data["tool_names"] = [str(item.get("name", "")) for item in self.tool_snapshot if item.get("name")]
        data.pop("tool_snapshot", None)
        data.pop("pending_snapshot", None)
        return data


def _path() -> Path:
    return data_root() / "mcp" / "servers.json"


def _load_raw() -> dict[str, Any]:
    path = _path()
    if not path.exists():
        return {"servers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise McpStoreError("MCP 服务配置文件损坏或不可读") from exc
    if not isinstance(data, dict) or not isinstance(data.get("servers"), dict):
        raise McpStoreError("MCP 服务配置结构不合法")
    return data


def _save_raw(data: dict[str, Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp-{uuid.uuid4().hex[:8]}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _validate(server: McpServer) -> None:
    if not _SERVER_ID_RE.match(server.id):
        raise McpStoreError("服务 id 只能包含小写字母、数字与连字符，长度 1–48")
    if not server.name.strip():
        raise McpStoreError("服务名称不能为空")
    if not isinstance(server.description, str):
        raise McpStoreError("服务描述必须是文本")
    if len(server.description.strip()) > _MAX_DESCRIPTION:
        raise McpStoreError(f"服务描述最多 {_MAX_DESCRIPTION} 字")
    if server.transport not in ("stdio", "http"):
        raise McpStoreError("传输方式只能是 stdio 或 http")
    if server.transport == "stdio" and not server.command.strip():
        raise McpStoreError("stdio 服务需要填写启动命令")
    if server.transport == "http" and not server.url.strip().startswith(("http://", "https://")):
        raise McpStoreError("http 服务需要 http:// 或 https:// 地址")
    if server.scope not in ("global", "project"):
        raise McpStoreError("作用域只能是 global 或 project")
    if server.scope == "project" and not server.project_id:
        raise McpStoreError("项目作用域需要指定 project_id")
    if server.default_tier not in ("read", "write", "external"):
        raise McpStoreError("权限档只能是 read / write / external")
    if any(tier not in ("read", "write", "external") for tier in server.tool_tiers.values()):
        raise McpStoreError("工具权限档只能是 read / write / external")
    if any(not isinstance(name, str) or not name.strip() for name in server.retry_safe_tools):
        raise McpStoreError("安全重试工具名不合法")
    if server.status not in _VALID_STATUS:
        raise McpStoreError("非法状态")
    for name in server.env_names:
        if not _ENV_NAME_RE.match(name):
            raise McpStoreError(f"环境变量名不合法：{name!r}")


def list_servers(project_id: str | None = None) -> list[McpServer]:
    """列出全局服务；传入 project_id 时同时包含该项目的服务。"""
    with _LOCK:
        raw = _load_raw()["servers"]
    out: list[McpServer] = []
    for item in raw.values():
        server = McpServer(**item)
        if server.scope == "global" or (project_id and server.project_id == project_id):
            out.append(server)
    return sorted(out, key=lambda s: s.created_at)


def get_server(server_id: str) -> McpServer:
    with _LOCK:
        raw = _load_raw()["servers"]
    if server_id not in raw:
        raise McpStoreError(f"找不到 MCP 服务：{server_id}")
    return McpServer(**raw[server_id])


def create_server(
    *,
    name: str,
    transport: Transport,
    command: str = "",
    url: str = "",
    description: str = "",
    env: dict[str, str] | None = None,
    scope: Scope = "global",
    project_id: str = "",
    default_tier: Tier = "read",
    server_id: str | None = None,
    declared_env: list[str] | None = None,
) -> McpServer:
    """创建服务。``env`` 的值写入加密文件，配置中只保留变量名。

    ``declared_env`` 只声明需要的变量名（如目录推荐的必填项），值尚未填写，
    因此服务停留在草稿态，``missing_env`` 会标出缺失项。
    """
    sid = server_id or (re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "server")
    sid = f"{sid[:40]}-{uuid.uuid4().hex[:6]}" if server_id is None else sid
    env = dict(env or {})
    server = McpServer(
        id=sid,
        name=name.strip(),
        transport=transport,
        description=description.strip(),
        command=command.strip(),
        url=url.strip(),
        env_names=sorted(set(env.keys()) | set(declared_env or [])),
        scope=scope,
        project_id=project_id if scope == "project" else "",
        default_tier=default_tier,
        status="draft",
    )
    _validate(server)
    with _LOCK:
        data = _load_raw()
        if sid in data["servers"]:
            raise McpStoreError("服务 id 已存在")
        # 先写密钥再写配置：配置落盘后不会出现「有名无值」的悬空记录。
        for key, value in env.items():
            secret_store.set_secret(sid, key, value)
        data["servers"][sid] = asdict(server)
        _save_raw(data)
    return server


def update_server(server_id: str, **changes: Any) -> McpServer:
    """更新非密钥字段。``env`` 若提供则整体替换该服务的密钥。"""
    with _LOCK:
        data = _load_raw()
        if server_id not in data["servers"]:
            raise McpStoreError(f"找不到 MCP 服务：{server_id}")
        current = McpServer(**data["servers"][server_id])
        old_default, old_tiers = current.default_tier, dict(current.tool_tiers)
        old_retry_safe_tools = set(current.retry_safe_tools)
        env = changes.pop("env", None)
        allowed = {
            "name", "description", "transport", "command", "url", "scope", "project_id",
            "default_tier", "tool_tiers", "status", "last_error", "fingerprint",
            "retry_safe_tools",
            "pending_fingerprint", "tool_snapshot", "pending_snapshot", "pending_diff",
            "instructions_digest", "pending_instructions", "pending_instructions_digest",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise McpStoreError(f"不允许通过此接口修改的字段：{sorted(unknown)}")
        for key, value in changes.items():
            setattr(current, key, value)
        if env is not None:
            secret_store.delete_secrets(server_id)
            for key, value in env.items():
                secret_store.set_secret(server_id, key, value)
            current.env_names = sorted(env.keys())
        current.updated_at = time.time()
        _validate(current)
        tiers_changed = current.default_tier != old_default or current.tool_tiers != old_tiers
        changed: set[str] = set()
        if tiers_changed:
            from tlb_agent.mcp import policy

            names = (set(old_tiers) | set(current.tool_tiers)
                     | old_retry_safe_tools | set(current.retry_safe_tools)
                     | {str(t.get("name", "")) for t in current.tool_snapshot}
                     | policy.granted_tool_names(server_id))
            changed = {name for name in names if name
                       and old_tiers.get(name, old_default) != current.tool_tiers.get(name, current.default_tier)}
            current.retry_safe_tools = [name for name in current.retry_safe_tools if name not in changed]
        known_tools = {str(t.get("name", "")) for t in current.tool_snapshot}
        if any(name not in known_tools or current.tool_tiers.get(name, current.default_tier) != "read"
               for name in current.retry_safe_tools):
            raise McpStoreError("仅已确认工具列表中的只读工具可开启安全重试")
        if tiers_changed:
            policy.revoke_grants(server_id, changed)
            current.policy_version += 1
        data["servers"][server_id] = asdict(current)
        _save_raw(data)
        return current


def set_status(server_id: str, status: ServerStatus, error: str = "") -> McpServer:
    return update_server(server_id, status=status, last_error=error[:500])


def delete_server(server_id: str) -> None:
    """删除服务并同步清理其全部密钥条目。"""
    with _LOCK:
        data = _load_raw()
        if server_id not in data["servers"]:
            raise McpStoreError(f"找不到 MCP 服务：{server_id}")
        secret_store.delete_secrets(server_id)
        del data["servers"][server_id]
        _save_raw(data)


def missing_env(server_id: str) -> list[str]:
    """返回已声明但加密文件中缺失的环境变量名（只返回名称）。"""
    server = get_server(server_id)
    have = set(secret_store.list_secret_names(server_id))
    return [name for name in server.env_names if name not in have]
