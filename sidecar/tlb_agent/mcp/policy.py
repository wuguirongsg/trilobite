"""MCP 工具三档授权与审计（REQ-MCP-03 / REQ-MCP-05）。

档位：read（只读）/ write（写入）/ external（外部副作用）。
- read：可「本会话允许」或「始终允许」；
- write：只能「允许这一次」或拒绝，不提供会话/始终允许；
- external：同 write，且**永远不能**设为始终允许（代码层强制，不依赖界面）。
服务未处于 connected（含 needs_reconfirm 指纹待确认）时一律拒绝。

审计写入数据根 ``mcp/audit.jsonl``，只记录参数名，不记录参数值与密钥。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from tlb_agent.core.paths import data_root
from tlb_agent.mcp.store import McpServer

Tier = Literal["read", "write", "external"]
Choice = Literal["once", "session", "always", "deny"]
Decision = Literal["allow", "need_approval", "deny"]

_LOCK = threading.RLock()
_session_grants: set[tuple[str, str, str]] = set()  # (session, server_id, tool)
_once_grants: set[tuple[str, str, str]] = set()
_pending: dict[str, dict[str, Any]] = {}


class PolicyError(ValueError):
    pass


def _root() -> Path:
    return data_root() / "mcp"


def effective_tier(server: McpServer, tool: str) -> Tier:
    tier = server.tool_tiers.get(tool) or server.default_tier
    if tier not in ("read", "write", "external"):
        return "external"  # 未知档位按最严处理
    return tier  # type: ignore[return-value]


def _always_path() -> Path:
    return _root() / "grants.json"


def _load_always() -> set[str]:
    path = _always_path()
    if not path.exists():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _key(server_id: str, tool: str) -> str:
    return f"{server_id}::{tool}"


def decide(server: McpServer, tool: str, session_id: str, *, consume: bool = True) -> tuple[Decision, Tier]:
    """判定一次调用。``consume=False`` 只查询不消耗一次性授权（审批闸门预检用）。"""
    tier = effective_tier(server, tool)
    if server.status != "connected":
        return "deny", tier
    if tier == "read":
        if _key(server.id, tool) in _load_always():
            return "allow", tier
        if (session_id, server.id, tool) in _session_grants:
            return "allow", tier
        return "need_approval", tier
    # write / external：仅允许一次性授权，且用后即焚
    if (session_id, server.id, tool) in _once_grants:
        if consume:
            with _LOCK:
                _once_grants.discard((session_id, server.id, tool))
        return "allow", tier
    return "need_approval", tier


def request_approval(server: McpServer, tool: str, tier: Tier, session_id: str) -> str:
    approval_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _pending[approval_id] = {
            "server_id": server.id,
            "tool": tool,
            "tier": tier,
            "session_id": session_id,
            "created_at": time.time(),
        }
    return approval_id


def pending_approval(approval_id: str) -> dict[str, Any] | None:
    return _pending.get(approval_id)


def resolve_approval(approval_id: str, choice: Choice) -> None:
    """用户在审批卡片上的决定。外部副作用档拒绝「始终允许」。"""
    item = _pending.get(approval_id)
    if item is None:
        raise PolicyError("审批已失效或不存在")
    tier, sid, server_id, tool = item["tier"], item["session_id"], item["server_id"], item["tool"]
    if choice not in ("once", "session", "always", "deny"):
        raise PolicyError("未知的审批选项")
    if choice == "always" and tier != "read":
        raise PolicyError("仅只读档可设为始终允许")
    if choice == "session" and tier != "read":
        raise PolicyError("仅只读档可设为本会话允许")
    with _LOCK:
        _pending.pop(approval_id, None)
    if choice == "deny":
        audit(server_id, tool, tier, "user_denied", "")
        return
    if choice == "always":
        with _LOCK:
            always = _load_always()
            always.add(_key(server_id, tool))
            _root().mkdir(parents=True, exist_ok=True)
            _always_path().write_text(json.dumps(sorted(always)), encoding="utf-8")
    elif choice == "session":
        if tier != "read":
            raise PolicyError("仅只读档可设为本会话允许")
        _session_grants.add((sid, server_id, tool))
    elif choice == "once":
        _once_grants.add((sid, server_id, tool))
    else:
        raise PolicyError("未知的审批选项")
    audit(server_id, tool, tier, f"user_{choice}", "")


def audit(
    server_id: str,
    tool: str,
    tier: str,
    decision: str,
    outcome: str,
    arg_names: list[str] | None = None,
    error: str = "",
) -> None:
    """追加一条审计记录（不含参数值与密钥）。"""
    record = {
        "ts": time.time(),
        "server_id": server_id,
        "tool": tool,
        "tier": tier,
        "decision": decision,
        "outcome": outcome,
        "arg_names": sorted(arg_names or []),
        "error": error[:300],
    }
    with _LOCK:
        _root().mkdir(parents=True, exist_ok=True)
        with (_root() / "audit.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_audit(server_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    path = _root() / "audit.jsonl"
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if server_id is None or row.get("server_id") == server_id:
            rows.append(row)
    return rows[-limit:]
