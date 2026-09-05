"""本对话对用户表的行写授权（conversation-scoped grant）。

key = (session_id, db_id, table_name)
用户在 AuthDialog 批准后登记；同对话后续对该表 insert/update/delete 免再问。
进程内存，不跨重启、不跨对话。
"""
from __future__ import annotations

_grants: set[tuple[str, str, str]] = set()


def has_grant(session_id: str, db_id: str, table_name: str) -> bool:
    return (session_id, db_id, table_name) in _grants


def add_grant(session_id: str, db_id: str, table_name: str) -> None:
    _grants.add((session_id, db_id, table_name))


def clear_session(session_id: str) -> None:
    to_drop = [k for k in _grants if k[0] == session_id]
    for k in to_drop:
        _grants.discard(k)
